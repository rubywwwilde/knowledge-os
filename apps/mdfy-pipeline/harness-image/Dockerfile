# The Harness image, built so that the same recipe gives the same image ID on any machine that meets the conditions build.sh checks: the base is pinned by
# digest, npm installs from the lockfile (Node's compile cache in /tmp stays out of the layer), Debian packages come from snapshot.debian.org at a fixed moment, caches
# stay out of the layers, and build.sh sets every timestamp. Build it only with build.sh.
FROM node:24.12.0-bookworm-slim@sha256:7326fb2dbdce998edd72140946851be64ef4a643e8715e138ca467e8e9d92c99
ARG SOURCE_DATE_EPOCH
ARG DEBIAN_SNAPSHOT
WORKDIR /opt/dsh
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm,sharing=locked --mount=type=tmpfs,target=/tmp \
    npm ci --ignore-scripts --no-audit --no-fund --no-update-notifier
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt/lists,sharing=locked \
    rm -f /etc/apt/sources.list.d/debian.sources /etc/apt/apt.conf.d/docker-clean \
 && printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/%s bookworm main\ndeb [check-valid-until=no] http://snapshot.debian.org/archive/debian/%s bookworm-updates main\ndeb [check-valid-until=no] http://snapshot.debian.org/archive/debian-security/%s bookworm-security main\n' \
      "$DEBIAN_SNAPSHOT" "$DEBIAN_SNAPSHOT" "$DEBIAN_SNAPSHOT" > /etc/apt/sources.list \
 && apt-get -o Acquire::Retries=5 update \
 && apt-get install -y --no-install-recommends ca-certificates=20250419~deb12u2 python3=3.11.2-1+b1 \
 && rm -rf /var/log/apt /var/log/dpkg.log /var/log/alternatives.log /var/cache/ldconfig/aux-cache \
      /var/lib/dpkg/*-old /var/cache/debconf/*-old

ENV PATH=/opt/dsh/node_modules/.bin:$PATH DSH_HOME=/work/dsh HOME=/work/home DSH_TELEMETRY_MODE=DISABLED
WORKDIR /work
USER 1000:1000
ENTRYPOINT ["dsh"]
