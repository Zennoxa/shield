#!/usr/bin/env python3
"""Turn the probe's run history into uptime.json (status-summary.yml runs this).

Every run of the "Status probe" workflow is one measurement of zennoxa.com:

  the run succeeded                                -> up
  it failed at the step "The site is down"         -> down
  it failed anywhere else, or was cancelled        -> no measurement

A measurement speaks for the time until the next one, but for at most
MAX_GAP_S (15 minutes). Time that no measurement covers is "not measured": it
is never counted as up. For a calendar month:

  uptime   = up time / (up time + down time)
  measured = (up time + down time) / time elapsed since measuring began

Both are rounded DOWN, so the published figure never flatters. Days are UTC.

The script re-reads the last few days from the GitHub API and keeps the older
days it already has in uptime.json, so it never needs more than a few requests.

  python3 status/summarize.py --data-dir data            # in the workflow
  python3 status/summarize.py --data-dir /tmp/x --runs-file runs.json --now 2026-12-03T00:00:00Z

Python 3.8+, standard library only. Needs GITHUB_REPOSITORY and GITHUB_TOKEN
unless --runs-file is given.
"""
import argparse
import datetime as dt
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

WORKFLOW_FILE = "status-probe.yml"
DOWN_STEP = "The site is down"  # must match the step name in status-probe.yml
INTERVAL_MINUTES = 5            # the probe's cron
MAX_GAP_S = 15 * 60             # one measurement speaks for at most this long
REFETCH_DAYS = 3                # days re-read from the API on every run
SCHEMA = 1
UTC = dt.timezone.utc


def parse_time(text):
    return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def iso(moment):
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def floor_to(value, digits):
    scale = 10 ** digits
    return math.floor(value * scale + 1e-9) / scale


# ── reading the run history ───────────────────────────────────────────────────

class GitHub:
    def __init__(self, repo, token, base=None):
        self.repo, self.token = repo, token
        self.base = (base or os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")

    def get(self, path, params=None):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={
            "Authorization": "Bearer " + self.token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "zennoxa-status-summary",
        })
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return json.loads(res.read())
        except urllib.error.HTTPError as exc:
            sys.exit("GitHub answered %d to %s: %s" % (exc.code, path, exc.read().decode("utf-8", "replace")[:300]))
        except (urllib.error.URLError, OSError) as exc:
            sys.exit("cannot reach GitHub for %s: %s" % (path, exc))

    def runs_of_day(self, day):
        """Every run of the probe workflow created on one UTC day (a day stays far below the API's 1,000 cap)."""
        runs, page = [], 1
        while True:
            got = self.get("/repos/%s/actions/workflows/%s/runs" % (self.repo, WORKFLOW_FILE), {
                "per_page": 100, "page": page,
                "created": "%sT00:00:00Z..%sT23:59:59Z" % (day.isoformat(), day.isoformat()),
            }).get("workflow_runs", [])
            runs.extend(got)
            if len(got) < 100:
                return runs
            page += 1

    def failed_step(self, run_id):
        """The name of the step a failed run stopped at, or "" if none can be found."""
        jobs = self.get("/repos/%s/actions/runs/%s/jobs" % (self.repo, run_id), {"per_page": 30}).get("jobs", [])
        for job in jobs:
            for step in job.get("steps") or []:
                if step.get("conclusion") == "failure":
                    return step.get("name", "")
        return ""


def to_probe(run, failed_step, default_branch):
    """One workflow run -> (time, state) with state up | down | none, or None to ignore the run.

    Ignored: runs that are not finished, and runs that did not measure the
    live schedule (pull requests, other branches).
    """
    if run.get("status") != "completed":
        return None
    if run.get("event") not in ("schedule", "workflow_dispatch") or run.get("head_branch") != default_branch:
        return None
    when = parse_time(run.get("run_started_at") or run["created_at"])
    conclusion = run.get("conclusion")
    if conclusion == "success":
        return when, "up"
    if conclusion == "failure" and failed_step(run["id"]) == DOWN_STEP:
        return when, "down"
    return when, "none"


