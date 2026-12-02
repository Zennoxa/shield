#!/usr/bin/env bash
# Reproduce Zennoxa Shield's published OWASP Benchmark v1.2 score from the
# released binary. No Go toolchain, no account: bash, curl, git, python3 and
# sha256sum (or shasum, or openssl) are all it needs.
#
#   bench/owasp/reproduce.sh [--testcode-only] [TAG]
#
#   TAG              the release to download (default: tool.release in benchmark.json)
#   --testcode-only  scan only src/main/java/org/owasp/benchmark/testcode and compare
#                    with benchmark.testcode_folder_only. Without it the whole
#                    BenchmarkJava checkout is scanned and compared with
#                    benchmark.overall, the published headline.
#
# Environment:
#   SHIELD_BIN=/path/to/shield   score a binary you already have instead of
#                                downloading TAG (it is not checked against SHA256SUMS)
#   OWASP_BENCH=/path/to/BenchmarkJava
#                                use an existing checkout; it must be a fresh checkout
#                                of the commit pinned in benchmark.json: no local
#                                changes, no untracked or ignored files (no build in
#                                target/), checked out with no line-ending
#                                conversion (core.autocrlf=false, core.eol=lf and
#                                '* -text' in its .git/info/attributes)
#   BENCH_OUT=dir                where the binary, the checkout, findings.json,
#                                score.json and scan.log go (default: ./shield-owasp-out)
#   TOLERANCE=0.005              how far the score may drift from benchmark.json
#
# Checks that never relax: the downloaded binary must match its line in the
# release's SHA256SUMS, the checkout must be at the pinned commit with no local
# changes and no untracked or ignored files, and the ground-truth CSV must match
# the pinned sha256. A missing checksum counts as a mismatch. Any failed check
# stops the run before the scan. The checkout this script fetches is made with
# core.autocrlf=false, core.eol=lf and "* -text" in its .git/info/attributes,
# so it holds the files exactly as committed, whatever your own git settings
# and attributes files.
#
# Exit status: 0 REPRODUCED; 1 NOT REPRODUCED or a failed check; 2 usage error
# or a missing tool.
set -euo pipefail

usage() {
  echo "usage: bench/owasp/reproduce.sh [--testcode-only] [TAG]"
  echo "  default          scan the whole BenchmarkJava checkout (benchmark.overall)"
  echo "  --testcode-only  scan only the testcode folder (benchmark.testcode_folder_only)"
  echo "  TAG              release to download, for example v0.8.0 (default: tool.release)"
}
die() { echo "error: $*" >&2; exit 1; }
usage_error() { echo "error: $*" >&2; usage >&2; exit 2; }
setup_error() { echo "error: $*" >&2; exit 2; }

SCOPE=whole
TAG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --testcode-only) SCOPE=testcode ;;
    -h|--help) usage; exit 0 ;;
    -*) usage_error "unknown option: $1" ;;
    *) [ -z "$TAG" ] || usage_error "more than one TAG: $TAG and $1"; TAG="$1" ;;
  esac
  shift
done

for tool in curl git python3; do
  command -v "$tool" >/dev/null 2>&1 || { echo "missing: $tool" >&2; exit 2; }
done
if command -v sha256sum >/dev/null 2>&1; then
  sha256() { sha256sum "$1" | awk '{print $1}'; }
elif command -v shasum >/dev/null 2>&1; then
  sha256() { shasum -a 256 "$1" | awk '{print $1}'; }
elif command -v openssl >/dev/null 2>&1; then
  sha256() { openssl dgst -sha256 "$1" | awk '{print $NF}'; }
else
  echo "missing: sha256sum, shasum or openssl" >&2; exit 2
fi
# is_hex VALUE N: VALUE is exactly N lowercase hex digits.
is_hex() { [ "${#1}" -eq "$2" ] && [ -z "$(printf '%s' "$1" | tr -d '0-9a-f')" ]; }

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
META="$HERE/benchmark.json"
SCORER="$HERE/score.py"
[ -f "$META" ] && [ -f "$SCORER" ] || { echo "benchmark.json and score.py must sit next to this script" >&2; exit 2; }

# A value from benchmark.json; an absent, null or empty value stops the run.
meta() {
  python3 -I - "$META" "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."):
    d = d.get(k) if isinstance(d, dict) else None
if d is None or d == "":
    sys.exit("error: benchmark.json has no value for " + sys.argv[2])
print(d)
PY
}

RELEASE="$(meta tool.release)"
[ -n "$TAG" ] || TAG="$RELEASE"
case "$TAG" in
  v[0-9]*) case "$TAG" in *[!0-9A-Za-z.+-]*) usage_error "TAG must be a release tag such as v0.8.0" ;; esac ;;
  *) usage_error "TAG must be a release tag such as v0.8.0" ;;
