# The Docker image hamelin01/shield-cli, built from the Linux binaries of a
# published release: the same files as the release assets, checked against the
# release's SHA256SUMS by docker/prepare.sh before they get here. Nothing is
# compiled in this image.
#
#   docker run --rm -v "$PWD:/work" hamelin01/shield-cli scan /work
#
# Built and signed by .github/workflows/publish-image.yml; see SECURITY.md.
FROM alpine:3.24

ARG TARGETARCH

# ca-certificates for the HTTPS calls the CLI can make (--deps looks packages up
# on OSV, --submit uploads findings). The non-root user keeps uid 10001, as in
# the earlier images, so files written to a mounted /work get the same owner.
RUN apk add --no-cache ca-certificates \
 && adduser -D -u 10001 appuser

COPY linux/${TARGETARCH}/shield /usr/local/bin/shield

WORKDIR /work
USER appuser
ENTRYPOINT ["shield"]
