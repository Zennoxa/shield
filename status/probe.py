#!/usr/bin/env python3
"""One uptime probe of zennoxa.com, run by .github/workflows/status-probe.yml.

It asks the three public endpoints that the site's own status page checks
(https://zennoxa.com/status) and says whether each gave its healthy answer:

  website   GET /health                  the text "ok"
  api       GET /api/health              {"status": "ok"}
  sign-in   GET /auth/oauth/providers    {"providers": [...]}

An endpoint gets up to three tries, ten seconds apart, so one dropped packet
is not an outage. The probe then reports one of three states:

  up            every endpoint gave its healthy answer
  down          at least one did not, and this runner is online
  inconclusive  the probe cannot tell: nothing answered and a control address
                did not answer either (the runner is offline), or an answer
                was a bot challenge from the CDN and never reached the site

The state goes to GITHUB_OUTPUT as `state=...` (with `failed=...` naming the
endpoints that failed) and a table of the answers goes to GITHUB_STEP_SUMMARY,
when those are set. The exit status is 0 whatever the state: the workflow turns
the state into the run's conclusion, and README.md says how that is read back.

Python 3.8+, standard library only.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE_URL = "https://zennoxa.com"
# Asked only when nothing at all answered, to tell "the site is down" from
# "this runner has no network". Any address GitHub's own runners always reach.
CONTROL_URL = "https://api.github.com/zen"
USER_AGENT = "zennoxa-status-probe (+https://github.com/Zennoxa/shield/tree/main/status)"
ATTEMPTS = 3
RETRY_WAIT_S = 10
TIMEOUT_S = 10


def _is_ok_text(body):
    return body.strip() == "ok"


def _json_object(body):
    try:
        value = json.loads(body)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


# The same three checks, and the same idea of "healthy", as the status page
# (apps/dashboard/src/lib/statusChecks.ts in the product's source).
CHECKS = [
    ("website", "/health", _is_ok_text),
    ("api", "/api/health", lambda body: _json_object(body).get("status") == "ok"),
    ("sign-in", "/auth/oauth/providers", lambda body: isinstance(_json_object(body).get("providers"), list)),
]


def fetch(url, timeout=TIMEOUT_S):
    """GET url. Returns (status, headers, body, milliseconds); status 0 means no answer."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*",
                                               "Cache-Control": "no-cache"})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            status, headers, raw = res.status, res.headers, res.read(65536)
    except urllib.error.HTTPError as exc:
        status, headers, raw = exc.code, exc.headers, exc.read(65536)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return 0, {}, str(getattr(exc, "reason", exc)), int((time.monotonic() - started) * 1000)
    ms = int((time.monotonic() - started) * 1000)
    return status, {k.lower(): v for k, v in headers.items()}, raw.decode("utf-8", "replace"), ms


def is_challenge(status, headers, body):
    """A bot challenge from the CDN: the request never reached the site."""
    if headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    return status in (403, 429, 503) and ("challenge-platform" in body or "Just a moment" in body)


def run_check(name, url, healthy, attempts=ATTEMPTS, wait_s=RETRY_WAIT_S, timeout=TIMEOUT_S):
    """Returns {name, result: ok | fail | challenge, detail, ms, tries, answered}.

    answered is True when any try got an HTTP answer at all, healthy or not.
    """
    last = {"name": name, "result": "fail", "detail": "not tried", "ms": 0, "tries": 0, "answered": False}
    answered = False
    for attempt in range(1, attempts + 1):
        status, headers, body, ms = fetch(url, timeout)
        answered = answered or status != 0
        last = {"name": name, "ms": ms, "tries": attempt, "answered": answered}
        if status == 200 and healthy(body):
            last.update(result="ok", detail="HTTP 200")
            return last
        if is_challenge(status, headers, body):
            last.update(result="challenge", detail="HTTP %d, a bot challenge from the CDN" % status)
        elif status == 0:
            last.update(result="fail", detail="no answer (%s)" % body[:80])
        elif status == 200:
            last.update(result="fail", detail="HTTP 200 but not the healthy answer")
        else:
            last.update(result="fail", detail="HTTP %d" % status)
        if attempt < attempts:
            time.sleep(wait_s)
    return last


def decide(results, control_ok):
    """The state for a list of check results. control_ok is a callable, asked only if needed."""
    failed = [r for r in results if r["result"] != "ok"]
    if not failed:
        return "up"
    if any(r["result"] == "challenge" for r in failed) and all(r["result"] != "fail" for r in failed):
        return "inconclusive"
    # Nothing answered at all: the site may be unreachable, or this runner may be.
    if not any(r["answered"] for r in results) and not control_ok():
        return "inconclusive"
    return "down"


def main(argv=None):
    ap = argparse.ArgumentParser(description="One uptime probe of the site's three health endpoints.")
    ap.add_argument("--base", default=os.environ.get("STATUS_BASE_URL", BASE_URL))
    ap.add_argument("--control", default=CONTROL_URL)
    ap.add_argument("--attempts", type=int, default=ATTEMPTS)
    ap.add_argument("--wait", type=float, default=RETRY_WAIT_S)
    ap.add_argument("--timeout", type=float, default=TIMEOUT_S)
    args = ap.parse_args(argv)
    base = args.base.rstrip("/")

    results = [run_check(name, base + path, healthy, args.attempts, args.wait, args.timeout)
               for name, path, healthy in CHECKS]
    state = decide(results, lambda: fetch(args.control, args.timeout)[0] == 200)
    failed = ",".join(r["name"] for r in results if r["result"] != "ok")

    print("state: %s" % state)
    for r in results:
        print("  %-8s %-9s %s, %d ms, %d %s" % (r["name"], r["result"], r["detail"], r["ms"], r["tries"],
                                                "try" if r["tries"] == 1 else "tries"))

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("state=%s\nfailed=%s\n" % (state, failed))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        rows = "".join("| %s | %s | %s | %d ms | %d |\n" % (r["name"], r["result"], r["detail"], r["ms"], r["tries"])
                       for r in results)
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("## %s: %s\n\n| endpoint | result | answer | time | tries |\n|---|---|---|---|---|\n%s"
                     % (base, state, rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
