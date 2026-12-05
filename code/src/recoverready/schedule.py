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


def transfer_seconds(size: int, bandwidth_mbps: float) -> int:
    rate = Decimal(str(bandwidth_mbps)) * Decimal(str(TRANSFER_EFFICIENCY)) * 10**6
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
    def __init__(self):
        self.reservations: list[Reservation] = []
        self.used: dict[str, int] = defaultdict(int)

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
        if source.region != target.region:
            bandwidth *= CROSS_REGION_EFFICIENCY
        transfer = transfer_seconds(transfer_bytes, bandwidth)
        processing = (recovered_bytes + PROCESSING_BYTES_PER_SECOND - 1) // PROCESSING_BYTES_PER_SECOND
        occupied = retrieval + transfer + processing + VALIDATION_SECONDS
        same_target = [item for item in self.reservations if item.target_id == target.id]
        shared_lane = [item for item in self.reservations if item.lanes & {source.id, target.id}]
        starts = {release}
        starts.update(item.end for item in same_target if item.end >= release)
        starts.update(
            item.transfer_end - retrieval
            for item in shared_lane
            if item.transfer_end - retrieval >= release
        )
        for start in sorted(starts):
            end = start + occupied
            intervals = [(max(start, item.start), min(end, item.end)) for item in same_target]
            if peak_concurrency(intervals) >= target.slots:
                continue
            transfer_start = start + retrieval
            if transfer and any(overlaps(
                transfer_start, transfer_start + transfer, item.transfer_start, item.transfer_end,
            ) for item in shared_lane if item.transfer):
                continue
            return Reservation(
                source.id, target.id, start, end, retrieval, transfer, processing, VALIDATION_SECONDS,
                held, bandwidth,
            )
        raise RuntimeError("reservation search did not include its last resource release")

    def reserve(self, choice: Reservation) -> None:
        self.reservations.append(choice)
        self.used[choice.target_id] += choice.bytes_reserved

    def concurrency(self, reservation: Reservation) -> int:
        return peak_concurrency([
            (max(reservation.start, other.start), min(reservation.end, other.end))
            for other in self.reservations
            if other.target_id == reservation.target_id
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
