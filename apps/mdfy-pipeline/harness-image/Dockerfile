FROM node:24.12.0-bookworm-slim@sha256:7326fb2dbdce998edd72140946851be64ef4a643e8715e138ca467e8e9d92c99
WORKDIR /opt/dsh
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates python3 && rm -rf /var/lib/apt/lists/*
ENV PATH=/opt/dsh/node_modules/.bin:$PATH DSH_HOME=/work/dsh HOME=/work/home DSH_TELEMETRY_MODE=DISABLED
WORKDIR /work
USER 1000:1000
ENTRYPOINT ["dsh"]