# ── arithmetic ────────────────────────────────────────────────────────────────

def cover(probes, now):
    """Spread the measurements over time.

    probes: [(time, state)] in any order. Returns ({day: counters}, [incident]).
    A day's counters: up_s, down_s, probes, down_probes, unmeasured_probes.
    """
    probes = sorted(probes)
    days = {}

    def day(moment):
        return days.setdefault(moment.date().isoformat(),
                               {"up_s": 0, "down_s": 0, "probes": 0, "down_probes": 0, "unmeasured_probes": 0})

    for when, state in probes:
        counters = day(when)
        counters["probes"] += 1
        if state == "down":
            counters["down_probes"] += 1
        elif state == "none":
            counters["unmeasured_probes"] += 1

    measured = [(when, state) for when, state in probes if state != "none"]
    incidents, open_incident, covered_until = [], None, None
    for i, (when, state) in enumerate(measured):
        # An unmeasured stretch ends an incident: what happened in it is not known.
        if open_incident is not None and covered_until is not None and when > covered_until:
            incidents.append(open_incident)
            open_incident = None
        until = min(when + dt.timedelta(seconds=MAX_GAP_S), now)
        if i + 1 < len(measured):
            until = min(until, measured[i + 1][0])
        covered_until = until
        # Split the covered span at UTC midnights.
        start = when
        while start < until:
            midnight = dt.datetime.combine(start.date() + dt.timedelta(days=1), dt.time(0), tzinfo=UTC)
            end = min(until, midnight)
            day(start)["up_s" if state == "up" else "down_s"] += int((end - start).total_seconds())
            start = end
        if state == "down":
            if open_incident is None:
                open_incident = {"start": iso(when), "end": iso(until)}
            else:
                open_incident["end"] = iso(until)
        elif open_incident is not None:
            incidents.append(open_incident)
            open_incident = None
    if open_incident is not None:
        incidents.append(open_incident)
    for incident in incidents:
        set_minutes(incident)
    return days, incidents


def set_minutes(incident):
    seconds = (parse_time(incident["end"]) - parse_time(incident["start"])).total_seconds()
    incident["minutes"] = int(math.ceil(seconds / 60.0))
    return incident


def merge_incidents(stored, fresh, fresh_from):
    """Stored incidents that ended before the freshly read span, then the fresh ones.

    A stored incident still running when the fresh span begins is joined to the
    fresh incident that continues it, so a long outage stays one incident.
    """
    kept = [i for i in stored if parse_time(i["end"]) <= fresh_from]
    running = [i for i in stored if parse_time(i["start"]) < fresh_from < parse_time(i["end"])]
    fresh = [dict(i) for i in fresh]
    if running:
        gap = dt.timedelta(seconds=MAX_GAP_S)
        if fresh and parse_time(fresh[0]["start"]) - fresh_from <= gap:
            fresh[0]["start"] = running[0]["start"]
            set_minutes(fresh[0])
        else:
            kept.append(set_minutes(dict(running[0], end=iso(fresh_from))))
    return sorted(kept + fresh, key=lambda i: i["start"])


def month_table(days, since, now):
    """{YYYY-MM: figures} from the per-day counters."""
    months = {}
    for name in sorted(days):
        m = months.setdefault(name[:7], {"up_s": 0, "down_s": 0, "probes": 0, "down_probes": 0})
        for key in m:
            m[key] += days[name].get(key, 0)
    for name, m in months.items():
        year, month = int(name[:4]), int(name[5:7])
        first = dt.datetime(year, month, 1, tzinfo=UTC)
        after = dt.datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=UTC)
        elapsed = (min(after, now) - max(first, since)).total_seconds()
        seen = m["up_s"] + m["down_s"]
        m["uptime_percent"] = floor_to(100.0 * m["up_s"] / seen, 3) if seen else None
        m["measured_percent"] = min(100.0, floor_to(100.0 * seen / elapsed, 1)) if elapsed > 0 else None
        m["downtime_minutes"] = int(math.ceil(m["down_s"] / 60.0))
        m["complete"] = now >= after
    return months


