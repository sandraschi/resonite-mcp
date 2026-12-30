"""Log polling with after_id must return every later entry, also within one second or clock tick."""

import time

import pytest

from resonite_mcp.activity_log import ActivityLog

NOW = 1_800_000_000


def _details_after(log: ActivityLog, after_id: str) -> list[str]:
    return [e["detail"] for e in log.query(sort="asc", after_id=after_id)["entries"]]


def test_after_id_returns_later_entries_of_the_same_second(monkeypatch: pytest.MonkeyPatch) -> None:
    log = ActivityLog()
    ids = []
    for i in range(4):
        monkeypatch.setattr(time, "time", lambda i=i: NOW + i / 10)
        ids.append(log.info("test", f"entry {i}"))

    assert _details_after(log, ids[1]) == ["entry 2", "entry 3"]
    assert _details_after(log, ids[3]) == []


def test_after_id_returns_later_entries_when_the_clock_stands_still(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "time", lambda: NOW + 0.999999)
    log = ActivityLog()
    ids = [log.info("test", f"entry {i}") for i in range(20)]

    assert ids == sorted(set(ids))
    for i, entry_id in enumerate(ids):
        assert _details_after(log, entry_id) == [f"entry {n}" for n in range(i + 1, 20)]
