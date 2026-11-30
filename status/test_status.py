"""Tests for probe.py and summarize.py. Run: python3 -m unittest discover -s status -v"""
import datetime as dt
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import probe  # noqa: E402
import summarize  # noqa: E402

UTC = dt.timezone.utc


def at(text):
    return summarize.parse_time(text)


def every(start, minutes, count, state="up"):
    """count measurements, `minutes` apart, from start."""
    first = at(start)
    return [(first + dt.timedelta(minutes=minutes * i), state) for i in range(count)]


# ── summarize.py ──────────────────────────────────────────────────────────────

class Cover(unittest.TestCase):
    def test_a_full_day_of_five_minute_probes_is_a_full_day_up(self):
        probes = every("2026-12-01T00:00:00Z", 5, 288)
        days, incidents = summarize.cover(probes, at("2026-12-02T00:00:00Z"))
        self.assertEqual(days["2026-12-01"], {"up_s": 86400, "down_s": 0, "probes": 288, "down_probes": 0,
                                              "unmeasured_probes": 0})
        self.assertEqual(incidents, [])

    def test_two_failed_probes_are_ten_minutes_down_and_one_incident(self):
        probes = every("2026-12-01T00:00:00Z", 5, 288)
        probes[100] = (probes[100][0], "down")
        probes[101] = (probes[101][0], "down")
        days, incidents = summarize.cover(probes, at("2026-12-02T00:00:00Z"))
        self.assertEqual(days["2026-12-01"]["down_s"], 600)
        self.assertEqual(days["2026-12-01"]["up_s"], 86400 - 600)
        self.assertEqual(days["2026-12-01"]["down_probes"], 2)
        self.assertEqual(incidents, [{"start": "2026-12-01T08:20:00Z", "end": "2026-12-01T08:30:00Z", "minutes": 10}])

    def test_a_gap_is_not_counted_as_up(self):
        # Probes stop for two hours: only the first 15 minutes after the last one are covered.
        probes = every("2026-12-01T00:00:00Z", 5, 12) + every("2026-12-01T03:00:00Z", 5, 12)
        days, _ = summarize.cover(probes, at("2026-12-01T04:00:00Z"))
        first_block = 11 * 300 + 900          # eleven 5-minute steps, then the 15-minute cap
        second_block = 11 * 300 + 300         # the last probe is cut off by "now" at 04:00
        self.assertEqual(days["2026-12-01"]["up_s"], first_block + second_block)

    def test_a_measurement_never_reaches_past_now(self):
        days, _ = summarize.cover([(at("2026-12-01T10:00:00Z"), "up")], at("2026-12-01T10:02:00Z"))
        self.assertEqual(days["2026-12-01"]["up_s"], 120)

    def test_time_is_split_at_utc_midnight(self):
        days, _ = summarize.cover([(at("2026-12-01T23:57:00Z"), "up"), (at("2026-12-02T00:02:00Z"), "up")],
                                  at("2026-12-02T00:02:00Z"))
        self.assertEqual(days["2026-12-01"]["up_s"], 180)
        self.assertEqual(days["2026-12-02"]["up_s"], 120)

    def test_an_inconclusive_probe_measures_nothing_and_extends_nothing(self):
        probes = [(at("2026-12-01T00:00:00Z"), "up"), (at("2026-12-01T00:05:00Z"), "none"),
                  (at("2026-12-01T00:10:00Z"), "up")]
        days, _ = summarize.cover(probes, at("2026-12-01T00:10:00Z"))
        self.assertEqual(days["2026-12-01"]["up_s"], 600)
        self.assertEqual(days["2026-12-01"]["unmeasured_probes"], 1)
        self.assertEqual(days["2026-12-01"]["probes"], 3)

    def test_an_unmeasured_stretch_ends_an_incident(self):
        probes = [(at("2026-12-01T00:00:00Z"), "down"), (at("2026-12-01T02:00:00Z"), "down"),
                  (at("2026-12-01T02:05:00Z"), "up")]
        _, incidents = summarize.cover(probes, at("2026-12-01T03:00:00Z"))
        self.assertEqual([(i["start"], i["minutes"]) for i in incidents],
                         [("2026-12-01T00:00:00Z", 15), ("2026-12-01T02:00:00Z", 5)])

    def test_order_of_input_does_not_matter(self):
        probes = every("2026-12-01T00:00:00Z", 5, 50)
        self.assertEqual(summarize.cover(probes, at("2026-12-01T06:00:00Z")),
                         summarize.cover(list(reversed(probes)), at("2026-12-01T06:00:00Z")))


