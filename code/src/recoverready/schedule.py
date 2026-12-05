"""Deterministic half-open slot, capacity, and transfer reservations."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from math import ceil

from .models import Target

RETRIEVAL_SECONDS = 10
VALIDATION_SECONDS = 10
PROCESSING_BYTES_PER_SECOND = 100_000_000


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
    ) -> Reservation:
        bandwidth = min(source.bandwidth_mbps, target.bandwidth_mbps)
        if bandwidth <= 0 or target.slots <= 0:
            raise ValueError("resource must provide positive bandwidth and at least one slot")
        if self.used.get(target.id, 0) + recovered_bytes > target.available_bytes:
            raise ValueError("target has insufficient remaining capacity")
        transfer = ceil(Decimal(8 * transfer_bytes) / (Decimal(str(bandwidth)) * 10**6))
        processing = (recovered_bytes + PROCESSING_BYTES_PER_SECOND - 1) // PROCESSING_BYTES_PER_SECOND
        occupied = RETRIEVAL_SECONDS + transfer + processing + VALIDATION_SECONDS
        same_target = [item for item in self.reservations if item.target_id == target.id]
        shared_lane = [item for item in self.reservations if item.lanes & {source.id, target.id}]
        starts = {release}
        starts.update(item.end for item in same_target if item.end >= release)
        starts.update(
            item.transfer_end - RETRIEVAL_SECONDS
            for item in shared_lane
            if item.transfer_end - RETRIEVAL_SECONDS >= release
        )
        for start in sorted(starts):
            end = start + occupied
            intervals = [(max(start, item.start), min(end, item.end)) for item in same_target]
            if peak_concurrency(intervals) >= target.slots:
                continue
            transfer_start = start + RETRIEVAL_SECONDS
            if transfer and any(overlaps(
                transfer_start, transfer_start + transfer, item.transfer_start, item.transfer_end,
            ) for item in shared_lane if item.transfer):
                continue
            return Reservation(
                source.id, target.id, start, end, RETRIEVAL_SECONDS, transfer, processing, VALIDATION_SECONDS,
                recovered_bytes, bandwidth,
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
