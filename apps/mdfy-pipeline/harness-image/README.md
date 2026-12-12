# The Harness image

The recipe of the container image in which DeepSeek Harness writes a note's description: Node 24.12.0 on Debian bookworm (the base pinned by digest), the npm package `@deepseek-ai/dsh` `0.2.2-rc.5` with its locked dependencies, `ca-certificates` and Python 3 for the broker, which the pipeline mounts at `/carrier.py`. The pipeline starts every container itself (`src/memory_os/harness_worker.py`; the graph's Harness route uses the same image, pinned again in `apps/graph/src/kos_graph/harness/pins.py`): the agent's container runs as user `1000:1000` with no network and never sees the key; the broker's container holds the key, reaches the provider, and is the agent's only way out.

The pipeline runs only the image whose ID `IMAGE` in `harness_worker.py` names, and checks that it is `linux/arm64` on a local Docker. This recipe built that image (under the package name `dsh-enrich-probe`, which is kept so that the recipe stays the one that built it). A build is not reproducible to the byte (`apt-get` takes the packages of the day), so a new build has another ID:

```sh
docker build --platform linux/arm64 -t knowledge-os-harness:dsh-0.2.2-rc.5 apps/mdfy-pipeline/harness-image
```

To install the pinned image on another Mac, save it where it is (`docker save <IMAGE> | gzip > harness-image.tar.gz`) and load it there (`docker load -i harness-image.tar.gz`); loading keeps the ID. A new build, or a new version of the package, is an update of the Harness: pin the new ID and compare the descriptions of a set of known files before and after ([docs/install.md](../../../docs/install.md), "The Harness image").

**Licences.** `@deepseek-ai/dsh` is MIT; its 674 installed npm packages also come under Apache-2.0, BSD, ISC, MPL-2.0, LGPL-3.0 and other licences. An install ships their notices. To list every package of the image with its declared licence and notice files:

```sh
docker run --rm --entrypoint node <IMAGE> -e '
const fs = require("node:fs"), root = "/opt/dsh/", lock = require(root + "package-lock.json")
for (const path of Object.keys(lock.packages)) {
  if (!path || !fs.existsSync(root + path + "/package.json")) continue
  const spec = JSON.parse(fs.readFileSync(root + path + "/package.json", "utf8"))
  const notices = fs.readdirSync(root + path).filter(n => /^(license|licence|copying|notice|copyright|third.party)/i.test(n))
  console.log([spec.name, spec.version, spec.license, notices.join(" ")].join("\t"))
}'
```

The Debian packages' notices are in `/usr/share/doc/*/copyright` inside the image.
