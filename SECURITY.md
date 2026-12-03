# Security Policy

Security is what Zennoxa Shield is for — we take reports about Shield itself just as seriously.

## Reporting a vulnerability

**Please report vulnerabilities privately — do not open a public issue.**

Use GitHub's private vulnerability reporting:
**[Report a vulnerability →](https://github.com/Zennoxa/shield/security/advisories/new)**

This opens a private advisory visible only to you and the maintainers.

Please include:
- A clear description of the issue and its impact
- Steps to reproduce (and the CLI version from `shield version`, if relevant)
- Any proof-of-concept, logs, or affected endpoints

## What to expect

- **Acknowledgement** within **3 business days**
- A **triage assessment** and, where valid, a remediation timeline
- Credit in the advisory once a fix ships, if you'd like it

Please give us reasonable time to remediate before any public disclosure. We will not pursue or support legal action against good-faith research that respects this policy and avoids privacy violations, data destruction, or service disruption.

## Scope

- **This repository** — the Shield CLI and documentation.
- **The hosted service** at [zennoxa.com](https://zennoxa.com) — use the same private reporting channel above.

## Supported versions

The **latest CLI release** is supported. The hosted service is continuously updated.

## Verify the Docker image

The Docker image `hamelin01/shield-cli` is published by the [Publish Docker image](.github/workflows/publish-image.yml) workflow of this repository. It builds the image from a release's own Linux binaries, after checking them against that release's `SHA256SUMS`, for linux/amd64 and linux/arm64. It then signs the image with [cosign](https://github.com/sigstore/cosign) keyless signing (Sigstore). The image is signed by digest, so one signature covers both tags of a release, `vX.Y.Z` and `latest`.

Check an image before you run it:

```bash
cosign verify hamelin01/shield-cli:v0.8.0 \
  --certificate-identity-regexp '^https://github\.com/Zennoxa/shield/\.github/workflows/publish-image\.yml@refs/(heads/main|tags/v[0-9]+\.[0-9]+\.[0-9]+)$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Replace `v0.8.0` with the release you use, or check `latest`. The command accepts only a signature made by that workflow in this repository, run from `main` or from a release tag. If `cosign verify` fails, do not run the image.

Images from v0.8.0 on are signed. Tags published before v0.8.0 are unsigned.

This covers the Docker image only. The release binaries are not signed (see the [README](./README.md#manual-download)); check them against the release's `SHA256SUMS`.

Thank you for helping keep Shield and its users safe.
