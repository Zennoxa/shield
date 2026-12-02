# OWASP Benchmark v1.2 — Zennoxa Shield result

[`benchmark.json`](benchmark.json) is the canonical, first-party result Shield
publishes for the [OWASP Benchmark v1.2](https://owasp.org/www-project-benchmark/)
suite (2,740 labelled Java test cases). It is **Shield-only** — it contains no
competitor data.

**Headline (measured on the v0.8.0 release binary, 2026-11-16):** Benchmark Score **+1.000** when the whole benchmark project is scanned: all 1,415 vulnerable cases reported, none of the 1,325 safe ones. Scanning only the `testcode` folder gives **+0.912** (recall 91.2%, no false positive), because 124 cases depend on helper classes and a properties file outside that folder. v0.7.0 scored +0.582 (92.5% precision, 63.7% recall) either way.
Score = True Positive Rate − False Positive Rate (Youden's J); higher is better.

## Reproduce it yourself

One script, no account. It needs bash, curl, git, python3 and sha256sum (or
shasum, or openssl).

```sh
git clone https://github.com/Zennoxa/shield && cd shield
bench/owasp/reproduce.sh v0.8.0                   # the headline: the whole BenchmarkJava checkout, +1.000
bench/owasp/reproduce.sh --testcode-only v0.8.0   # only the testcode folder, +0.912
```

[`reproduce.sh`](reproduce.sh) downloads the v0.8.0 binary for your OS (Linux or
macOS, amd64 or arm64) and checks it against the release's `SHA256SUMS`, fetches
`OWASP-Benchmark/BenchmarkJava` at the commit pinned in `benchmark.json`
(`dataset.commit`) and checks `expectedresults-1.2.csv` against the pinned
sha256. A checksum that is missing or does not match stops the run before
anything is scanned. It checks BenchmarkJava out with no line-ending
conversion, whatever your git settings and attributes files
(`core.autocrlf=false`, `core.eol=lf` and `* -text` in the checkout's
`.git/info/attributes`), and it refuses a checkout with local changes,
untracked or ignored files (a build in `target/`, for example), because the
scan would read them. It then runs `shield scan`, scores the findings with
[`score.py`](score.py), compares the overall Benchmark Score with
`benchmark.json` (tolerance 0.005) and ends with `REPRODUCED` or
`NOT REPRODUCED`. `make benchmark-owasp TAG=v0.8.0` and
`make benchmark-owasp-testcode TAG=v0.8.0` run the same two commands.

Options:

```sh
SHIELD_BIN=/path/to/shield bench/owasp/reproduce.sh           # score a shield binary you already have (not checked against SHA256SUMS)
OWASP_BENCH=/path/to/BenchmarkJava bench/owasp/reproduce.sh   # reuse a fresh, never-built checkout of the pinned commit, with LF line endings
BENCH_OUT=/path/to/dir bench/owasp/reproduce.sh               # where downloads and results go (default: ./shield-owasp-out)
```

By hand, with the CLI installed and verified:

1. `git clone https://github.com/OWASP-Benchmark/BenchmarkJava && git -C BenchmarkJava checkout 695a293db67d508d7584b0a5297d160ad13f8d59`
2. `shield scan BenchmarkJava --format json --output findings.json` (for the second figure, scan `BenchmarkJava/src/main/java/org/owasp/benchmark/testcode`)
3. `python3 bench/owasp/score.py findings.json BenchmarkJava/expectedresults-1.2.csv`

`score.py` uses only the Python standard library. A finding counts for a test
case when it is reported in that case's file and its CWE matches the case's
category (for the crypto category CWE-326 and CWE-310 count as well as CWE-327;
counting CWE-327 alone gives the same v0.8.0 figures). It prints the
per-category and overall scorecard; `--json` prints it as JSON, and it exits
non-zero when the overall score is below `--threshold` (default 0.44).

A perfect score means the engine models the code shapes this suite is built from. It is not a claim about other code: on NIST Juliet for Java, which was not used during development, the data-flow findings of v0.8.0 catch 51.9% of the vulnerable cases and flag none of the fixed variants.

The scan is produced by the **downloadable binary** on a **public** suite, and the
scorer is published next to the result. To compare other scanners, use OWASP's own
published scorecards (run every tool at its default configuration).

> "OWASP" and "OWASP Benchmark" are trademarks of the OWASP Foundation, used for
> identification only; this project is not affiliated with or endorsed by the
> OWASP Foundation.
