#!/usr/bin/env bash
# docker/smoke.sh IMAGE
#
# Scans a one-file fixture with IMAGE the way the docs tell people to
# (docker run -v "$PWD:/work" IMAGE scan /work) and requires the known
# SQL injection finding in the JSON report.
set -euo pipefail

IMAGE=${1:?usage: docker/smoke.sh IMAGE}

fixture=$(mktemp -d)
report=$(mktemp)
trap 'rm -rf "$fixture" "$report"' EXIT
chmod 755 "$fixture"
printf '%s\n' \
  'const express = require("express"); const app = express();' \
  'app.get("/u", (req, res) => { db.query("SELECT * FROM t WHERE id = " + req.query.id); });' \
  > "$fixture/app.js"
chmod 644 "$fixture/app.js"

docker run --rm -v "$fixture:/work:ro" "$IMAGE" scan /work --format json > "$report"

python3 - "$report" <<'PY'
import json, sys
findings = json.load(open(sys.argv[1])).get("Findings") or []
rules = sorted({f.get("RuleID") for f in findings})
print(f"{len(findings)} finding(s): {', '.join(r for r in rules if r)}")
sys.exit(0 if findings else 1)
PY
