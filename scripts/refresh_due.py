"""Start a data refresh if one is due. Run every half hour by .github/workflows/schedule.yml.

GitHub starts scheduled jobs late, sometimes by hours, and sometimes not at all. A refresh
scheduled for just before kickoff could land after the game. So instead of scheduling each
refresh, we check often whether one has run since the last time it should have.

Standard library only, so the check needs no installs and takes a few seconds.
"""

import json
import os
import urllib.request
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
MAX_TRIES = 3  # after this many failures, wait for the next time it's due

# When to refresh during the season, in Eastern time by weekday (Monday = 0). Every morning,
# and once teams have named who isn't playing (90 minutes before kickoff).
MORNING = time(6)
BEFORE_KICKOFF = {
    0: [time(18, 50)],
    3: [time(18, 50)],
    5: [time(11, 40), time(18, 50)],
    6: [time(11, 40), time(14, 45), time(18, 55)],
}


def due_times(day: datetime) -> list[datetime]:
    """When to refresh on a day. In August every morning; from February to July, when only
    draft positions move, on Tuesdays."""
    if day.month in (2, 3, 4, 5, 6, 7):
        times = [MORNING] if day.weekday() == 1 else []
    elif day.month == 8:
        times = [MORNING]
    else:
        times = [MORNING, *BEFORE_KICKOFF.get(day.weekday(), [])]
    return [datetime.combine(day.date(), t, NEW_YORK) for t in times]


def last_due(now: datetime) -> datetime:
    """The most recent time a refresh should have run."""
    local = now.astimezone(NEW_YORK)
    days = (local - timedelta(days=n) for n in range(8))
    return max(t for day in days for t in due_times(day) if t <= local)


def is_due(now: datetime, runs: list[dict]) -> bool:
    """`runs` are the refresh workflow's latest runs, as GitHub's API lists them."""
    since = last_due(now)
    recent = [r for r in runs if datetime.fromisoformat(r["created_at"]) >= since]
    if any(r["status"] != "completed" or r["conclusion"] == "success" for r in recent):
        return False
    return len(recent) < MAX_TRIES


def _github(path: str, body: dict | None = None) -> bytes:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/"
        f"refresh.yml/{path}", data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                 "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def main() -> None:
    now = datetime.now(UTC)
    runs = json.loads(_github("runs?per_page=20"))["workflow_runs"]
    due = is_due(now, runs)
    print(f"last due {last_due(now):%a %b %d %H:%M %Z}: {'starting a refresh' if due else 'done'}")
    if due:
        _github("dispatches", {"ref": "main"})


if __name__ == "__main__":
    main()
