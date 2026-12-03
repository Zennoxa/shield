#!/usr/bin/env bash
# docker/prepare.sh TAG DIR
#
# Downloads the Linux binaries of release TAG of this repository, checks them
# against that release's SHA256SUMS, and lays them out as the build context for
# docker/Dockerfile: DIR/linux/amd64/shield and DIR/linux/arm64/shield.
# Any missing file or checksum mismatch stops it before anything is built.
set -euo pipefail

TAG=${1:?usage: docker/prepare.sh TAG DIR}
OUT=${2:?usage: docker/prepare.sh TAG DIR}
REPO=${GITHUB_REPOSITORY:-Zennoxa/shield}

if [[ ! "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "not a release tag (vMAJOR.MINOR.PATCH): $TAG" >&2
  exit 1
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

for f in SHA256SUMS shield-linux-amd64 shield-linux-arm64; do
  curl --proto '=https' --tlsv1.2 -fsSL --retry 3 -o "$tmp/$f" \
    "https://github.com/$REPO/releases/download/$TAG/$f"
done

# Only the two Linux lines, and both must be there: a missing line counts as a
# mismatch.
grep -E '^[0-9a-f]{64}  shield-linux-(amd64|arm64)$' "$tmp/SHA256SUMS" > "$tmp/linux.sums" || true
if [ "$(wc -l < "$tmp/linux.sums")" -ne 2 ]; then
  echo "SHA256SUMS of $TAG does not list both Linux binaries" >&2
  exit 1
fi
(cd "$tmp" && sha256sum -c linux.sums)

for arch in amd64 arm64; do
  install -D -m 0755 "$tmp/shield-linux-$arch" "$OUT/linux/$arch/shield"
done

# The binary must say it is this release.
if [ "$(uname -m)" = x86_64 ]; then
  "$OUT/linux/amd64/shield" version | grep -F "$TAG"
fi