def build(existing, fresh_probes, window_start, now, repo):
    """The new uptime.json from the old one and the freshly read measurements.

    Days before window_start are kept as stored; later days are recomputed.
    fresh_probes reach one day further back than window_start, so that the
    first recomputed day is covered from its first second.
    """
    fresh_days, fresh_incidents = cover(fresh_probes, now)
    cut = window_start.date().isoformat()
    days = {d: v for d, v in (existing.get("days") or {}).items() if d < cut}
    days.update({d: v for d, v in fresh_days.items() if d >= cut})
    fresh_from = window_start - dt.timedelta(days=1)
    incidents = merge_incidents(existing.get("incidents") or [], fresh_incidents, fresh_from)

    measured_times = [when for when, state in fresh_probes if state != "none"]
    since_text = existing.get("measuring_since") or (iso(min(measured_times)) if measured_times else None)
    since = parse_time(since_text) if since_text else now
    slug = repo or "Zennoxa/shield"
    return {
        "schema": SCHEMA,
        "generated_at": iso(now),
        "site": "https://zennoxa.com",
        "endpoints": ["/health", "/api/health", "/auth/oauth/providers"],
        "method": {
            "probe_from": "a GitHub-hosted runner",
            "interval_minutes": INTERVAL_MINUTES,
            "max_gap_minutes": MAX_GAP_S // 60,
            "rounding": "down",
            "runs": "https://github.com/%s/actions/workflows/%s" % (slug, WORKFLOW_FILE),
            "explained": "https://github.com/%s/tree/main/status" % slug,
        },
        "measuring_since": since_text,
        "months": month_table(days, since, now),
        "incidents": incidents[-50:],
        "days": dict(sorted(days.items())),
    }


# ── main ──────────────────────────────────────────────────────────────────────

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data-dir", required=True, help="directory holding uptime.json (the status-data branch)")
    ap.add_argument("--days", type=int, default=REFETCH_DAYS, help="days to re-read, today included")
    ap.add_argument("--now", default="", help="pretend it is this UTC time (YYYY-MM-DDTHH:MM:SSZ)")
    ap.add_argument("--runs-file", default="", help="read runs from this JSON file instead of the API: "
                                                    '[{"at": time, "state": "up|down|none"}]')
    ap.add_argument("--default-branch", default=os.environ.get("DEFAULT_BRANCH", "main"))
    args = ap.parse_args(argv)

    now = parse_time(args.now) if args.now else dt.datetime.now(UTC).replace(microsecond=0)
    window_start = dt.datetime.combine(now.date() - dt.timedelta(days=args.days - 1), dt.time(0), tzinfo=UTC)
    path = os.path.join(args.data_dir, "uptime.json")
    existing = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            existing = json.load(fh)
        if existing.get("schema") != SCHEMA:
            sys.exit("%s has schema %r; this script writes schema %d" % (path, existing.get("schema"), SCHEMA))

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if args.runs_file:
        with open(args.runs_file, encoding="utf-8") as fh:
            probes = [(parse_time(r["at"]), r["state"]) for r in json.load(fh)]
    else:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not repo or not token:
            sys.exit("GITHUB_REPOSITORY and GITHUB_TOKEN are required (or give --runs-file)")
        gh = GitHub(repo, token)
        probes = []
        # One day more than the window, so a measurement late on the day before still covers its minutes.
        for back in range(args.days, -1, -1):
            for run in gh.runs_of_day(now.date() - dt.timedelta(days=back)):
                probe = to_probe(run, gh.failed_step, args.default_branch)
                if probe is not None:
                    probes.append(probe)
    probes = [(when, state) for when, state in probes if when <= now]

    result = build(existing, probes, window_start, now, repo)
    os.makedirs(args.data_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1, sort_keys=False)
        fh.write("\n")

    print("measurements read: %d (%s to %s)" % (len(probes), iso(window_start), iso(now)))
    for name, m in sorted(result["months"].items()):
        print("  %s  uptime %s%%  measured %s%%  down %d min%s" % (
            name, m["uptime_percent"], m["measured_percent"], m["downtime_minutes"], "" if m["complete"] else "  (so far)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
