# The Harness image

The recipe of the container image in which DeepSeek Harness writes a note's description: Node 24.12.0 on Debian bookworm (the base pinned by digest), the npm package `@deepseek-ai/dsh` `0.2.2-rc.5` with its locked dependencies, `ca-certificates` and Python 3 for the broker, which the pipeline mounts at `/carrier.py`. The pipeline starts every container itself (`src/memory_os/harness_worker.py`; the graph's Harness route uses the same image, pinned again in `apps/graph/src/kos_graph/harness/pins.py`): the agent's container runs as user `1000:1000` with no network and never sees the key; the broker's container holds the key, reaches the provider, and is the agent's only way out.

The pipeline runs only the image whose ID `IMAGE` in `harness_worker.py` names, and checks that it is `linux/arm64` on a local Docker. Build it with the script, from anywhere:

```sh
apps/mdfy-pipeline/harness-image/build.sh
```

The build is reproducible, so every build gives the pinned ID: the base is pinned by digest; npm installs from the lockfile, with its cache and Node's compile cache kept out of the layer; Debian packages come from `snapshot.debian.org` as it was at 2026-12-06 11:00 UTC, and the image's apt source list points there; apt's lists, caches and logs stay out of the layer; BuildKit sets every timestamp to `SOURCE_DATE_EPOCH` (2025-12-06 11:00 UTC, a value that is part of the ID and is never changed alone) and writes no attestations. With `SOURCE_DATE_EPOCH` set, Python compiles its bytecode with a hash of each source instead of its time. The script checks the Debian packages against `debian-packages.txt` and the ID against the pin. The ID means the image's manifest digest, which is what Docker's containerd image store reports (the default of a new Docker Desktop install; an upgraded one may still use the classic store); the script refuses another store, and needs the `docker` build driver so that the image lands in Docker. It was shown with Docker 29.9.2 and BuildKit 0.34.0 on Apple Silicon: every build runs without cache, and three gave one ID. Another BuildKit version may compress or describe the layers differently and give another ID; the script then ends with `differs from the pin`. A build moves the tag `knowledge-os-harness:dsh-0.2.2-rc.5` to its image; an untagged older image can be removed by `docker image prune`, so keep a tag on any image another checkout still pins.

**Changing the pin.** A real change of the image, such as a new version of the package, is an update of the Harness: set the new ID in all three constants (`IMAGE` in `harness_worker.py`, `IMAGE` and `ACCEPTED_RUNTIME_IMAGE` in `apps/graph/src/kos_graph/harness/pins.py`) and compare the descriptions of a set of known files before and after. Changing `ACCEPTED_RUNTIME_IMAGE` makes the next "Update graph" press read every note again, at a price. A rebuild that only makes the same content reproducible keeps `ACCEPTED_RUNTIME_IMAGE` in `pins.py`, the image named in the graph's run fingerprint, so that no note is read again (spec 96, amendment (i)). The image pinned before this recipe was reproducible, `sha256:34e5d137…`, has the same `node_modules` file for file and the same Debian packages; it differs only in Python's compiled bytecode (the same files, checked by source hash instead of time), in `/etc/apt` (the snapshot source list instead of `debian.sources`, and no `docker-clean`; apt is not run in a container), and in the caches and logs the recipe now leaves out. `package.json` keeps its first name, `dsh-enrich-probe`: renaming it would change the image.

To compare a build with another image, list every file with its SHA-256 in both and diff the lists:

```sh
docker run --rm --network none --user 0:0 --entrypoint sh <IMAGE> -c \
  'find / -xdev -path /proc -prune -o -path /sys -prune -o -type f -print0 | sort -z | xargs -0 sha256sum'
```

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