esac
if [ "$SCOPE" = testcode ]; then
  EXPECT="$(meta benchmark.testcode_folder_only.overall.benchmark_score)"
  SCOPE_LABEL="the testcode folder only"
else
  EXPECT="$(meta benchmark.overall.benchmark_score)"
  SCOPE_LABEL="the whole BenchmarkJava checkout"
fi
BENCH_COMMIT="$(meta dataset.commit)"
GT_NAME="$(meta dataset.ground_truth)"
GT_SHA="$(meta dataset.ground_truth_sha256)"
is_hex "$BENCH_COMMIT" 40 || die "benchmark.json dataset.commit is not a full commit id: $BENCH_COMMIT"
is_hex "$GT_SHA" 64 || die "benchmark.json dataset.ground_truth_sha256 is not a sha256: $GT_SHA"
TOL="${TOLERANCE:-0.005}"
OUT="${BENCH_OUT:-$PWD/shield-owasp-out}"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"

# 1. The binary: an explicit SHIELD_BIN, or the tagged release asset, checksum-verified.
if [ -n "${SHIELD_BIN:-}" ]; then
  BIN="$SHIELD_BIN"
  [ -f "$BIN" ] && [ -x "$BIN" ] || setup_error "SHIELD_BIN is not an executable file: $BIN"
  LABEL="$BIN"
  echo ">> using SHIELD_BIN=$BIN (not checked against a release SHA256SUMS)"
