#!/bin/sh
# Build the Harness image from this folder so that its ID is the one the code pins. Needs Docker with BuildKit, the
# containerd image store and the `docker` build driver (Docker Desktop's default), and network access to Docker Hub,
# the npm registry and snapshot.debian.org. Prints the image ID; exits 0 when it matches the pin, 2 when it does not.
set -eu
cd "$(dirname "$0")"
SOURCE_DATE_EPOCH=1765018800      # 2025-12-06T11:00:00Z, the time of every file and history entry; part of the ID, never change it alone
DEBIAN_SNAPSHOT=20261206T110000Z  # the Debian archive as it was at 2026-12-06 11:00 UTC
TAG=knowledge-os-harness:dsh-0.2.2-rc.5
STORE=$(docker info --format '{{json .DriverStatus}}') || { echo "docker info failed: is Docker running?" >&2; exit 1; }
printf '%s' "$STORE" | grep -q 'io.containerd.snapshotter' \
  || { echo "Docker does not use the containerd image store; the image ID would mean something else" >&2; exit 1; }
META=$(mktemp)
trap 'rm -f "$META"' EXIT
docker buildx build --platform linux/arm64 --no-cache --provenance=false --sbom=false \
  --build-arg SOURCE_DATE_EPOCH="$SOURCE_DATE_EPOCH" --build-arg DEBIAN_SNAPSHOT="$DEBIAN_SNAPSHOT" \
  --metadata-file "$META" --output "type=image,name=$TAG,rewrite-timestamp=true" . >&2
ID=$(sed -n 's/.*"containerimage.digest": *"\(sha256:[0-9a-f]*\)".*/\1/p' "$META" | head -1)
[ -n "$ID" ] && [ "$(docker image inspect "$ID" --format '{{.Id}}' 2>/dev/null)" = "$ID" ] \
  || { echo "this build's image is not in Docker (is the build driver 'docker'?)" >&2; exit 1; }
# The Debian packages must be the ones the image was accepted with.
docker run --rm --pull never --network none --entrypoint dpkg-query "$ID" -W -f '${Package}=${Version}\n' \
  | LC_ALL=C sort | diff - debian-packages.txt >&2 || { echo "Debian packages differ from debian-packages.txt" >&2; exit 1; }
echo "$ID"
PIN=$(sed -n 's/^IMAGE = "\([^"]*\)".*/\1/p' ../src/memory_os/harness_worker.py)
if [ "$ID" = "$PIN" ]; then echo "matches the pin" >&2; else echo "differs from the pin $PIN (see README.md)" >&2; exit 2; fi
