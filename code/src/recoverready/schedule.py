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
        """Event-driven processor-sharing redistribution across concurrent transfers on shared endpoints."""
        if self.bandwidth_sharing != "fair_share" or not self.reservations:
            return list(self.reservations)
        deps = deps_by_index or {}
        n = len(self.reservations)
        remaining: dict[int, float] = {idx: float(item.transfer_bytes) for idx, item in enumerate(self.reservations)}
        eff_start: dict[int, int] = {}
        transfer_start_at: dict[int, int] = {}
        transfer_done_at: dict[int, int] = {}
        job_done_at: dict[int, int] = {}

        def unlock_ready() -> None:
            for idx in range(n):
                if idx in eff_start:
                    continue
                if all(d in job_done_at for d in deps.get(idx, ())):
                    item = self.reservations[idx]
                    dep_release = max((job_done_at[d] for d in deps.get(idx, ())), default=0)
                    start_t = max(item.start, dep_release)
                    eff_start[idx] = start_t
                    transfer_start_at[idx] = start_t + item.retrieval
                    if remaining[idx] <= 0:
                        del remaining[idx]
                        transfer_done_at[idx] = transfer_start_at[idx]
                        job_done_at[idx] = transfer_done_at[idx] + item.processing + item.validation

        unlock_ready()
        now_t = float(min((transfer_start_at[idx] for idx in remaining if idx in transfer_start_at), default=0))
        while len(job_done_at) < n:
            unlock_ready()
            if len(job_done_at) >= n:
                break
            active = [idx for idx in remaining if idx in transfer_start_at and transfer_start_at[idx] <= now_t + 1e-9]
            if not active:
                future_starts = [float(transfer_start_at[idx]) for idx in remaining if idx in transfer_start_at]
                future_completions = [
                    float(t) for idx, t in job_done_at.items() if t > now_t + 1e-9
                ]
                candidates = future_starts + future_completions
                if not candidates:
                    break
                now_t = min(candidates)
                continue
            endpoint_load: dict[str, int] = defaultdict(int)
            for idx in active:
                for ep in self.reservations[idx].lanes:
                    endpoint_load[ep] += 1
            rates_bps: dict[int, float] = {}
            for idx in active:
                item = self.reservations[idx]
                src_bw = targets[item.source_id].bandwidth_mbps / endpoint_load[item.source_id]
                tgt_bw = targets[item.target_id].bandwidth_mbps / endpoint_load[item.target_id]
                eff_mbps = min(src_bw, tgt_bw) * item.region_factor * TRANSFER_EFFICIENCY * self.locality_factor
                rates_bps[idx] = eff_mbps * 1_000_000.0 / 8.0
            next_start = min(
                (float(transfer_start_at[idx]) for idx in remaining if idx in transfer_start_at and idx not in active),
                default=float("inf"),
            )
            min_dt = min(remaining[idx] / rates_bps[idx] for idx in active)
            dt = min(min_dt, next_start - now_t)
            now_t += dt
            done_now = []
            for idx in active:
                remaining[idx] -= rates_bps[idx] * dt
                if remaining[idx] <= 1e-6:
                    done_now.append(idx)
            for idx in done_now:
                del remaining[idx]
                item = self.reservations[idx]
                transfer_done_at[idx] = ceil(now_t - 1e-9)
                job_done_at[idx] = transfer_done_at[idx] + item.processing + item.validation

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
    def path_back_to(start: str):
        visited = {start}

        def visit(path: tuple[str, ...]):
            for child in sorted(graph[path[-1]]):
                if child == start:
                    return path
                if child not in visited:
                    visited.add(child)
                    result = visit((*path, child))
                    if result is not None:
                        return result
            return None

        return visit((start,))

    cycles = {}
    for node in sorted(graph):
        members = path_back_to(node)
        if members is not None:
            pivot = members.index(min(members))
            path = members[pivot:] + members[:pivot]
            cycles[node] = path + (path[0],)
    return cycles