class Months(unittest.TestCase):
    def test_uptime_is_rounded_down_never_up(self):
        # 30 days, 20 seconds down: 99.99922...% must print as 99.999, and 216 minutes down as 99.5.
        days = {"2026-11-%02d" % d: {"up_s": 86400, "down_s": 0, "probes": 288, "down_probes": 0} for d in range(1, 31)}
        days["2026-11-10"] = {"up_s": 86380, "down_s": 20, "probes": 288, "down_probes": 1}
        m = summarize.month_table(days, at("2026-11-01T00:00:00Z"), at("2026-12-01T00:00:00Z"))["2026-11"]
        self.assertEqual(m["uptime_percent"], 99.999)
        self.assertEqual(m["measured_percent"], 100.0)
        self.assertEqual(m["downtime_minutes"], 1)
        self.assertTrue(m["complete"])
        days["2026-11-10"] = {"up_s": 86400 - 12960, "down_s": 12960, "probes": 288, "down_probes": 43}
        m = summarize.month_table(days, at("2026-11-01T00:00:00Z"), at("2026-12-01T00:00:00Z"))["2026-11"]
        self.assertEqual(m["uptime_percent"], 99.5)
        self.assertEqual(m["downtime_minutes"], 216)

    def test_a_figure_just_under_the_line_does_not_round_up_to_it(self):
        days = {"2026-11-01": {"up_s": 99499, "down_s": 501, "probes": 1, "down_probes": 1}}
        m = summarize.month_table(days, at("2026-11-01T00:00:00Z"), at("2026-11-02T00:00:00Z"))["2026-11"]
        self.assertEqual(m["uptime_percent"], 99.499)

    def test_measured_share_counts_from_the_first_measurement_and_stops_at_now(self):
        # Measuring began on the 30th at 12:00; twelve hours later 11 hours are covered.
        days = {"2026-11-30": {"up_s": 11 * 3600, "down_s": 0, "probes": 132, "down_probes": 0}}
        m = summarize.month_table(days, at("2026-11-30T12:00:00Z"), at("2026-12-01T00:00:00Z"))["2026-11"]
        self.assertEqual(m["measured_percent"], 91.6)
        m = summarize.month_table(days, at("2026-11-30T12:00:00Z"), at("2026-11-30T23:00:00Z"))["2026-11"]
        self.assertEqual(m["measured_percent"], 100.0)
        self.assertFalse(m["complete"])

    def test_a_month_with_no_measured_time_has_no_uptime_figure(self):
        days = {"2026-11-30": {"up_s": 0, "down_s": 0, "probes": 3, "down_probes": 0}}
        m = summarize.month_table(days, at("2026-11-30T12:00:00Z"), at("2026-11-30T13:00:00Z"))["2026-11"]
        self.assertIsNone(m["uptime_percent"])

    def test_december_rolls_into_january(self):
        days = {"2026-12-31": {"up_s": 86400, "down_s": 0, "probes": 288, "down_probes": 0}}
        m = summarize.month_table(days, at("2026-12-01T00:00:00Z"), at("2027-01-05T00:00:00Z"))["2026-12"]
        self.assertTrue(m["complete"])
        self.assertEqual(m["measured_percent"], 3.2)


