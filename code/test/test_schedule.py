from dataclasses import replace

import pytest

from recoverready.schedule import Calendar, cycle_paths


def test_worked_calendar_case(catalog):
    source = catalog.targets["FX-BACKUP"]
    target = replace(catalog.targets["FX-VAULT"], available_bytes=4_000_000_000)
    calendar = Calendar()
    first = calendar.propose(source, target, 0, 10**9, 10**9)
    calendar.reserve(first)
    second = calendar.propose(source, target, 0, 10**9, 10**9)
    calendar.reserve(second)
    third = calendar.propose(source, target, second.end, 500_000_000, 500_000_000)
    assert (first.start, first.transfer, first.processing, first.end) == (0, 80, 10, 110)
    assert (second.start, second.end) == (80, 190)
    assert (third.start, third.end) == (190, 255)
    assert calendar.concurrency(first) == 2
    one_slot = replace(target, slots=1)
    assert Calendar().propose(source, replace(target, bandwidth_mbps=50), 0, 10**9, 10**9).end == 190
    assert calendar.propose(source, one_slot, 0, 10**9, 10**9).start == 190
    with pytest.raises(ValueError, match="capacity"):
        calendar.propose(source, replace(target, available_bytes=2_100_000_000), 0, 10**9, 10**9)


def test_cycle_only_marks_its_members():
    assert cycle_paths({"A": ("B",), "B": ("A",), "C": ("A",), "X": ()}) == {
        "A": ("A", "B", "A"), "B": ("A", "B", "A"),
    }
