"""When the live data gets refreshed (scripts/refresh_due.py)."""

import json
from datetime import UTC, datetime

import pytest

from scripts import refresh_due as rd


def et(*args):
    return datetime(*args, tzinfo=rd.NEW_YORK)


def run(when, conclusion="success", status="completed"):
    return {"created_at": when.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "status": status, "conclusion": conclusion}


@pytest.mark.parametrize(("now", "due"), [
    (et(2026, 12, 27, 5), et(2026, 12, 26, 18, 50)),       # Sunday, before the morning run
    (et(2026, 12, 27, 12, 17), et(2026, 12, 27, 11, 40)),  # inactives are out
    (et(2026, 9, 13, 12, 17), et(2026, 9, 13, 11, 40)),    # the same in daylight saving time
    (et(2026, 12, 29, 23), et(2026, 12, 29, 6)),           # Tuesday: just the morning
    (et(2027, 8, 12, 9), et(2027, 8, 12, 6)),              # August: every morning
    (et(2027, 4, 3, 9), et(2027, 3, 30, 6)),               # spring: Tuesdays
])
def test_last_due(now, due):
    assert rd.last_due(now.astimezone(UTC)) == due


def test_due_until_a_refresh_works():
    now, due = et(2026, 12, 27, 12, 17), et(2026, 12, 27, 11, 47)
    before = run(et(2026, 12, 27, 6, 17))
    assert rd.is_due(now, []) and rd.is_due(now, [before])
    assert not rd.is_due(now, [run(due), before])
    assert not rd.is_due(now, [run(due, None, "in_progress"), before])
    failed = run(due, "failure")
    assert rd.is_due(now, [failed, before]) and not rd.is_due(now, [failed] * rd.MAX_TRIES)


def test_main_starts_the_refresh_only_when_due(monkeypatch):
    calls = []

    def github(path, body=None):
        calls.append((path, body))
        return json.dumps({"workflow_runs": runs}).encode()

    monkeypatch.setattr(rd, "_github", github)
    runs = []
    rd.main()
    assert calls[-1] == ("dispatches", {"ref": "main"})
    runs = [run(datetime.now(UTC))]
    calls.clear()
    rd.main()
    assert [p for p, _ in calls] == ["runs?per_page=20"]


def test_requests_are_signed(monkeypatch):
    seen = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None

        def read(self):
            return b"{}"

    monkeypatch.setenv("GITHUB_REPOSITORY", "me/app")
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setattr(rd.urllib.request, "urlopen",
                        lambda r, timeout: seen.append(r) or Response())
    rd._github("runs")
    rd._github("dispatches", {"ref": "main"})
    assert seen[0].full_url.endswith("/repos/me/app/actions/workflows/refresh.yml/runs")
    assert [r.get_method() for r in seen] == ["GET", "POST"]
    assert seen[0].get_header("Authorization") == "Bearer t"