class Build(unittest.TestCase):
    def test_older_days_are_kept_and_recent_days_recomputed(self):
        stored = {"schema": 1, "measuring_since": "2026-11-25T00:00:00Z", "incidents": [],
                  "days": {"2026-11-25": {"up_s": 86400, "down_s": 0, "probes": 288, "down_probes": 0, "unmeasured_probes": 0},
                           "2026-11-29": {"up_s": 1, "down_s": 1, "probes": 1, "down_probes": 1, "unmeasured_probes": 0}}}
        fresh = every("2026-11-28T00:00:00Z", 5, 288 * 2 + 12)       # 28th, 29th, first hour of the 30th
        now = at("2026-11-30T01:00:00Z")
        out = summarize.build(stored, fresh, at("2026-11-29T00:00:00Z"), now, "Zennoxa/shield")
        self.assertEqual(out["days"]["2026-11-25"]["up_s"], 86400)            # kept as stored
        self.assertEqual(out["days"]["2026-11-29"]["up_s"], 86400)            # recomputed, stale entry replaced
        self.assertNotIn("2026-11-28", out["days"])                           # read only for continuity
        self.assertEqual(out["days"]["2026-11-30"]["up_s"], 3600)
        self.assertEqual(out["measuring_since"], "2026-11-25T00:00:00Z")
        self.assertEqual(out["months"]["2026-11"]["uptime_percent"], 100.0)
        self.assertEqual(list(out["days"]), sorted(out["days"]))

    def test_running_it_twice_changes_nothing_but_the_timestamp(self):
        fresh = every("2026-11-29T00:00:00Z", 5, 300)
        now = at("2026-11-30T01:00:00Z")
        once = summarize.build({}, fresh, at("2026-11-29T00:00:00Z"), now, "Zennoxa/shield")
        twice = summarize.build(once, fresh, at("2026-11-29T00:00:00Z"), now, "Zennoxa/shield")
        self.assertEqual(once, twice)

    def test_the_first_measurement_sets_measuring_since(self):
        fresh = [(at("2026-11-30T09:10:00Z"), "none"), (at("2026-11-30T09:15:00Z"), "up")]
        out = summarize.build({}, fresh, at("2026-11-28T00:00:00Z"), at("2026-11-30T09:20:00Z"), "Zennoxa/shield")
        self.assertEqual(out["measuring_since"], "2026-11-30T09:15:00Z")
        self.assertEqual(out["months"]["2026-11"]["measured_percent"], 100.0)

    def test_no_measurement_yet_gives_an_empty_record(self):
        out = summarize.build({}, [], at("2026-11-28T00:00:00Z"), at("2026-11-30T09:20:00Z"), "Zennoxa/shield")
        self.assertIsNone(out["measuring_since"])
        self.assertEqual(out["months"], {})
        self.assertEqual(out["days"], {})

    def test_an_outage_that_runs_into_the_fresh_span_stays_one_incident(self):
        stored = [{"start": "2026-11-27T22:00:00Z", "end": "2026-11-28T00:05:00Z", "minutes": 125},
                  {"start": "2026-11-20T01:00:00Z", "end": "2026-11-20T01:10:00Z", "minutes": 10}]
        fresh = [{"start": "2026-11-28T00:00:00Z", "end": "2026-11-28T03:00:00Z", "minutes": 180}]
        merged = summarize.merge_incidents(stored, fresh, at("2026-11-28T00:00:00Z"))
        self.assertEqual([(i["start"], i["end"], i["minutes"]) for i in merged],
                         [("2026-11-20T01:00:00Z", "2026-11-20T01:10:00Z", 10),
                          ("2026-11-27T22:00:00Z", "2026-11-28T03:00:00Z", 300)])


