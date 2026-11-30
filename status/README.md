# Uptime of zennoxa.com: how it is measured

The uptime figures on <https://zennoxa.com/status> come from this folder. The measuring is
done by GitHub's runners, not by our own servers, and every measurement is a public
workflow run that anyone can open.

## The probe

Every five minutes the [Status probe](../.github/workflows/status-probe.yml) workflow runs
[`probe.py`](./probe.py) on a GitHub-hosted runner. It asks the same three endpoints the
status page itself checks:

| Endpoint | Healthy answer | What it shows |
|---|---|---|
| `GET /health` | the text `ok` | the web server for the site and the dashboard answers |
| `GET /api/health` | `{"status":"ok"}` | the API answers and can reach its database |
| `GET /auth/oauth/providers` | `{"providers":[...]}` | the sign-in service answers |

Each endpoint gets up to three tries, ten seconds apart. The run then ends in one of three ways:

| Run | Meaning |
|---|---|
| green | **up**: all three endpoints gave their healthy answer |
| red at the step "The site is down" | **down**: at least one endpoint did not |
| red anywhere else, or cancelled | **no measurement**: the runner was offline, the CDN answered with a bot challenge, or the run itself broke |

## The figure

Once an hour the [Status summary](../.github/workflows/status-summary.yml) workflow runs
[`summarize.py`](./summarize.py), which reads the probe's runs and writes
[`uptime.json`](../../status-data/uptime.json) to the `status-data` branch.

- A measurement speaks for the time until the next one, for at most 15 minutes.
- Time that no measurement covers is **not measured**. It is never counted as up.
- For a calendar month, **uptime = up time / (up time + down time)**, and
  **measured = (up time + down time) / time since measuring began** in that month.
- Both are rounded down. Days and months are UTC.

## What this does not tell you

- **One vantage point.** The probe runs from GitHub's network. A problem that only some
  regions or networks see can be missed, and a problem between GitHub and the site counts
  as down.
- **Five-minute resolution.** An outage shorter than the gap between two probes can go
  unseen, and one failed probe counts as down until the next probe.
- **GitHub's scheduler is not a clock.** It delays or skips scheduled runs when it is busy.
  Those minutes show up as not measured, which is why the measured share is published
  next to the uptime.
- **Three endpoints, not the product.** A green run does not prove that a full sign-in or
  a scan works.

## uptime.json

| Field | Content |
|---|---|
| `measuring_since` | the time of the first measurement |
| `months` | per `YYYY-MM`: `uptime_percent`, `measured_percent`, `downtime_minutes`, `up_s`, `down_s`, `probes`, `down_probes`, and `complete` (false for the month in progress) |
| `incidents` | the last 50 down periods: `start`, `end`, `minutes` |
| `days` | per UTC day: `up_s`, `down_s`, `probes`, `down_probes`, `unmeasured_probes` |
| `method` | the probe interval, the 15-minute cap, and links to the runs |

## Run it yourself

```bash
python3 status/probe.py                                  # one probe, prints the state
python3 -m unittest discover -s status -v                # the tests
GITHUB_REPOSITORY=Zennoxa/shield GITHUB_TOKEN=<a token that can read Actions> \
  python3 status/summarize.py --data-dir /tmp/uptime     # recompute the last three days
```