else
  case "$(uname -s)" in
    Linux) os=linux ;;
    Darwin) os=darwin ;;
    *) setup_error "no release binary for $(uname -s); pass SHIELD_BIN=/path/to/shield" ;;
  esac
  case "$(uname -m)" in
    x86_64|amd64) arch=amd64 ;;
    arm64|aarch64) arch=arm64 ;;
    *) setup_error "no release binary for $(uname -m); pass SHIELD_BIN=/path/to/shield" ;;
  esac
  # A shell running under Rosetta on Apple silicon reports x86_64; the native binary is the right one.
  if [ "$os" = darwin ] && [ "$arch" = amd64 ] && [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" = "1" ]; then
    arch=arm64
  fi
  asset="shield-${os}-${arch}"
  base="https://github.com/Zennoxa/shield/releases/download/${TAG}"
  [ "$TAG" = "$RELEASE" ] || echo "note: benchmark.json publishes the figures of ${RELEASE}; ${TAG} is compared with them" >&2
  echo ">> downloading ${asset} and SHA256SUMS from release ${TAG} ..."
  # An unverified download is deleted, so it cannot be run by mistake later.
  reject() { rm -f "$OUT/$asset"; die "$*"; }
  rm -f "$OUT/$asset" "$OUT/SHA256SUMS"
  curl -fsSL --retry 3 "${base}/${asset}" -o "$OUT/$asset" || reject "download failed: ${base}/${asset}"
  curl -fsSL --retry 3 "${base}/SHA256SUMS" -o "$OUT/SHA256SUMS" || reject "download failed: ${base}/SHA256SUMS"
  expected="$(awk -v a="$asset" '$2 == a || $2 == "*" a { n++; h = $1 } END { if (n == 1) print h }' "$OUT/SHA256SUMS")"
  [ -n "$expected" ] || reject "the SHA256SUMS of ${TAG} does not have exactly one line for ${asset}"
  is_hex "$expected" 64 || reject "the SHA256SUMS line for ${asset} is not a sha256: ${expected}"
  actual="$(sha256 "$OUT/$asset")"
  [ "$actual" = "$expected" ] || reject "SHA256 mismatch for ${asset}: SHA256SUMS says ${expected}, the download is ${actual}"
  chmod +x "$OUT/$asset"
  BIN="$OUT/$asset"
  LABEL="$TAG"
  echo ">> verified ${asset} sha256=${actual}"
fi
echo ">> $("$BIN" version 2>&1 | head -n 1)"

# 2. The dataset at the pinned commit, and its ground truth at the pinned checksum.
if [ -n "${OWASP_BENCH:-}" ]; then
  BENCH="$OWASP_BENCH"
  [ -d "$BENCH" ] || setup_error "OWASP_BENCH is not a directory: $BENCH"
  fix="use a fresh checkout of ${BENCH_COMMIT}, or unset OWASP_BENCH to let this script fetch one"
else
  BENCH="$OUT/BenchmarkJava"
  fix="remove $BENCH and run again for a fresh checkout"
  if [ ! -e "$BENCH" ]; then
    echo ">> fetching OWASP-Benchmark/BenchmarkJava @ ${BENCH_COMMIT} ..."
    # The files exactly as committed, whatever the user's git settings:
    # core.autocrlf=true, core.eol=crlf or an eol attribute in a global
    # attributes file would check them out with CRLF, and the ground-truth CSV
    # would no longer match its pinned sha256. .git/info/attributes outranks
    # every other attributes file, and "* -text" there turns conversion off.
    if ! { git init -q "$BENCH" &&
           mkdir -p "$BENCH/.git/info" &&
           echo '* -text' >"$BENCH/.git/info/attributes" &&
           git -C "$BENCH" config core.autocrlf false &&
           git -C "$BENCH" config core.eol lf &&
           git -C "$BENCH" remote add origin https://github.com/OWASP-Benchmark/BenchmarkJava &&
           git -C "$BENCH" fetch -q --depth 1 origin "$BENCH_COMMIT" &&
           git -C "$BENCH" checkout -q --detach FETCH_HEAD; }; then
      rm -rf "${BENCH:?}"
      die "could not fetch BenchmarkJava at ${BENCH_COMMIT}"
    fi
  else
    echo ">> reusing $BENCH"
  fi
fi
have="$(git -C "$BENCH" rev-parse --verify -q HEAD 2>/dev/null || true)"
[ "$have" = "$BENCH_COMMIT" ] || die "$BENCH is at ${have:-no commit}, benchmark.json pins ${BENCH_COMMIT}; ${fix}"
# Ignored paths count too: the scan reads them, and BenchmarkJava's .gitignore
# covers target/ (the build output), src/WEB-INF/ and testfiles/. An explicit
# --untracked-files keeps a status.showUntrackedFiles=no setting from hiding them.
changes="$(git -C "$BENCH" status --porcelain --ignored --untracked-files=normal)" ||
  die "cannot read the git status of $BENCH"
if [ -n "$changes" ]; then
  echo "error: $BENCH has local changes, untracked or ignored files (a build, for example), and the scan would read them; ${fix}" >&2
  sed -n '1,10s/^/  /p' <<<"$changes" >&2
  exit 1
fi
GT="$BENCH/$GT_NAME"
[ -f "$GT" ] || die "$GT_NAME not found in $BENCH"
gt_actual="$(sha256 "$GT")"
[ "$gt_actual" = "$GT_SHA" ] || die "$GT_NAME sha256 is ${gt_actual}, benchmark.json pins ${GT_SHA}. If git checked it out with CRLF line endings (core.autocrlf=true, core.eol=crlf or an eol=crlf attribute), it cannot match: check BenchmarkJava out without line-ending conversion (core.autocrlf=false, core.eol=lf, '* -text' in .git/info/attributes), as this script does for the checkout it fetches; ${fix}"
echo ">> verified ${GT_NAME} sha256=${gt_actual}"

if [ "$SCOPE" = testcode ]; then
  TARGET="$BENCH/src/main/java/org/owasp/benchmark/testcode"
else
  TARGET="$BENCH"
fi
[ -d "$TARGET" ] || die "scan target not found: $TARGET"

# 3. Scan and score.
FINDINGS="$OUT/findings.json"
rm -f "$FINDINGS" "$OUT/score.json"
echo ">> scanning ${SCOPE_LABEL} ..."
scan_rc=0
"$BIN" scan "$TARGET" --format json --output "$FINDINGS" >"$OUT/scan.log" 2>&1 || scan_rc=$?
grep -E 'SAST:|Results:' "$OUT/scan.log" || true
if [ ! -s "$FINDINGS" ]; then
  tail -n 20 "$OUT/scan.log" >&2
  echo "NOT REPRODUCED: the scan wrote no findings file (exit ${scan_rc}); log: $OUT/scan.log"
  exit 1
fi
[ "$scan_rc" -eq 0 ] || echo "warning: shield scan exited ${scan_rc}; scoring the findings it wrote (log: $OUT/scan.log)" >&2
# --threshold -1: score.py's own pass/fail gate is not used here; step 4 compares.
if ! python3 -I "$SCORER" "$FINDINGS" "$GT" --threshold -1 --json >"$OUT/score.json" 2>"$OUT/score.log"; then
  cat "$OUT/score.log" >&2
  echo "NOT REPRODUCED: score.py could not score $FINDINGS"
  exit 1
fi
python3 -I "$SCORER" "$FINDINGS" "$GT" --threshold -1 2>/dev/null || true

# 4. Compare with the published number.
python3 -I - "$OUT/score.json" "$EXPECT" "$TOL" "$LABEL" "$SCOPE_LABEL" <<'PY'
import json, sys
got = json.load(open(sys.argv[1]))["overall"]["benchmark_score"]
exp, tol, label, scope = float(sys.argv[2]), float(sys.argv[3]), sys.argv[4], sys.argv[5]
delta = got - exp
print(f"\nmeasured {got:+.4f}   published {exp:+.3f}   delta {delta:+.4f}   tolerance {tol}")
if abs(delta) <= tol:
    print(f"REPRODUCED: {label} scores {got:+.3f} on OWASP Benchmark v1.2, scanning {scope}")
    sys.exit(0)
print(f"NOT REPRODUCED: {label} scores {got:+.3f} scanning {scope}; benchmark.json publishes {exp:+.3f}")
sys.exit(1)
PY