class ToProbe(unittest.TestCase):
    RUN = {"id": 7, "status": "completed", "event": "schedule", "head_branch": "main",
           "run_started_at": "2026-12-01T00:05:07Z", "created_at": "2026-12-01T00:05:00Z"}

    def state(self, failed_step="", **changes):
        got = summarize.to_probe(dict(self.RUN, **changes), lambda _id: failed_step, "main")
        return got and got[1]

    def test_a_green_run_is_up(self):
        self.assertEqual(summarize.to_probe(dict(self.RUN, conclusion="success"), lambda _id: "", "main"),
                         (at("2026-12-01T00:05:07Z"), "up"))

    def test_a_run_that_failed_at_the_down_step_is_down(self):
        self.assertEqual(self.state(summarize.DOWN_STEP, conclusion="failure"), "down")

    def test_any_other_failure_is_no_measurement(self):
        self.assertEqual(self.state("The probe is inconclusive", conclusion="failure"), "none")
        self.assertEqual(self.state("Run actions/checkout", conclusion="failure"), "none")
        self.assertEqual(self.state(conclusion="cancelled"), "none")
        self.assertEqual(self.state(conclusion="timed_out"), "none")

    def test_runs_that_did_not_measure_the_schedule_are_ignored(self):
        self.assertIsNone(self.state(conclusion="success", event="pull_request"))
        self.assertIsNone(self.state(conclusion="success", head_branch="some-branch"))
        self.assertIsNone(self.state(status="in_progress", conclusion=None))

    def test_the_step_name_matches_the_workflow_file(self):
        workflow = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", summarize.WORKFLOW_FILE)
        with open(workflow, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("name: %s\n" % summarize.DOWN_STEP, text)
        self.assertIn("cron: '*/%d * * * *'" % summarize.INTERVAL_MINUTES, text)


class Cli(unittest.TestCase):
    def test_it_writes_uptime_json_from_a_runs_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = [{"at": summarize.iso(t), "state": s} for t, s in every("2026-12-01T00:00:00Z", 5, 288)]
            runs[10]["state"] = "down"
            with open(os.path.join(tmp, "runs.json"), "w", encoding="utf-8") as fh:
                json.dump(runs, fh)
            code = summarize.main(["--data-dir", tmp, "--runs-file", os.path.join(tmp, "runs.json"),
                                   "--now", "2026-12-02T00:00:00Z"])
            self.assertEqual(code, 0)
            with open(os.path.join(tmp, "uptime.json"), encoding="utf-8") as fh:
                out = json.load(fh)
            self.assertEqual(out["schema"], 1)
            self.assertEqual(out["months"]["2026-12"]["downtime_minutes"], 5)
            self.assertEqual(out["months"]["2026-12"]["uptime_percent"], 99.652)
            self.assertEqual(out["incidents"], [{"start": "2026-12-01T00:50:00Z", "end": "2026-12-01T00:55:00Z", "minutes": 5}])
            self.assertEqual(out["method"]["interval_minutes"], 5)


class FakeGitHub(BaseHTTPRequestHandler):
    """Just enough of the Actions API: runs filtered by created day, in pages, and a run's jobs."""
    runs = []
    seen_auth = set()

    def log_message(self, *args):
        pass

    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        FakeGitHub.seen_auth.add(self.headers.get("Authorization"))
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/repos/o/r/actions/workflows/status-probe.yml/runs":
            first, last = query["created"].split("..")
            hits = [r for r in self.runs if first <= r["created_at"] <= last]
            page, size = int(query.get("page", 1)), int(query["per_page"])
            body = {"total_count": len(hits), "workflow_runs": hits[(page - 1) * size: page * size]}
        elif url.path.startswith("/repos/o/r/actions/runs/") and url.path.endswith("/jobs"):
            run = next(r for r in self.runs if str(r["id"]) == url.path.split("/")[6])
            body = {"jobs": [{"steps": [{"name": "Ask the three endpoints", "conclusion": "success"},
                                        {"name": run["_failed_step"], "conclusion": "failure"}]}]}
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class FromTheApi(unittest.TestCase):
    def test_it_reads_paged_runs_and_asks_which_step_failed(self):
        runs = []
        for i, (when, _) in enumerate(every("2026-11-30T00:00:00Z", 5, 288 + 24)):   # the 30th and two hours of the 1st
            text = summarize.iso(when)
            runs.append({"id": i, "status": "completed", "event": "schedule", "head_branch": "main",
                         "conclusion": "success", "created_at": text, "run_started_at": text})
        runs[50].update(conclusion="failure", _failed_step=summarize.DOWN_STEP)
        runs[51].update(conclusion="failure", _failed_step="The probe is inconclusive")
        runs[52].update(event="pull_request")                       # a pull request's test probe: ignored
        runs.append({"id": 999, "status": "in_progress", "event": "schedule", "head_branch": "main",
                     "conclusion": None, "created_at": "2026-12-01T01:58:00Z", "run_started_at": "2026-12-01T01:58:00Z"})
        FakeGitHub.runs, FakeGitHub.seen_auth = runs, set()
        server = HTTPServer(("127.0.0.1", 0), FakeGitHub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        saved = {k: os.environ.get(k) for k in ("GITHUB_API_URL", "GITHUB_REPOSITORY", "GITHUB_TOKEN", "NO_PROXY", "no_proxy")}
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            os.environ.pop(name, None)
        os.environ.update(GITHUB_API_URL="http://127.0.0.1:%d" % server.server_port, GITHUB_REPOSITORY="o/r",
                          GITHUB_TOKEN="test-token", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(summarize.main(["--data-dir", tmp, "--now", "2026-12-01T02:00:00Z"]), 0)
                with open(os.path.join(tmp, "uptime.json"), encoding="utf-8") as fh:
                    out = json.load(fh)
        finally:
            server.shutdown()
            server.server_close()
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        day = out["days"]["2026-11-30"]
        # 288 runs that day: one down (04:10), one inconclusive (04:15), one ignored pull-request run (04:20).
        self.assertEqual((day["probes"], day["down_probes"], day["unmeasured_probes"]), (287, 1, 1))
        # The down probe speaks until the next real measurement, which is the 04:25 run: 15 minutes.
        self.assertEqual(day["down_s"], 900)
        self.assertEqual(day["up_s"], 86400 - 900)
        self.assertEqual(out["incidents"], [{"start": "2026-11-30T04:10:00Z", "end": "2026-11-30T04:25:00Z", "minutes": 15}])
        self.assertEqual(out["measuring_since"], "2026-11-30T00:00:00Z")
        self.assertEqual(FakeGitHub.seen_auth, {"Bearer test-token"})
        self.assertEqual(out["method"]["runs"], "https://github.com/o/r/actions/workflows/status-probe.yml")


# ── probe.py ──────────────────────────────────────────────────────────────────

class FakeSite(BaseHTTPRequestHandler):
    answers = {}

    def log_message(self, *args):
        pass

    def do_GET(self):
        status, headers, body = self.answers.get(self.path, (404, {}, "not found"))
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body.encode())))
        self.end_headers()
        self.wfile.write(body.encode())


