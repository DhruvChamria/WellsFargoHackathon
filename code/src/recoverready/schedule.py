"""Deterministic half-open slot, capacity, and transfer reservations."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from math import ceil
import os

from .models import Target



def setting(name: str, default: float, low: float, high: float) -> float:
    """A simulation constant, overridable for what-if work. These are assumptions, not measurements."""
    value = float(os.environ.get(name) or default)
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


RETRIEVAL_SECONDS = int(setting("RR_RETRIEVAL_SECONDS", 10, 0, 86400))
VALIDATION_SECONDS = int(setting("RR_VALIDATION_SECONDS", 10, 0, 86400))
PROCESSING_BYTES_PER_SECOND = int(setting("RR_PROCESSING_MB_PER_S", 100, 1, 100000) * 1_000_000)
TRANSFER_EFFICIENCY = setting("RR_TRANSFER_EFFICIENCY", 1.0, 0.05, 1.0)
CROSS_REGION_EFFICIENCY = setting("RR_CROSS_REGION_EFFICIENCY", 1.0, 0.05, 1.0)


def transfer_seconds(size: int, bandwidth_mbps: float, locality_factor: float = 1.0) -> int:
    rate = Decimal(str(bandwidth_mbps)) * Decimal(str(TRANSFER_EFFICIENCY)) * Decimal(str(locality_factor)) * 10**6
    return ceil(Decimal(8 * size) / rate)


@dataclass(frozen=True)
class Reservation:
    source_id: str
    target_id: str
    start: int
    end: int
    retrieval: int
    transfer: int
    processing: int
    validation: int
    bytes_reserved: int
    bandwidth_mbps: float
    transfer_bytes: int = 0
    region_factor: float = 1.0

    @property
    def transfer_start(self) -> int:
        return self.start + self.retrieval

    @property
    def transfer_end(self) -> int:
        return self.transfer_start + self.transfer

    @property
    def lanes(self) -> set[str]:
        return {self.source_id, self.target_id}


def overlaps(a: int, b: int, c: int, d: int) -> bool:
    return a < d and c < b


def peak_concurrency(intervals: list[tuple[int, int]]) -> int:
    peak = running = 0
    events = [(a, 1) for a, b in intervals if a < b] + [(b, -1) for a, b in intervals if a < b]
    for _, delta in sorted(events):
        running += delta
        peak = max(peak, running)
    return peak


class Calendar:
    def __init__(self, bandwidth_sharing: str = "exclusive_lane", locality_factor: float = 1.0):
        self.reservations: list[Reservation] = []
        self.used: dict[str, int] = defaultdict(int)
        self._by_target: dict[str, list[Reservation]] = defaultdict(list)
        self._by_lane: dict[str, list[Reservation]] = defaultdict(list)
        self.bandwidth_sharing = bandwidth_sharing
        self.locality_factor = locality_factor

    def _index(self, choice: Reservation) -> None:
        self._by_target[choice.target_id].append(choice)
        for endpoint in choice.lanes:
            self._by_lane[endpoint].append(choice)

    def propose(
        self, source: Target, target: Target, release: int, recovered_bytes: int, transfer_bytes: int,
        reserve_bytes: int | None = None,
    ) -> Reservation:
        held = recovered_bytes if reserve_bytes is None else reserve_bytes
        retrieval = RETRIEVAL_SECONDS if source.retrieval_seconds is None else source.retrieval_seconds
        bandwidth = min(source.bandwidth_mbps, target.bandwidth_mbps)
        if bandwidth <= 0 or target.slots <= 0:
            raise ValueError("resource must provide positive bandwidth and at least one slot")
        if self.used.get(target.id, 0) + held > target.available_bytes:
            raise ValueError("target has insufficient remaining capacity")
        region_factor = CROSS_REGION_EFFICIENCY if source.region != target.region else 1.0
        bandwidth *= region_factor
        transfer = transfer_seconds(transfer_bytes, bandwidth, self.locality_factor)
        processing = (recovered_bytes + PROCESSING_BYTES_PER_SECOND - 1) // PROCESSING_BYTES_PER_SECOND
        occupied = retrieval + transfer + processing + VALIDATION_SECONDS
        same_target = self._by_target[target.id]
        shared_lane = (
            self._by_lane[source.id] if source.id == target.id
            else self._by_lane[source.id] + self._by_lane[target.id]
        )
        starts = {release}
        starts.update(item.end for item in same_target if item.end >= release)
        if self.bandwidth_sharing == "exclusive_lane":
            starts.update(
                item.transfer_end - retrieval
                for item in shared_lane
                if item.transfer_end - retrieval >= release
            )
        for start in sorted(starts):
            end = start + occupied
            intervals = [
                (max(start, item.start), min(end, item.end))
                for item in same_target
                if item.end > start and item.start < end
            ]
            if len(intervals) >= target.slots and peak_concurrency(intervals) >= target.slots:
                continue
            transfer_start = start + retrieval
            if self.bandwidth_sharing == "exclusive_lane" and transfer and any(overlaps(
                transfer_start, transfer_start + transfer, item.transfer_start, item.transfer_end,
            ) for item in shared_lane if item.transfer):
                continue
            return Reservation(
                source.id, target.id, start, end, retrieval, transfer, processing, VALIDATION_SECONDS,
                held, bandwidth, transfer_bytes, region_factor,
            )
        raise RuntimeError("reservation search did not include its last resource release")

    def reserve(self, choice: Reservation) -> None:
        self.reservations.append(choice)
        self.used[choice.target_id] += choice.bytes_reserved
        self._index(choice)

    def recompute_fair_share(
        self, targets: dict[str, Target], deps_by_index: dict[int, list[int]] | None = None,
    ) -> list[Reservation]:
        """Slot-aware, dependency-preserving event-driven processor-sharing redistribution.

        Processes job completions before same-timestamp admissions and enforces target.slots at every instant.
        """
        if self.bandwidth_sharing != "fair_share" or not self.reservations:
            return list(self.reservations)
        deps = deps_by_index or {}
        n = len(self.reservations)
        remaining: dict[int, float] = {idx: float(item.transfer_bytes) for idx, item in enumerate(self.reservations)}
        unadmitted: list[int] = list(range(n))
        in_retrieval: set[int] = set()
        in_transfer: set[int] = set()
        in_post: set[int] = set()
        completed: set[int] = set()
        active_slots: dict[str, int] = defaultdict(int)

        eff_start: dict[int, int] = {}
        transfer_start_at: dict[int, int] = {}
        transfer_done_at: dict[int, int] = {}
        job_done_at: dict[int, int] = {}
        now_t = 0.0

        while len(completed) < n:
            progressed = True
            while progressed:
                progressed = False
                # 1. Process completions first so freed slots are available at the same timestamp.
                for idx in list(in_post):
                    if job_done_at[idx] <= now_t + 1e-9:
                        in_post.remove(idx)
                        completed.add(idx)
                        active_slots[self.reservations[idx].target_id] -= 1
                        progressed = True

                # 2. Admit ready jobs in deterministic schedule order while target has a free slot.
                still_waiting: list[int] = []
                for idx in unadmitted:
                    item = self.reservations[idx]
                    if (
                        all(d in completed for d in deps.get(idx, ()))
                        and active_slots[item.target_id] < targets[item.target_id].slots
                    ):
                        active_slots[item.target_id] += 1
                        start_t = ceil(now_t - 1e-9)
                        eff_start[idx] = start_t
                        transfer_start_at[idx] = start_t + item.retrieval
                        in_retrieval.add(idx)
                        progressed = True
                    else:
                        still_waiting.append(idx)
                unadmitted = still_waiting

                # 3. Transition jobs whose retrieval phase has finished into transfer (or post if 0 bytes).
                for idx in list(in_retrieval):
                    if transfer_start_at[idx] <= now_t + 1e-9:
                        in_retrieval.remove(idx)
                        if remaining[idx] <= 0.0:
                            item = self.reservations[idx]
                            transfer_done_at[idx] = transfer_start_at[idx]
                            job_done_at[idx] = transfer_done_at[idx] + item.processing + item.validation
                            in_post.add(idx)
                        else:
                            in_transfer.add(idx)
                        progressed = True

            if len(completed) >= n:
                break

            # 4. Compute active fair-share transfer rates and advance by exact minimum event delta dt.
            rates_bps: dict[int, float] = {}
            dt_candidates: list[float] = []
            if in_transfer:
                endpoint_load: dict[str, int] = defaultdict(int)
                for idx in in_transfer:
                    for ep in self.reservations[idx].lanes:
                        endpoint_load[ep] += 1
                for idx in in_transfer:
                    item = self.reservations[idx]
                    src_bw = targets[item.source_id].bandwidth_mbps / endpoint_load[item.source_id]
                    tgt_bw = targets[item.target_id].bandwidth_mbps / endpoint_load[item.target_id]
                    eff_mbps = min(src_bw, tgt_bw) * item.region_factor * TRANSFER_EFFICIENCY * self.locality_factor
                    rates_bps[idx] = eff_mbps * 1_000_000.0 / 8.0
                    dt_candidates.append(remaining[idx] / rates_bps[idx])
            for idx in in_retrieval:
                dt_candidates.append(max(0.0, float(transfer_start_at[idx]) - now_t))
            for idx in in_post:
                dt_candidates.append(max(0.0, float(job_done_at[idx]) - now_t))
            if not dt_candidates:
                break
            dt = max(0.0, min(dt_candidates))
            now_t += dt
            for idx in list(in_transfer):
                tol = max(1e-3, 1e-9 * self.reservations[idx].transfer_bytes)
                if remaining[idx] <= rates_bps[idx] * dt + tol:
                    in_transfer.remove(idx)
                    item = self.reservations[idx]
                    transfer_done_at[idx] = ceil(now_t - 1e-9)
                    job_done_at[idx] = transfer_done_at[idx] + item.processing + item.validation
                    in_post.add(idx)
                else:
                    remaining[idx] -= rates_bps[idx] * dt

        updated: list[Reservation] = []
        for idx, item in enumerate(self.reservations):
            start_s = eff_start.get(idx, item.start)
            t_start = transfer_start_at.get(idx, start_s + item.retrieval)
            transfer_s = max(0, transfer_done_at.get(idx, t_start + item.transfer) - t_start)
            end_s = t_start + transfer_s + item.processing + item.validation
            eff_mbps = (
                round((8.0 * item.transfer_bytes) / (transfer_s * 1_000_000.0), 2)
                if transfer_s > 0 and item.transfer_bytes > 0
                else item.bandwidth_mbps
            )
            updated.append(Reservation(
                item.source_id, item.target_id, start_s, end_s, item.retrieval, transfer_s,
                item.processing, item.validation, item.bytes_reserved, eff_mbps,
                item.transfer_bytes, item.region_factor,
            ))
        self.reservations = updated
        self._by_target.clear()
        self._by_lane.clear()
        for choice in updated:
            self._index(choice)
        return updated

    def concurrency(self, reservation: Reservation) -> int:
        return peak_concurrency([
            (max(reservation.start, other.start), min(reservation.end, other.end))
            for other in self._by_target[reservation.target_id]
            if other.end > reservation.start and other.start < reservation.end
        ])


def cycle_paths(graph: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    """Iterative Tarjan SCC + iterative witness extraction. Safe on 10,000+ node chains (no RecursionError)."""
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    tarjan_stack: list[str] = []
    cyclic_sccs: list[set[str]] = []

    for root in sorted(graph):
        if root in indices:
            continue
        call_stack: list[tuple[str, list[str], int]] = [(root, sorted(graph[root]), 0)]
        indices[root] = lowlink[root] = index_counter
        index_counter += 1
        tarjan_stack.append(root)
        on_stack.add(root)
        while call_stack:
            node, neighbors, pos = call_stack[-1]
            if pos < len(neighbors):
                call_stack[-1] = (node, neighbors, pos + 1)
                child = neighbors[pos]
                if child not in graph:
                    continue
                if child not in indices:
                    indices[child] = lowlink[child] = index_counter
                    index_counter += 1
                    tarjan_stack.append(child)
                    on_stack.add(child)
                    call_stack.append((child, sorted(graph[child]), 0))
                elif child in on_stack:
                    lowlink[node] = min(lowlink[node], indices[child])
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    lowlink[parent] = min(lowlink[parent], lowlink[node])
                if lowlink[node] == indices[node]:
                    comp: set[str] = set()
                    while True:
                        member = tarjan_stack.pop()
                        on_stack.remove(member)
                        comp.add(member)
                        if member == node:
                            break
                    if len(comp) > 1 or node in graph[node]:
                        cyclic_sccs.append(comp)

    def path_back_to(start: str, scc: set[str]) -> tuple[str, ...] | None:
        visited = {start}
        stack: list[tuple[str, list[str], int]] = [(start, [c for c in sorted(graph[start]) if c in scc], 0)]
        path: list[str] = [start]
        while stack:
            node, neighbors, pos = stack[-1]
            if pos < len(neighbors):
                stack[-1] = (node, neighbors, pos + 1)
                child = neighbors[pos]
                if child == start:
                    return tuple(path)
                if child not in visited:
                    visited.add(child)
                    path.append(child)
                    stack.append((child, [c for c in sorted(graph[child]) if c in scc], 0))
            else:
                stack.pop()
                path.pop()
        return None

    cycles: dict[str, tuple[str, ...]] = {}
    for scc in cyclic_sccs:
        for node in sorted(scc):
            members = path_back_to(node, scc)
            if members is not None:
                pivot = members.index(min(members))
                rotated = members[pivot:] + members[:pivot]
                cycles[node] = rotated + (rotated[0],)
    return cycles