HEALTHY = {
    "/health": (200, {}, "ok\n"),
    "/api/health": (200, {}, '{"status":"ok"}'),
    "/auth/oauth/providers": (200, {}, '{"providers":[{"id":"github"}]}'),
    "/control": (200, {}, "fine"),
}


class Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeSite)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_port
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            os.environ.pop(name, None)
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def run_probe(self, answers, base=None, control="/control"):
        FakeSite.answers = answers
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            os.environ["GITHUB_OUTPUT"] = out
            os.environ["GITHUB_STEP_SUMMARY"] = os.path.join(tmp, "summary")
            try:
                code = probe.main(["--base", base or self.base, "--control", self.base + control,
                                   "--attempts", "2", "--wait", "0", "--timeout", "2"])
                with open(out, encoding="utf-8") as fh:
                    written = dict(line.split("=", 1) for line in fh.read().splitlines())
                with open(os.environ["GITHUB_STEP_SUMMARY"], encoding="utf-8") as fh:
                    self.assertIn("| endpoint | result |", fh.read())
            finally:
                del os.environ["GITHUB_OUTPUT"], os.environ["GITHUB_STEP_SUMMARY"]
        self.assertEqual(code, 0)
        return written

    def test_all_healthy_is_up(self):
        self.assertEqual(self.run_probe(HEALTHY), {"state": "up", "failed": ""})

    def test_an_unhealthy_api_is_down_and_named(self):
        answers = dict(HEALTHY, **{"/api/health": (503, {}, '{"status":"unhealthy"}')})
        self.assertEqual(self.run_probe(answers), {"state": "down", "failed": "api"})

    def test_a_200_with_the_wrong_body_is_down(self):
        answers = dict(HEALTHY, **{"/health": (200, {}, "<html>High traffic</html>")})
        self.assertEqual(self.run_probe(answers), {"state": "down", "failed": "website"})

    def test_a_cdn_challenge_is_inconclusive_not_down(self):
        challenge = (403, {"cf-mitigated": "challenge"}, "<title>Just a moment...</title>")
        answers = dict(HEALTHY, **{"/health": challenge, "/api/health": challenge, "/auth/oauth/providers": challenge})
        self.assertEqual(self.run_probe(answers)["state"], "inconclusive")

    def test_a_challenge_beside_a_real_failure_is_down(self):
        answers = dict(HEALTHY, **{"/health": (403, {"cf-mitigated": "challenge"}, "x"),
                                   "/api/health": (500, {}, "boom")})
        self.assertEqual(self.run_probe(answers), {"state": "down", "failed": "website,api"})

    def test_nothing_answers_but_the_runner_is_online_is_down(self):
        dead = "http://127.0.0.1:9"       # nothing listens on the discard port
        self.assertEqual(self.run_probe(HEALTHY, base=dead)["state"], "down")

    def test_nothing_answers_and_the_control_fails_too_is_inconclusive(self):
        dead = "http://127.0.0.1:9"
        self.assertEqual(self.run_probe(HEALTHY, base=dead, control="/gone")["state"], "inconclusive")

    def test_a_second_try_that_succeeds_is_up(self):
        calls = {"n": 0}

        class Flaky(dict):
            def get(self, path, default=None):
                if path == "/health":
                    calls["n"] += 1
                    if calls["n"] == 1:
                        return (502, {}, "bad gateway")
                return HEALTHY.get(path, default)

        self.assertEqual(self.run_probe(Flaky()), {"state": "up", "failed": ""})
        self.assertEqual(calls["n"], 2)


if __name__ == "__main__":
    unittest.main()
