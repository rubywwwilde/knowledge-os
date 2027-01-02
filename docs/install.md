# Install from scratch

Already running the November build or the corrected pilot? See [First upgrade from November or the pilot](#first-upgrade-from-november-or-the-pilot). **KWIZ.command** can download and build a release for you.

This is the order in which a person, or an agent working for one, installs Knowledge OS on a clean Mac and brings every stage to work: a file in a watched folder becomes a Markdown note, the note gets a description, search finds it by words and by meaning, and "Update graph" turns people, organisations and tasks in it into objects with links.

[deployment.md](deployment.md) is the reference for running an installed copy: the LaunchAgent, HTTPS, the watched folders, updates and going back. This guide follows it where it already says enough, and adds what it doesn't: the large files, the Harness, Docling, the graph and the order of the first start. Paths below are examples: replace `/Users/USER`, `<DATA_DIR>` and the other placeholders with the machine's own, and keep those values on the machine, never in this repository.

## What you need

- **A Mac with Apple Silicon.** Node is installed as its `darwin-arm64` build, the Harness container image is `linux/arm64`, and Docling runs under macOS's `/usr/bin/sandbox-exec`.
- **A Mac that only you use.** Until you turn on access keys ([operations.md](operations.md#access-keys)), Knowledge OS has no sign-in: every program, under every account of this Mac, can open the page and MCP and read and change the whole library. Keys close the address to programs that have no key; they do not stop a program that runs under your own account and reads the files on the disk. Don't install it on a Mac that others use, don't add an account for someone else later, and let only your own devices reach it.
- **About 20 GB free disk** for the tools and models below: the search module's environment with torch (about 1 GB), the BGE-M3 model (about 2.3 GB), the Docling runtime and its weights (about 2 GB), the Whisper file (1.6 GB), the Harness image (about 2.3 GB), plus the Lake, the blobs and the notes, which grow with the watched folders.
- **The network during the install.** After it, conversion, search by words and Whisper run on the Mac; the models declared `cloud` in the models file need the network.
- **An administrator** for Homebrew, Docker and Full Disk Access.
- **Hosts the install downloads from**, besides the three named in "Ask the human first": the repository's own host (`git clone`); `github.com`, `ghcr.io` and `formulae.brew.sh` (Homebrew); `nodejs.org`; `huggingface.co` (the Whisper, Docling, Granite and BGE-M3 weights); `modelscope.cn` (the OCR recognizer of the Docling runtime); `pypi.org` with `files.pythonhosted.org` (the two `uv sync` runs and the two `pip install` runs); and `releases.astral.sh` (the Python 3.14 that `uv` fetches when the Mac has none). The npm registry is also needed for Corepack and `pnpm install`, even when the Harness image comes as a file. Providers redirect to their own delivery hosts (`huggingface.co` to hosts under `hf.co`), so this list may not be complete: on a filtered network, open the host that a refused download names.
- **Docker with `docker buildx`.** The image script calls `docker buildx build`, and without the plugin it stops with "unknown flag: --platform". Docker Desktop has the plugin; another Docker may not.
- **For an install on local models only, a language-model server that you start yourself**, since this guide installs none: a single server for all the language-model jobs, as the file in "A complete file for local models only" names it. A second server, for the reranker, is optional: search works without it, and it gets `POST <base_url>/rerank` with `model`, `query`, `documents`, `top_n` and `return_documents`.
- **The `python3` that runs `setup`** ("First start", step 3). Its path is written into the plist and into `update.conf` and used at every later start, so it must be an interpreter that stays. Run `setup` with macOS's own `/usr/bin/python3`: a Homebrew `python3` is tied to a minor version, and its path goes when a later upgrade removes that version. macOS's own comes with Apple's Command Line Tools, which Homebrew installs, so the plist and `update.conf` show a path such as `/Library/Developer/CommandLineTools/usr/bin/python3`; keep those tools installed.

## Ask the human first

Each item is the human's to decide or to give. Ask before you start, and write their answers only on the machine.

| What | Why | Where it goes |
|---|---|---|
| **Whose material the instance holds**: `synthetic` (invented), `owner` (the person's own files) or `customer` (someone else's) | It decides what may leave the Mac. With `customer`, every provider declared `cloud` refuses the start: pictures are not read in the cloud, there is no description (the Harness runs only on `synthetic` and `owner`), search works by words and with a local BGE-M3, and the graph has no model. | `[instance] layer` in the models file |
| **Consent to send material to each model**, for `owner`: which material (`text`, `pages`, `transcripts`, `queries`) may go to which model | Every rule that lets material leave names where the person's consent is written | `[[egress]]` rules, `recorded = "..."` |
| **An OpenRouter key** | One key serves every cloud job: reading pictures, both Harness passes of a description, search's vectors, reranking and short answers, and the graph's extraction | A key file of mode 600 or a Keychain item (see "Keys") |
| **A ceiling for descriptions and for reading pictures, in USD** | The Harness refuses to describe without it: a day's ceiling under `owner`, the total of one start of the pipeline under `synthetic`. Pictures read by a cloud model count toward it too. Under `owner`, a restart on the same UTC day does not give the day's ceiling back | `MEMORY_OS_DSH_PILOT_CAP_USD` |
| **The owner's full name and every other form of it**, the short name as it stands in the notes included | The graph records the owner as the first person; mentions of these names become that person. Give each form its own `--alias` before the first "Update graph": a form given later does not join the persons already made | `kos_graph owner --name "Alex Q. Example" --alias "Alex Example" --alias "Alex"` (invented names) |
| **The name the other devices will use**, and the private network that reaches it | Unless access keys are on, there is no sign-in: whoever reaches the address reads and changes everything ([deployment.md](deployment.md), "Before you start") | `ALLOWED_HOST`, the reverse proxy |
| **Where the data and the file copies live** | They can't move easily once folders are watched | `DATA_DIR`, `BLOB_DIR` |
| **Network access to Docker Hub, the npm registry and `snapshot.debian.org`** while the Harness image is built | The image is built from its recipe (see "The Harness image") | `harness-image/build.sh` |

## Tools

1. **Node and pnpm**: [deployment.md](deployment.md), "Node and pnpm".
2. **Homebrew** ([brew.sh](https://brew.sh)), then the command-line tools the stages call:

   ```sh
   HOMEBREW_NO_ASK=1 brew install uv ffmpeg pandoc python@3.12 </dev/null
   ```

   `HOMEBREW_NO_ASK=1` and `</dev/null` matter: Homebrew 7 asks for a confirmation, and in a terminal where several lines were pasted at once it takes the next pasted line for its answer.

   `uv` runs the pipeline and the search module, `ffmpeg` (with `ffprobe`) reads audio and video, Pandoc reads HTML and EPUB, and Python 3.12 is the base of the Docling runtime below.
3. **Docker** for the Harness: Docker Desktop for Mac, or another Docker for Apple Silicon. Its current context must be a local socket: `docker context inspect --format '{{.Endpoints.docker.Host}}'` prints an address that starts with `unix://`. Turn on "Start Docker Desktop when you sign in", so that it is there when the server starts.
4. Print the folder of each program, for the LaunchAgent's `PATH`. A `.` means the program isn't installed. The last line prints the absolute path of `pandoc`, for `MEMORY_OS_LOCAL_DOCUMENT_PANDOC`:

   ```sh
   for p in uv ffmpeg docker; do dirname "$(command -v $p)"; done
   command -v pandoc
   ```

## Clone and build

Follow [deployment.md](deployment.md): "The app" (clone, `pnpm install --frozen-lockfile`, `pnpm build`), then `uv sync --locked` in `apps/mdfy-pipeline` ("The pipeline's tools") and in `apps/search` ("The search module"). Each sync downloads its packages once and takes minutes.

### Without access to the repository

When the Mac can't clone the repository, the code comes as a git bundle: one file that holds the history of `main`. Whoever gives it works on a machine with the repository, with `main` at the commit to install (a bundle holds `main` as it is when made). They name `main` so that the clone has a branch, and tag what they gave, so that the next update knows where that Mac stands. `<install>` names the receiving Mac in a word of their own, and `<n>` counts the bundles it got, from 1:

```sh
git bundle create knowledge-os-1.bundle main
shasum -a 256 knowledge-os-1.bundle > knowledge-os-1.bundle.sha256
git tag delivered/<install>/1 main
```

The tags stay on the giver's machine; push them if more than one person gives bundles. On the Mac, with both files in the current folder:

1. `shasum -a 256 -c knowledge-os-1.bundle.sha256` prints `OK` when the file arrived whole.
2. `git bundle list-heads knowledge-os-1.bundle` prints `refs/heads/main` and its commit. (`git bundle verify` needs a repository, so it serves updates, not this first install.)
3. `git clone -b main knowledge-os-1.bundle ~/Applications/knowledge-os` takes the place of `git clone` in [deployment.md](deployment.md), "The app". Skip its `git checkout <commit>`: the clone is at the bundle's commit. Go on from `cd ~/Applications/knowledge-os`.

The bundle carries the code only: the packages, the Docling runtime and the models below still come from the network. The Harness image can come as a file too ("The Harness image"). An update comes as a smaller bundle ("Update").

## Large files

The commands use one folder for the install's own files, as deployment.md does:

```sh
D=~/.local/share/knowledge-os
mkdir -p "$D/models"
```

### Whisper

Speech recognition for audio and video: [deployment.md](deployment.md), "Conversion settings", the Whisper download with its digest.

### The Docling runtime

Docling converts PDF, DOCX, PPTX, XLSX, CSV and TSV, HTML, EPUB and pictures by default: headings, columns, tables and scanned pages are read by one tool, and each note is cut into sections. It runs in a Python environment of its own, outside the pipeline's lock, which the pipeline starts as a worker with the network denied. On an instance that describes notes (the Harness profile is set) there is no other way to convert these kinds: if the runtime is missing or broken, such a file fails (`UNIT_FAILED reason=docling_...`). Only without the profile do the earlier readers take over (`DOCLING_FALLBACK`).

**Limits of a PDF.** A PDF of up to 600 pages and 50 MiB (the size the app takes in) becomes a note; Office files and the other kinds keep 128 pages and 16 MiB. A picture that would take the pictures of one PDF over 24 MiB together is left out of the note as an image: its place, page and caption stay, and the place says "image not kept in this note; see page N of the original". The file reads "Partly read" (`image_not_kept`) only when no model or OCR text stands for the picture. The worker may take the larger of `MEMORY_OS_DOCLING_TIMEOUT_SECONDS` and 10 s a page, at most 900 s. A PDF over 600 pages, or with over 2,000,000 characters or 16,384 items, ends "Not read" with `page_limit` or `character_limit` and the way out (split it into parts); an Office file over 16 MiB ends `source_limit`. A worker that macOS killed (signal 9) is tried again, three times at most.

1. The environment, with the exact versions the route was accepted with ([`apps/mdfy-pipeline/docling-runtime/requirements.txt`](../apps/mdfy-pipeline/docling-runtime/requirements.txt)). The route compares `docling` and `docling-core` (and `docling-parse` for HTML and EPUB) with the versions it expects, and the tokenizer by its digest; the rest are the versions it was accepted with:

   ```sh
   cd ~/Applications/knowledge-os
   "$(brew --prefix python@3.12)/bin/python3.12" -m venv "$D/docling/venv"
   "$D/docling/venv/bin/pip" install -r apps/mdfy-pipeline/docling-runtime/requirements.txt
   ```

2. The layout and table weights, into the Hugging Face cache of the user who runs the server (`~/.cache/huggingface/hub`, the only place the worker reads them from). The layout model is read under the name `main`, so after a download by revision that name is written by hand:

   ```sh
   export HF_HUB_CACHE=~/.cache/huggingface/hub
   H="$HF_HUB_CACHE"
   "$D/docling/venv/bin/hf" download docling-project/docling-layout-heron --revision 8f39ad3c0b4c58e9c2d2c84a38465abf757272d8
   mkdir -p "$H/models--docling-project--docling-layout-heron/refs"
   printf 8f39ad3c0b4c58e9c2d2c84a38465abf757272d8 > "$H/models--docling-project--docling-layout-heron/refs/main"
   "$D/docling/venv/bin/hf" download docling-project/docling-models --revision v2.3.0
   cat "$H/models--docling-project--docling-models/refs/v2.3.0"
   ```

   The last line prints `fc0f2d45e2218ea24bce5045f58a389aed16dc23`.

3. The OCR models of RapidOCR. They live in the package's own folder: the detector and the classifier come with the
   package, and the recognizer that reads Cyrillic, Kazakh and Latin text is fetched once, while the Mac is online, by
   the package's own downloader, which checks its digest:

   ```sh
   "$D/docling/venv/bin/python" -I -c "
   from rapidocr.inference_engine.base import FileInfo
   from rapidocr.utils.download_models import download_task, root_dir
   from rapidocr.utils.typings import EngineType, LangRec, ModelType, OCRVersion, TaskType
   download_task(root_dir / 'models', FileInfo(EngineType.ONNXRUNTIME, OCRVersion.PPOCRV5, TaskType.REC, LangRec.CYRILLIC, ModelType.MOBILE))"
   shasum -a 256 "$D"/docling/venv/lib/python3.12/site-packages/rapidocr/models/*.onnx
   ```

   The package also holds `PP-OCRv6_rec_small.onnx`, which the route does not read; its digest is not in the table.

4. Check every weight against the digests the route was accepted with:

   ```sh
   shasum -a 256 "$H"/models--docling-project--docling-layout-heron/snapshots/8f39ad3c0b4c58e9c2d2c84a38465abf757272d8/model.safetensors \
     "$H"/models--docling-project--docling-models/snapshots/fc0f2d45e2218ea24bce5045f58a389aed16dc23/model_artifacts/tableformer/accurate/tableformer_accurate.safetensors
   ```


   | File | SHA-256 |
   |---|---|
   | `models--docling-project--docling-layout-heron/snapshots/8f39…/model.safetensors` | `00333a43451945aaf89db8ca9c0a17e75d1537c17db60fdb91aa95f4c7929e0c` |
   | `models--docling-project--docling-models/snapshots/fc0f…/model_artifacts/tableformer/accurate/tableformer_accurate.safetensors` | `2a7d6c924b3cd12fb99a09280ca9c33a89c5d60b93253617d2e088c1a40374d9` |
   | `rapidocr/models/PP-OCRv6_det_small.onnx` | `090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f` |
   | `rapidocr/models/cyrillic_PP-OCRv5_rec_mobile.onnx` | `90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711` |
   | `rapidocr/models/ch_ppocr_mobile_v2.0_cls_mobile.onnx` | `e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c` |

Then `MEMORY_OS_DOCLING_PYTHON` is `/Users/USER/.local/share/knowledge-os/docling/venv/bin/python`, and its tokenizer comes with BGE-M3, next.

### The Granite runtime

Optional. Granite Docling V2 (a 500M vision model that runs on the Mac's GPU through MLX) reads a scanned PDF page, or a photographed page given as a picture, in place of the OCR text, with the table cells and the position of each item; the note says which text a local model read and lists the words it is unsure of, with the OCR's word beside it. A page the page model read, a page in Kazakh (also a page that mixes Kazakh and Russian) and every other kind of page keep the OCR text. Without this runtime nothing changes: every page keeps the OCR text. A Granite failure never fails a conversion. Nothing leaves the Mac: the model is local and the worker runs with the network denied.

It needs Apple Silicon and macOS 14 or later, and the Docling runtime above (Granite replaces text that Docling's OCR read). It takes about 1.1 GB for the weights and about 1.0 GB for the installed environment (`du -sh` of the environment on the machine it was accepted on). It runs in a second Python environment of its own, apart from the pipeline's lock and from the Docling runtime, which stays as it is.

1. The environment, from the hashed lock ([`apps/mdfy-pipeline/granite-runtime/requirements.txt`](../apps/mdfy-pipeline/granite-runtime/requirements.txt)): `mlx`, `mlx-vlm`, `transformers`, `docling-core` and `pillow` at the versions it was accepted with, and no `docling` and no `torch`. Every package is checked against its hash:

   ```sh
   cd ~/Applications/knowledge-os
   "$(brew --prefix python@3.12)/bin/python3.12" -m venv "$D/granite/venv"
   "$D/granite/venv/bin/pip" install --require-hashes --no-deps -r apps/mdfy-pipeline/granite-runtime/requirements.txt
   "$D/granite/venv/bin/pip" check
   ```

2. The weights, downloaded once while the Mac is online, by the Docling runtime's `hf` command at the pinned revision, into a folder of the install's own files (not the Hugging Face cache):

   ```sh
   "$D/docling/venv/bin/hf" download ibm-granite/granite-docling-v2-500m-mlx --revision b0962ae8a2958cd3a77047935711409c9c8ebddd --local-dir "$D/granite/weights"
   ```

3. Check the eight files the model is loaded from against the digests it was accepted with. The worker hashes them again at every run and reads nothing when one is missing or differs; the other files of the download (the card, `mtp/`, the download's cache) are never loaded:

   ```sh
   (cd "$D/granite/weights" && shasum -a 256 chat_template.jinja config.json generation_config.json model.safetensors \
     model.safetensors.index.json processor_config.json tokenizer.json tokenizer_config.json)
   ```

   | File | SHA-256 |
   |---|---|
   | `chat_template.jinja` | `a4b0bf4348b014acca131da664d05b61e39d5dc8af980f1913846a57ccc6d289` |
   | `config.json` | `7d28f137c5bdff9d2677b9f42115d2bd666afed9b8a33f934ba682722acadc59` |
   | `generation_config.json` | `a9841f04a9bdc454da2b014adabe9af0e2a8fa7b6a2672db28b61748628badc0` |
   | `model.safetensors` | `26ec996ed1a8790482751d935280d6c5e9cb19644032558a9abd213059d2e62f` |
   | `model.safetensors.index.json` | `1550d337a24e8ccad019227d2dfd3d7ca44a340ffe9805d7f4232e0798389638` |
   | `processor_config.json` | `cf36736a8c0cdc9cb2e357f293747d8d777e7b96b01c952e5eb569834ef259cd` |
   | `tokenizer.json` | `15021f1dcf6a15acdd41da0894165be39af26e75ca96b0bcd9db9a444fa62461` |
   | `tokenizer_config.json` | `a8a0bf02f3fdfde227f0365b65c9a6cd32f69fb69eec0903504267e1d943cca5` |

4. Check that Metal is available in the sandbox the worker runs in; the line must print `True`:

   ```sh
   /usr/bin/sandbox-exec -p '(version 1) (allow default) (deny network*)' "$D/granite/venv/bin/python" -I -c "import mlx.core as mx; print(mx.metal.is_available())"
   ```

Then `MEMORY_OS_GRANITE_PYTHON` is `/Users/USER/.local/share/knowledge-os/granite/venv/bin/python` and `MEMORY_OS_GRANITE_WEIGHTS` is `/Users/USER/.local/share/knowledge-os/granite/weights`. At every start the log has `GRANITE_RUNTIME_CHECKED outcome=available reason=-`, or the reason Granite is off: `not_configured` (a variable unset), `docling_unavailable`, `interpreter_missing`, `weights_missing`, `sandbox_missing`, `interpreter_broken` or `metal_unavailable`. Unsetting both variables is the switch back.

### BGE-M3

The multilingual model BAAI/bge-m3 serves two stages: its `tokenizer.json` is the tokenizer that Docling cuts notes into fragments with (every install), and its whole folder is search's local embedder (only an install without a cloud `embed` job, such as a `customer` one). With a cloud `embed` job, download `tokenizer.json` alone: give `hf` that one file name instead of the list. The Docling route checks the tokenizer's digest, so the revision is fixed. The `hf` command comes with the Docling runtime above.

```sh
HF="$D/docling/venv/bin/hf"
"$HF" download BAAI/bge-m3 --revision 5617a9f61b028005a4858fdac845db406aefb181 \
  --local-dir "$D/models/bge-m3" \
  config.json config_sentence_transformers.json modules.json sentence_bert_config.json \
  1_Pooling/config.json pytorch_model.bin sentencepiece.bpe.model special_tokens_map.json \
  tokenizer.json tokenizer_config.json
echo "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08  $D/models/bge-m3/tokenizer.json" | shasum -a 256 -c -
echo "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38  $D/models/bge-m3/pytorch_model.bin" | shasum -a 256 -c -
```

The last two lines print `OK`; the second one reads the 2.3 GB weights and takes a minute. Then, only without a cloud `embed` job, `SEARCH_EMBEDDING_MODEL` is `/Users/USER/.local/share/knowledge-os/models/bge-m3`; and `MEMORY_OS_DOCLING_TOKENIZER` is that folder's `tokenizer.json`.

### The Harness image

A description of each note is written by DeepSeek Harness, an agent that runs in a Docker container with no network; its only way out is a broker that forwards its model requests to OpenRouter with the key, which the container never sees. The code runs exactly one image, pinned by its ID in `apps/mdfy-pipeline/src/memory_os/harness_worker.py` (`IMAGE`), and checks before the first description that the image with that ID is on a local Docker and is `linux/arm64`. Without it every description ends "Not enriched" with the reason `sandbox_unverified`.

Build it from its recipe, [`apps/mdfy-pipeline/harness-image/`](../apps/mdfy-pipeline/harness-image/README.md). The build is reproducible: the base is pinned by digest, npm installs from the lockfile, Debian packages come from `snapshot.debian.org` at a fixed moment, and every timestamp is fixed, so with the containerd image store (the default of a new Docker Desktop install) and the `docker` build driver the script gives the pinned ID. It takes a few minutes and about 450 MB:

```sh
apps/mdfy-pipeline/harness-image/build.sh
```

The script prints the image's ID, checks that its Debian packages are the accepted ones, and ends with `matches the pin` when the ID is the one in `harness_worker.py`. If it ends with `differs from the pin` instead (another BuildKit version can do that), do not change the pin to make it pass: compare the image with the pinned one as [`harness-image/README.md`](../apps/mdfy-pipeline/harness-image/README.md) describes, or load an archive of the pinned image (`docker save` on a machine that has it, `docker load -i <archive>` here; loading keeps the ID). The archive is also the way for a Mac that can't reach the build's sources: `docker save <IMAGE> -o harness-image.tar` (about 330 MB), with `<IMAGE>` the ID in `harness_worker.py`.

The image carries third-party components under several licences, LGPL and MPL among them; ship their notices with the install ([`harness-image/README.md`](../apps/mdfy-pipeline/harness-image/README.md)).

## Keys

Keys are never written in the models file, the plist or a command line. Put the OpenRouter key in a file of mode 600 outside the clone, asking for it without showing it, as [deployment.md](deployment.md) ("Conversion settings", the keys) does for its example:

```sh
mkdir -p ~/.config/knowledge-os
printf 'Key: '; read -rs KEY; echo
(umask 077; printf 'OPENROUTER_API_KEY="%s"\n' "$KEY" > ~/.config/knowledge-os/models.env)
chmod 600 ~/.config/knowledge-os/models.env
unset KEY
```

Or keep it in the Keychain ([deployment.md](deployment.md), the same section). Search, the graph and the Update graph button take a key only from a file or the Keychain, never from a variable.

A key that is missing, unsafe or refused stops only the jobs that need it. What to do then is in [operations.md](operations.md#a-key-that-is-missing-or-refused).

## The models file

`<DATA_DIR>/models.toml` says which model does each job, with which key, and what may leave the Mac. [models.example.toml](models.example.toml) explains every section; the file below is a complete working one for an `owner` instance with every stage on, with the provider orders every stage was checked with. The search index keeps the size of the vectors it was built with: change the `embed` model, or set its `dimensions`, only on an empty index ([deployment.md](deployment.md), "The search module", how to delete it). Create `DATA_DIR` first (`mkdir -p "<DATA_DIR>"`), write the file there and `chmod 600` it. For an install with local models only, use [the complete file for local models only](#a-complete-file-for-local-models-only) instead of this one.

```toml
version = 1

[instance]
layer = "owner"

[providers.openrouter]
protocol = ["chat-completions", "embeddings", "rerank"]
locality = "cloud"
base_url = "https://openrouter.ai/api/v1"
key = { file = "/Users/USER/.config/knowledge-os/models.env", var = "OPENROUTER_API_KEY" }

[providers.whisper_local]
protocol = "whisper-cpp"
locality = "local"
weights = "/Users/USER/.local/share/knowledge-os/models/ggml-large-v3-turbo.bin"
gpu = true

# Pictures: scans, photos and drawings in documents.
# Set this up before you add folders. Files that came in before it keep their text; their pictures are read after one press of Retry now
# on 'pages unread' in the Operations view.
# Every picture a cloud model reads counts toward MEMORY_OS_DSH_PILOT_CAP_USD, together with descriptions; `spend_cap_per_day` is for
# answers only. The cost is what the provider says, or else the tokens times `[jobs.read_pages.listed_prices]` (optional: one row for each
# provider, as in `docs/models.example.toml`). When neither is known, a picture counts as an estimate, USD 0.02 without listed prices, so the
# limit is then approximate. When the limit is reached, the file still becomes a note and its other pictures wait under 'pages unread'.
# A model declared `local` on this computer costs nothing and is never held up. A page model given only by variables is not declared
# local: with a limit set, declare it local in this file or its pictures count. Under `owner` the count of the day survives a restart on
# the same UTC day. At most 16 pictures of a file are read. In a Word, PowerPoint or Excel file each further picture has a line in the note that says it was not read.
[jobs.read_pages]
use = ["openrouter:deepseek/deepseek-v4.1-flash"]

[jobs.read_pages.request]
provider = { order = ["wafer", "deepinfra"], allow_fallbacks = false, require_parameters = true }

[jobs.recognize_speech]
use = ["whisper_local"]

# The description: both passes of the Harness. The code accepts exactly this model, address and provider order.
[jobs.harness_generate]
use = ["openrouter:deepseek/deepseek-v4.1-flash"]

[jobs.harness_generate.request]
provider = { order = ["Wafer", "DeepInfra"], allow_fallbacks = true }

[jobs.harness_review]
use = ["openrouter:deepseek/deepseek-v4.1-flash"]

[jobs.harness_review.request]
provider = { order = ["Wafer", "DeepInfra"], allow_fallbacks = true }

# Search: vectors, reranking and the short answer.
[jobs.embed]
use = ["openrouter:qwen/qwen3-embedding-8b"]

[jobs.embed.request]
provider = { order = ["DeepInfra"], allow_fallbacks = false }

[jobs.rerank]
use = ["openrouter:qwen/qwen3-reranker-8b"]

[jobs.rerank.request]
provider = { order = ["PrimeIntellect", "Fireworks"], allow_fallbacks = false }

[jobs.answer]
use = ["openrouter:deepseek/deepseek-v4.1-flash"]
spend_cap_per_answer = 0.02
spend_cap_per_day = 1.00

[jobs.answer.request]
provider = { order = ["wafer", "deepinfra"], allow_fallbacks = false, require_parameters = true }
reasoning = { enabled = false }
temperature = 0

# The graph: objects and links from each described note. With `app_spend_cap` the Update graph button runs
# the Harness route, at most that many USD a run.
[jobs.extract_graph]
use = ["openrouter:deepseek/deepseek-v4.1-flash"]

[jobs.extract_graph.request]
provider = { order = ["wafer", "deepinfra"], allow_fallbacks = false, require_parameters = true }
reasoning = { enabled = false }
temperature = 0

[jobs.extract_graph_harness]
use = ["openrouter:deepseek/deepseek-v4.1-flash"]
app_spend_cap = 1.00

[jobs.extract_graph_harness.request]
provider = { order = ["wafer", "deepinfra"], allow_fallbacks = false }

# What may leave the Mac. Each rule says where the owner's consent is written.
[[egress]]
to = "openrouter"
layers = ["owner"]
material = ["pages"]
models = ["deepseek/deepseek-v4.1-flash"]
sources = "all"
recorded = "<where the owner's consent for pictures is written>"

[[egress]]
to = "openrouter"
layers = ["owner"]
material = ["text", "transcripts"]
models = ["deepseek/deepseek-v4.1-flash"]
sources = "all"
recorded = "<where the owner's consent for descriptions and the graph is written>"

[[egress]]
to = "openrouter"
layers = ["owner"]
material = ["text", "transcripts", "queries"]
models = ["qwen/qwen3-embedding-8b", "qwen/qwen3-reranker-8b"]
sources = "all"
recorded = "<where the owner's consent for search is written>"

[[egress]]
to = "openrouter"
layers = ["owner"]
material = ["text", "transcripts", "queries"]
models = ["deepseek/deepseek-v4.1-flash"]
sources = "all"
recorded = "<where the owner's consent for answers is written>"
```

The `embed` job is pinned to one upstream (`order` of one name, `allow_fallbacks = false`), so every query vector and every vector of the index come from the same upstream. An index built before the pin holds vectors of mixed upstreams and the search module says so in its log; to rebuild it under the pinned upstream follow [deployment.md](deployment.md), "The search module", "Reindexing under one upstream".

- **A stage the human didn't consent to**: delete its job, or write `use = []`, and its rule. The log names each job that is off (`MODEL_JOB_NOT_CONFIGURED`).
- **On invented material**: `layer = "synthetic"`, `layers = ["synthetic"]` in each rule, and no `recorded`.
- **For a customer's material**: `layer = "customer"`, no cloud provider and no `[[egress]]`; search with the local BGE-M3 (`SEARCH_EMBEDDING_MODEL`), and no description or graph. If every model runs on this Mac and the layer may be `owner`, [a complete file for local models only](#a-complete-file-for-local-models-only) has all stages.

Check it before the first start; it sends nothing and prints what leaves the Mac:

```sh
cd ~/Applications/knowledge-os/apps/mdfy-pipeline
uv run --locked memory-os config check --config "<DATA_DIR>/models.toml"
```

A `WAITING` line names a key that is not there or not safe, the place where it is expected and the jobs that wait for it. After a restore put each named key back. Notes, intake and word search work meanwhile.

## Nothing leaves this Mac

For an install whose every model runs on the Mac itself, the models file's layer is `owner`, every provider is `local` and on loopback, and the
LaunchAgent sets one variable beside the others:

```
KOS_LOCAL_MODELS_ONLY=1
```

With it the models file is refused (`cloud_forbidden`, naming the provider) if any provider is a cloud one, also behind a loopback proxy, or if the page model
is given only by variables. Any value but `1` refuses the start. The pipeline, the search and the graph read it and never send anything to a cloud
recipient. With `KWIZ_PROFILE` (a protected profile, which this guide's install does not use) the server sets it for all its children itself, so such a profile needs no edit. A workspace's own settings cannot name it.
The page and `memory-os config check` then say "Cloud models: forbidden on this instance". The setting does not cover a loopback server that itself forwards to a
cloud, a module's command started by hand in a Terminal without it, the daily look for a newer version at GitHub and its download (switched off by
`"look_for_updates": false` in `<state folder>/ops.json`), what **Update** itself fetches when the new version needs other packages, or an agent connected over MCP: a connected agent can read a
recording's text, its file with `read_file` and pieces of its sound with `read_citation`, and a cloud agent receives them even with the setting on.

A slow local model is served, within these limits:

- **A description** waits 285 seconds for the next byte of a local model and ends `model_timeout` when none comes. The whole description of a file has 30
  minutes (1,800 seconds), that of a recording 20 minutes (1,200 seconds). A cloud model keeps its 45 seconds for a byte.
- **The short answer** waits 75 seconds for the model's whole reply, 75 more for its check, and 160 in all. When the reply does not come in time the page says
  "No answer this time" and `answer` over MCP gives the state `timed_out`; when the check does not, nothing unchecked is shown and the state is `rejected`
  with the reason `check_unavailable`. Both still give the passages found. Search, descriptions and the graph are not affected.
- **The graph**, by its direct route (`extract_graph`), waits 585 seconds for the whole reply to one call of a local model: 285 to read the prompt and 300 to
  write. A cloud model keeps its 240 seconds. By the Harness route the limits of a description hold: 285 seconds for the next byte, 30 minutes for a note.

A recording is never sent to a model without a rule. A rule with `sources = "listed"` that names `transcripts` for a local provider and model lets the listed
recordings reach that model, for descriptions, answers, the reranker and the graph, and no other recording. Another provider, another model or a cloud answer job
needs its own rule, and a cloud answer job needs `sources = "all"`. The local meaning index inside the search process needs no rule: nothing leaves that process.

A rule for one recording. `shasum -a 256 <file>` prints the digest of the recording's bytes; `mac_llm` and the model are the names your file already uses:

```toml
[[egress]]
to = "mac_llm"
layers = ["owner"]
material = ["transcripts"]
models = ["<the local model>"]
sources = "listed"
recorded = "<where the consent of the people in the recording is written>"
listed = [ { sha256 = "<64 hex digits>" } ]
```

One rule serves every job that uses this provider and model; a reranker on another provider needs its own. The rule takes effect at the next start of the app:
check the file with `config check`, then restart the service with `launchctl kickstart -k gui/$(id -u)/<label>`. A recording whose description ended
`speech_text_not_authorized` before the rule stays without one until you press **Retry now** on the skipped descriptions in the Operations view. The commented
example in `docs/models.example.toml` holds the same rule.

### A complete file for local models only

The file below is one `models.toml` for an install with `KOS_LOCAL_MODELS_ONLY=1`: description, graph, pictures, embedder, reranker, answers and speech, each on this Mac. Its layer is `owner` (a `customer` layer has no description and no graph). It has no `[[egress]]` rule, because text to a local model needs none; a recording reaches a model only by the rule above. **The reranker in it does not run until you add a rule for it**, given below the file; the other jobs run without one. Replace the model names, the addresses and the ports with your own, and `USER` with the user's name; the weights are those of this guide (Whisper, BGE-M3). The pictures model must read images, and the server of `mac_llm` must speak both chat-completions and Anthropic Messages on loopback, with the model's thinking switched off (below the file). Check it before the first start with the variable set; it sends nothing:

```sh
cd ~/Applications/knowledge-os/apps/mdfy-pipeline
KOS_LOCAL_MODELS_ONLY=1 uv run --locked memory-os config check --config "<DATA_DIR>/models.toml"
```

After two log lines it prints "Models file: ...", then "Cloud models: forbidden on this instance" as its second line, then each of the nine jobs, and it ends with "Nothing leaves this Mac."; with a rule for transcripts, a line "Transcript consent to local provider ..." follows it. The weights the check calls `missing` are the ones not downloaded yet.

```toml
version = 1

[instance]
layer = "owner"

# One model server on this Mac serves the pictures, the descriptions, the graph and the answers. It speaks
# chat-completions and Anthropic Messages (the Harness uses the second) and listens on loopback.
[providers.mac_llm]
protocol = ["chat-completions", "messages"]
locality = "local"
base_url = "http://127.0.0.1:1234/v1"
# key = { file = "/Users/USER/.config/knowledge-os/local-model.env", var = "LOCAL_MODEL_KEY" }   # only when the server asks for one

# The search runtimes on this Mac: the embedder is a folder of weights, the reranker a server on loopback.
[providers.embedder_local]
protocol = "sentence-transformers"
locality = "local"
weights = "/Users/USER/.local/share/knowledge-os/models/bge-m3"

[providers.reranker_local]
protocol = "rerank"
locality = "local"
base_url = "http://127.0.0.1:9012/v1"

[providers.whisper_local]
protocol = "whisper-cpp"
locality = "local"
weights = "/Users/USER/.local/share/knowledge-os/models/ggml-large-v3-turbo.bin"
gpu = true

# Pictures: scans, photos and drawings in documents. The model must read images.
# Set this up before you add folders. Files that came in before it keep their text; their pictures are read after one press of Retry now
# on 'pages unread' in the Operations view.
[jobs.read_pages]
use = ["mac_llm:your-local-model-id"]

# The description: both passes of the Harness.
[jobs.harness_generate]
use = ["mac_llm:your-local-model-id"]

[jobs.harness_review]
use = ["mac_llm:your-local-model-id"]

# The graph: the direct route, and the Harness route that the Update graph button runs (`app_spend_cap` is the only number a run is held to; a local model is settled at 0).
[jobs.extract_graph]
use = ["mac_llm:your-local-model-id"]

[jobs.extract_graph_harness]
use = ["mac_llm:your-local-model-id"]
app_spend_cap = 1.00

# Search: vectors, reranking and the short answer.
[jobs.embed]
use = ["embedder_local"]

[jobs.rerank]
use = ["reranker_local:your-open-weight-reranker"]

[jobs.answer]
use = ["mac_llm:your-local-model-id"]
spend_cap_per_answer = 0.02
spend_cap_per_day = 1.00

[jobs.recognize_speech]
use = ["whisper_local"]
```

**A model that thinks before it answers needs its thinking switched off at the model server.** Some open models, Qwen3.8 among them, think by default. With thinking on:

- **Descriptions, and the graph by its Harness route, fail.** The Harness sends the model's thinking back with its next request, and its broker refuses that request.
- **Answers are lost.** The short answer and the check of its meaning are each limited to 1,200 tokens of output, and thinking counts against that limit. The page then says "No answer this time", or "The answer could not be checked this time, so nothing unchecked is shown."; over MCP `answer` gives `failed` with `answer_cut`, `timed_out` when the thinking takes longer than the 75 seconds above, or `rejected` with `check_unavailable`.

Switch it off at the server, for every job at once: with `llama.cpp`, add `--reasoning off` to the `llama-server` command, or `LLAMA_ARG_REASONING=off` to its environment, and start it again. Other programs that use this server then get answers without thinking too, unless their request sets `enable_thinking` itself. The Harness asks for no thinking in each request, but `llama.cpp` ignores that on its Anthropic Messages address, and no setting of the models file changes that for the Harness jobs. To see that it is off, ask the server something, with your own address and model id:

```sh
curl -s http://127.0.0.1:1234/v1/chat/completions -H 'content-type: application/json' \
  -d '{"model": "your-local-model-id", "max_tokens": 200, "messages": [{"role": "user", "content": "Is 17 a prime number?"}]}'
```

The reply must have its answer in `content`, with no `<think>` in it, and no `reasoning_content`.

Only if you cannot change how the server starts, add these three tables. They switch thinking off for the pictures, the answers and the graph's direct route, with a model whose template reads `enable_thinking`, as Qwen's does. Descriptions and the graph's Harness route still fail; with such a table on one of their jobs the whole file is refused (`field_not_for_protocol`).

```toml
[jobs.read_pages.request]
chat_template_kwargs = { enable_thinking = false }

[jobs.answer.request]
chat_template_kwargs = { enable_thinking = false }

[jobs.extract_graph.request]
chat_template_kwargs = { enable_thinking = false }
```

**The reranker needs a rule of its own.** Passages of recordings can be among those it orders, so search starts a local reranker only when a rule names `transcripts` for its provider and model. Without the rule `config check` still shows the job as configured, search's log says `RERANKER_NOT_CONFIGURED reason=transcripts_not_allowed`, and search works without it: by words and by meaning, with the passages in their own order. To use it, add this to the file:

```toml
[[egress]]
to = "reranker_local"
layers = ["owner"]
material = ["transcripts"]
models = ["your-open-weight-reranker"]
sources = "all"
recorded = "<where the consent of the people in the recordings is written>"
```

What it opens: with `sources = "all"` the passages of **every** recording, also those added later, may go to this one reranker on this Mac, and to no other model. To open only some recordings, write `sources = "listed"` and the `listed` line of the rule above: the reranker then runs too, and gets nothing of the other recordings. The text of notes needs no rule in either case.

## The service's environment

Write the LaunchAgent as in [deployment.md](deployment.md), "The LaunchAgent", with these entries in `EnvironmentVariables`. All paths are absolute: launchd expands neither `~` nor `$HOME`.

| Variable | Value | Stage |
|---|---|---|
| `PORT`, `DATA_DIR`, `WEB_DIR`, `ALLOWED_HOST` | [deployment.md](deployment.md), "What runs" | the server |
| `BLOB_DIR` | the folder of the file copies; set it before the first folder, or leave it out for `<DATA_DIR>/blobs` | the server |
| `PATH` | the folders printed in "Tools", then `/usr/bin:/bin:/usr/sbin:/sbin` | everything the server starts |
| `SEARCH_EMBEDDING_MODEL` | `/Users/USER/.local/share/knowledge-os/models/bge-m3`, **only** when the models file has no cloud `embed` job (a `customer` instance); beside one it refuses search's jobs (`override_provider_mismatch`) | search by meaning on the Mac |
| `MEMORY_OS_LOCAL_DOCUMENT_PANDOC` | the path `command -v pandoc` printed | HTML and EPUB |
| `MEMORY_OS_DOCLING_PYTHON` | `/Users/USER/.local/share/knowledge-os/docling/venv/bin/python` | Docling |
| `MEMORY_OS_DOCLING_TOKENIZER` | `/Users/USER/.local/share/knowledge-os/models/bge-m3/tokenizer.json` | Docling |
| `MEMORY_OS_GRANITE_PYTHON` | `/Users/USER/.local/share/knowledge-os/granite/venv/bin/python`; both Granite variables or neither | Granite, optional |
| `MEMORY_OS_GRANITE_WEIGHTS` | `/Users/USER/.local/share/knowledge-os/granite/weights`, the folder of "The Granite runtime" | Granite, optional |
| `MEMORY_OS_DSH_PROFILE` | the models file's layer: `owner` or `synthetic` | descriptions |
| `MEMORY_OS_DSH_PILOT_CAP_USD` | the human's ceiling, such as `2.00` (a UTC day under `owner`, where a restart does not give it again; one start of the pipeline under `synthetic`) | descriptions, and pictures read by a cloud model |
| `MEMORY_OS_HARNESS_NOTE_FORMAT` | `2`: notes with mentions, sections and navigation for the graph; left out, the earlier format 1 | descriptions |
| `MEMORY_OS_MENTION_TYPES_FILE` | `<GRAPH_DATA_DIR>/mention-types.json`, made in "First start"; after a restore or `store new-store` the launcher points it at the same place in the store in use, so the plist stays as it is | descriptions of format 2 |
| `KOS_LOCAL_MODELS_ONLY` | `1`, for an install where no model may be a cloud one ("Nothing leaves this Mac") | every module that reads the models file |
| `GRAPH_DATA_DIR` | the graph's store, such as `<DATA_DIR>/graph` (the default when left out) | the graph |

Variables that the [pipeline's instructions](../apps/mdfy-pipeline/AGENTS.md) call retired (`MEMORY_OS_TEXT_MODEL` and the others) are not set: beside a models file some of them refuse the start.

## First start, in order

1. **Load the agent** with three separate folders in its plist: `DATA_DIR`, `BLOB_DIR` and `GRAPH_DATA_DIR`, none inside another that the plist does not name (the default `<DATA_DIR>/blobs` and `<DATA_DIR>/graph` also work). Then read the log: [deployment.md](deployment.md), "Create the log folder, then load the agent", and the start lines in "Check it before the other devices use it". In `server.log` each of these events is one line of JSON, among plain lines of the server's own, so this guide's `DOCLING_RUNTIME_CHECKED outcome=available` is one line with `"block":"DOCLING_RUNTIME_CHECKED"` and `"outcome":"available"` in it: search the log for the block's name, then read the fields. Each stage writes one line at the start:
   - `CONFIG_CHECKED`, then `MODEL_JOB_CONFIGURED` for each job of the models file;
   - `DOCLING_RUNTIME_CHECKED outcome=available`;
   - `READY_VALIDATED`.
2. **Set up the owner and the graph before the first folder.** A new, empty library whose pipeline is on takes no folder until then; the app says "Set up the owner and the graph first" and adds nothing. Once it holds something of your own, such as a file, a text or a type, folders are accepted, and the same commands set the graph up later. For an eligible first upgrade in Finder, use [the installer’s graph dialog](#set-up-the-first-graph-in-finder). The following commands cover manual setup. The graph writes only into a Lake it marked itself. The first descriptions then have typed mentions, and the graph's cost comes file by file. Folders and files that are there already stay as they are. For an upgraded installation, use its current Library address and active graph folder. The installed service records its active roots in `<state folder>/generation.json`. A named workspace uses its own address and store as shown below. If a graph has run here before, recover its original store and mark before proceeding. From the clone, with the server running:

   ```sh
   G="<active graph folder>"
   MCP="http://127.0.0.1:<PORT>/mcp"  # for a named workspace use /w/<id>/mcp
   run() { PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m kos_graph "$@"; }
   run prepare --data "$G"
   run owner --data "$G" --name "<the owner's full name>" --alias "<another form of it>" --alias "<the short name as in the notes>"
   run lake mark-test --url "$MCP" --data "$G" --with-files
   ```

   If marking reports `own_types`, check that this workspace has **never had a graph**. A fresh store or a missing mark cannot establish that. Check the active folder and take a verified whole-store backup. On an upgraded installation run `./store backup` from the installed commands folder and require exit 0. To keep graph definitions separate in **this same library**, repeat marking with the additional option. You can also choose this policy for an empty library by using this command for its first mark:

   ```sh
   run lake mark-test --url "$MCP" --data "$G" --with-files --separate-user-types
   ```

   Check for `"mark": "new"`, a marker and `"mode": "separate_user_types"` in the result. Graph types can share a label such as Person with the user's type. Open the original objects by ID in the Library to check their fields and links. On a later check, the ordinary command with `--with-files` reports `"mark": "already"` and the same marker and mode. The scripted upgrade leaves graph setup to the operator.

   If setup stops, run the same command again with the same address and folder. It first looks in the Lake for the write that was cut off and can wait up to 45 seconds. A first marking finished this way reports `"mark": "resumed"`, or `new` if nothing of it had been recorded. If it refuses, do what its `message` says and see [the reason below](#when-a-stage-does-not-run).

   After marking succeeds, export the registry:

   ```sh
   run registry show --data "$G" --json > "$G/mention-types.json"
   ```

   Use the same library owner's name and aliases whenever repeating setup. Give every form of the owner's name, each with its own `--alias` (the option can be repeated), before the first "Update graph": the full name, and the short name as it stands in the notes. A form given later does not join the persons already made. For example, for an invented owner: `run owner --data "$G" --name "Alex Q. Example" --alias "Alex Example" --alias "Alex"`.

   The registry export writes the list of types that format-2 descriptions sort mentions into. Write it again after each release of new types applied from the inbox; each description reads it anew.
   To set up a different workspace intentionally, make it first (the sidebar's head, "New workspace…", or `curl -X POST -H 'content-type: application/json' -d '{"name": "<name>"}' http://127.0.0.1:<PORT>/workspaces`, which answers its `id`), then set up its own graph store the same way, with its own address and store, before its first folder:

   ```sh
   G="<data directory>/workspaces/<id>/graph"
   run prepare --data "$G"
   run owner --data "$G" --name "<the owner's full name>" --alias "<another form of it>" --alias "<the short name as in the notes>"   # every form, as above; e.g. --name "Alex Q. Example" --alias "Alex Example" --alias "Alex"
   run lake mark-test --url http://127.0.0.1:<PORT>/w/<id>/mcp --data "$G" --with-files
   run registry show --data "$G" --json > "$G/mention-types.json"
   ```

   If access keys are on, first make a key for the workspace whose graph you set up, the default one too, on the Models page (**New key…**) and give it to the lines with `--url` or `--mcp`: `export KOS_GRAPH_MCP_KEY="<the key>"`. Without a right one they stop with `key_needed`, `key_unknown` or `other_key` and say what to do. Unset the variable at the end.

   Then, with the server stopped, add `"settings": {"MEMORY_OS_MENTION_TYPES_FILE": "<data directory>/workspaces/<id>/graph/mention-types.json"}` to that workspace's entry in `<data directory>/workspaces.json` (the path is absolute and inside its directory), and start the server again; without it the workspace's format-2 descriptions leave mentions untyped. Write the file again after each release of new types, as above.

   A new workspace has no `models.toml` and no Harness settings, and nothing of it leaves the Mac until they are written ([deployment.md](deployment.md), "Workspaces"). Its folders are added in the web app at `/w/<id>/`.
3. **Start the app once, then run `setup`.** `setup` needs the app to have started once (`app_never_started` otherwise), a `DATA_DIR` in the plist (`data_dir_not_set`), a store of this release (`store_from_earlier_build`, naming the store) and a backup folder that holds no root, state folder, clone or watched folder (`backup_folder_unsuitable`). Choose the backup folder on another disk if you can. `setup` makes the backup folder when the folder around it exists, and a missing graph folder. `store_missing` means that the folder with the data or the originals is not there. **Update** and a restore of another version need git. If this Mac has none, run `xcode-select --install`; without it they end with `git_missing`.

   Choose a place for the state folder outside `DATA_DIR`, `BLOB_DIR` and `GRAPH_DATA_DIR`, such as `~/Library/Application Support/Knowledge OS state`. `setup` does not check this, and a state folder inside one of them stops the daily copy. From the clone:

   ```sh
   /usr/bin/python3 apps/updater/updater.py setup --clone "<clone>" --state "<state folder>" --plist ~/Library/LaunchAgents/<label>.plist --backups "<backup folder>"
   ```

   It writes `knowledge-os-store.json` into each of the three folders and the backup folder, and a pointer to the current folders. It leaves a small folder (`<state folder>/commands`) with **Update**, **Status** and the command `store`, and in it the folder `package`, where the files of a new version go ([operations.md](operations.md), "Updating"). It records where this Terminal finds pnpm and uv, and **Update** builds with them later: if pnpm is not in a usual place, run `setup` from a Terminal where `pnpm` works. To name another backup folder later, run `setup` again: it changes only that and never the store in use. A backup folder that holds the copies of another install is refused. From now on the launcher looks for the three store files before each start, and waits when a disk is away ([operations.md](operations.md#a-disk-that-is-away-full-or-closed)).

   Then connect an external disk and choose it on the page, in **Models → Storage and backup**; macOS asks once whether Knowledge OS may use it ([operations.md](operations.md#copies-by-themselves)). The second way is the file **Копия на диск** in the `Knowledge OS` folder of your home folder, or in `Knowledge OS (<port>)` for a second installation. Until a disk is chosen, the only copies are in the backup folder, and no copy is made by itself.
4. **Make a first copy and a restore, on a folder with invented files.** Add a folder with a few invented files (step 5), then `store backup`: it closes the app, copies, checks and starts the app again; exit 0 is a whole copy, 3 a copy with originals missing (named), 1 no copy. Then `store restore` lists the copies, `store restore <ID>` restores into new folders `knowledge-os-g<N>` beside the old ones, `store back` returns to the former folders ([operations.md](operations.md), "Backing up and restoring"). To leave the test behind, run `store new-store`: it starts an empty store beside the old one with only `models.toml`, switches to it and deletes nothing; delete by hand the folders it prints, the test copies, the test folder and the logs. The reset by hand in [deployment.md](deployment.md) is not for an install that was set up. Then run the graph set-up of step 2 again, all of it, before the person's own folders: the new store is empty and takes no folder until then, it has no list of mention types until the last line writes one, and descriptions made earlier leave mentions untyped (the graph reads the whole note and types what it finds itself, so nothing has to be described again). `G` is now the new store's graph folder, not the one in the plist: `store new-store` prints the new folders (a graph folder inside the data folder is `graph` in `knowledge-os-g<N>`), and `roots` in `<state folder>/generation.json` names it at any time. Other workspaces are made anew too.
5. **Add the watched folders**, in the web app: [deployment.md](deployment.md), "The watched folders". If a folder is in Documents, Desktop, Downloads or iCloud Drive or on another disk, stay at the server's Mac and answer "Allow" when macOS asks, or first give Full Disk Access to the program the LaunchAgent starts (`python3` with the updater, `node` without it).

## Check each stage

Add a folder that holds one small PDF, one scanned page, one DOCX and one short recording, then:

| Stage | Done when |
|---|---|
| Conversion | The file's page shows the note; the log has `CONVERT_ROUTE_FINISHED route=docling` for the PDF and the DOCX and `fallback=none` |
| Pictures | The scanned page's note holds its text. A PDF with a picture whose place on the page could not be read reads "Partly read" and has a `MODEL_JOB_NOT_RUN` line for `read_pages` with `"reason":"region_geometry_unsupported"`: that line is no fault, and the file is not in the Retry group. So are `picture_beside`, `picture_count_limit`, `frame_limit`, `frame_bytes_limit`, `text_incomplete` and `image_not_kept`; `no_ocr` and `native_text_repeated` lose nothing ([operations.md](operations.md), "Pictures that could not be read", says what "Partly read" means). `model_not_configured` and `egress_not_allowed` mean that no page model was asked: right only when the human left this stage out; otherwise correct the `read_pages` job or its rule before you add the person's folders. Look into every other reason, such as `model_unreachable`, `model_timeout`, `model_refused` or `invalid_page_answer` |
| Description | The row reaches "Ready", and the file's page shows the summary and sections. The log has `HARNESS_PASSES_DECIDED`, and `HARNESS_SANDBOX_CHECKED` with `"outcome":"verified"`, which is written at the start, before any file; "Not enriched" shows its reason on hover (see below) |
| Recording | A transcript, then a description, when a `transcripts` rule allows its model |
| Search | `PORT=<PORT> pnpm --silent run search "<a word from the PDF>"` in the clone finds the file ([development.md](development.md), "Search by hand"). The command takes `PORT` from its own shell, not from the plist, and asks port 8100 when it is not set, so with another port it answers "No Knowledge OS server answered" without it; the search page finds it by a phrase it does not contain word for word |
| Graph | In the Library, "Update graph" is offered; after a run the owner and the people named in the files are objects with links. The first press reads every described file's note: with a cloud model it costs what the notes would have cost one by one, in one go. On the Harness route the line under the button shows the cap of one run, and a run that reaches it stops; on the direct route the page shows neither the number of notes nor a cost before the first press, and a run stops after two hours. The next press goes on and does not read the finished notes again |

## Find local installations on a Mac

This inspection is optional. The [first upgrade](#first-upgrade-from-november-or-the-pilot) lists the installations for you.

From the prepared checkout, run `./apps/updater/Upgrade.command --list` as the signed-in user. This read-only command prints JSON. It checks regular plist files owned by that user in `~/Library/LaunchAgents`, including stopped services. It recognizes direct Node launches and the installed launcher. Manual starts, other wrappers and plists elsewhere are outside its scope.

- Match the `checkout`, `label` and configured `port`. For a scripted upgrade, keep the full `plist` path. The filename can differ from the label.
- `running` confirms that the matching job or its server child owns the listener. `inactive` means absent or idle. For `unconfirmed`, check `reason` before proceeding.
- `revision` is the checkout's Git HEAD when known. It cannot establish which code is in memory, the active data location or whether an upgrade is safe. `pilotPatch: true` requires both corrected broker files. A `managed` launch form says nothing about the release date.
- Check `skippedErrors` even for an empty list. A failure to read the directory exits with an error.

An authorized local MCP client can start `./apps/updater/Upgrade.command --mcp` over stdio and call `list_installations` with `{}` for the same inventory. Diagnostics go to stderr. Match `operationId` to `operation_id` there. Neither discovery mode selects an installation or starts an upgrade.

## First upgrade from November or the pilot

Use this once for a **running ordinary LaunchAgent** on November `d01c2d5` or pilot `edc0298` with its two-broker input correction. It upgrades one library at the same address. It cannot merge libraries, adopt a protected profile or handle additional workspaces.

With two installations, upgrade one, check it, then open the same file again for the other. Each keeps its own address, folders and history. Nothing joins two libraries into one.

Keep the old checkout, data folders and watched files in place. Use absolute paths for tools and model assets outside the old checkout and data folders. Leave room in your home folder for the application and its dependencies, a verified copy of your library, a new store and migration scratch space: at least four times the size of the library.

Put every key the models file names in its place before you begin ([Keys](#keys)). A missing key does not stop this upgrade, but the jobs that need it wait. A setup without a models file refuses the start of the pipeline without its key.

### First upgrade with one file

1. Sign in on the Apple Silicon Mac as the user running the service. Keep its Node 24 or newer in place. You need Apple's Command Line Tools with Git and system Python 3.9 or newer, the Mac's `launchctl`, `lsof`, `ps`, `osacompile`, `codesign`, `curl` and `tar`, and internet access. Check that the service is running.
2. Double-click the executable **KWIZ.command** in Finder. It can be anywhere, by itself. Leave Terminal open to follow progress. macOS can hold back a file that a browser, mail or a messenger brought. Go on only if the file came from the maintainer:
   - It says **Not Opened**: press **Done**. Open **System Settings → Privacy & Security** («Системные настройки → Конфиденциальность и безопасность»), scroll to **Security** and press **Open Anyway** («Все равно открыть») beside KWIZ.command. The button stays for about an hour after your try. macOS asks for the login password of this Mac.
   - It says that you do not have the access privileges to run it: the transfer took its executable permission. Run `chmod +x ~/Downloads/KWIZ.command` in Terminal, with the file's own place, and open it again.
3. Wait for the Russian dialog. The old service stays available during download and build. Finish syncing, close browser tabs and MCP clients and pause changes to watched folders. Continue with [Upgrade in Finder](#upgrade-in-finder), step 3.

The file asks GitHub for the latest published stable release of `rubywwwilde/knowledge-os`. Its tag must be `vX.Y.Z` with three decimal numbers without extra leading zeros, and its commit must be part of `main`. The command checks out that exact commit, even if development has moved on. If there is no release, the release lacks the upgrade tools or a check fails, the command stops. Check the message in Terminal. A missing compatible release requires the maintainer to publish one.

Each service gets a separate checkout and build tools under `~/Library/Application Support/KWIZ Releases/`. This file downloads and verifies Node 24.15.0, pnpm 11.10.0 and uv 0.11.7. The release must specify that pnpm version. The command installs from the frozen pnpm lockfile, builds the web app and syncs the locked pipeline and search environments with Python 3.14. No GitHub login, manual build or global package installation is required.

The service keeps its original absolute Node path and looks for uv in its new tools folder first. Keep the existing Node installation and the `KWIZ Releases` folder available across restarts. An interrupted build may leave a partial folder. A fresh build uses a separate folder.

The download covers the application. Configure [media and conversion tools](#tools), [model files and runtimes](#large-files), Docker, model servers and [provider permissions](#the-models-file) separately as needed.

**After an interruption**, correct any reported problem and open **KWIZ.command** again. An unfinished switch takes priority over a new download. Check the same service and destination, then confirm recovery. Cancel leaves the attempt available. If the saved files or target disagree, keep both stores and the recovery folders and ask the maintainer for help. Never start the old service manually.

What the file does next depends on how far the earlier attempt went:

- **It did not start, or it failed and the library stayed on its old version.** The file asks GitHub for the latest release. Choose the saved version or the latest one, then the library if asked. Without a connection it continues with the saved version. You can correct the service's settings before you reopen the file. If the upgrade had started and was returned, choose the latest version after such a change.
- **The saved build no longer passes its checks, and no switch is unfinished.** The file prepares the latest release and asks for confirmation in the next window.
- **It finished, but the present state cannot be confirmed.** The file says so, then prepares the latest release for another library. It names the commands folder and, when it can, the address and backup. If the service was only stopped or still starting, start it and open the **Upgrade.command** named there to see the result and graph setup again.

Starting again keeps the earlier build and attempt folders.

**After success**, the downloaded file can be moved or removed. Follow the backup instructions below. Use the installed **Update** for subsequent packages. It uses the tools of this installation. Keep `KWIZ Releases` and the app's own Node in place.

### Prepare a checkout yourself

For the checkout's **Upgrade.command** or the scripted mode, give each LaunchAgent its own permanent Git checkout of the new release. A later **Update** changes the code in that folder. A folder already in use by another installation or reserved for its unfinished upgrade cannot take a second library.

Follow [Clone and build](#clone-and-build) for the new folder, including the web build and both Python environments. The command needs the existing Node 24 or newer, Python 3.9 or newer, `uv`, Git and the Mac's `launchctl` and `lsof`. It records where it finds pnpm and uv, and the installed **Update** builds with them later. If pnpm is not in a usual place, start the command from a Terminal where `pnpm` works.

### Upgrade in Finder

Upgrade only on [a Mac that only you use](#what-you-need).

1. Sign in as the user who runs the service. Let pending edits sync, close the app's tabs and disconnect MCP clients. Pause changes in watched folders. The old server cannot count open clients. Keep it running until the command stops it.
2. In the **new** folder open `apps/updater` and double-click **Upgrade.command**. Terminal opens and shows progress. Leave it open until the result appears. Look for **KWIZ** in the Dock while each dialog is open. The command uses macOS's `osacompile` and `codesign` to create a temporary app for each dialog with its own identifier and a local ad hoc signature. It removes the app when the dialog exits.
3. In the Russian dialog, match the **old** installation by version, port and service name. Select it and click **Далее** (Next). Unavailable rows show the reason. If the service is missing, check [which installations the command can find](#find-local-installations-on-a-mac).
4. Check the service address and the destination folder and revision. Click **Обновить** (Upgrade) to proceed. **Отмена** (Cancel) is the default in both dialogs. It leaves the service and any unfinished work as they were.

The command checks the selection again before stopping that agent. If the installation has changed, reopen the command and check the selection afresh. The upgrade verifies the originals and migrates a separate copy offline. The old code and data stay where they were. The new store, private recovery files, launcher and commands live under `~/Library/Application Support/KWIZ Upgrades/`. Keep that directory and the new checkout in place.

The original label, port and watched folders carry over. The pilot keeps its model settings. The November build had no pipeline, so the upgrade stops if it finds an unexpected `models.toml` in that installation. Without a models file the new service defaults to local models only. Choose providers and permissions separately under [The models file](#the-models-file).

**After an interruption or error**, resolve the reported problem and reopen the file you started with. For **Upgrade.command**, use the same prepared folder. If a failed attempt left the library on its old version, you can also use another prepared folder or a newer release. It starts from the service's current settings. For **KWIZ.command**, follow [the one-file recovery instructions](#first-upgrade-with-one-file). If there is an unfinished upgrade, select **Продолжить** (Resume) for that service and confirm again. If the command stopped before saving an upgrade, select the original service again. Keep both stores and the journal. Before activation is committed, recovery can restart the old service. After commitment it resumes only the new store, even if startup failed. Never start the old service manually.

When the upgrade stops, the dialog and Terminal give a code in brackets. An installation that cannot be chosen shows the reason in words in its row instead: `inactive` is «запустите старую службу», `port_in_use` is «порт занят другой программой», `launcher_waits` is «новая версия ждёт, причину назовёт её страница». A stop during the download shows «Код проверки» and says what to do. These are the ones you can put right yourself; then open the same file again:

| Code | What it means and what to do |
|---|---|
| `inactive` | The old service does not run. Start it |
| `history_missing`, `store_missing` | The library's history, or one of its folders, is not there. Connect its disk or give access to it |
| `insufficient_space` | Free space on the disk of your home folder: at least four times the size of the library |
| `incomplete_backup` | The app's own copy of a file is missing or damaged. The old service runs again and its library is unchanged. Open it, upload each named file again with **Upload file**, an earlier version as that version, and open the same file again. Without the file the upgrade does not pass. If the message names no file, there is nothing to upload: ask the maintainer |
| `store_in_use` | Another program holds a file of the library. Quit it |
| `store_changed` | A file of the library itself changed while it was copied, although the old service was stopped. Close every program that uses the library's folders, such as a sync or clean-up program |
| `source_changes` | The old checkout has local changes. Ask the maintainer |
| `unsupported_workspaces` | The library has, or had, workspaces besides the default one. This upgrade does not take it |
| `store_overlap`, `watched_overlap` | The library, the program's folder or a watched folder lies inside another of them. Ask the maintainer |
| `git_missing` | Run `xcode-select --install` and wait for its end |
| `service_preparing` | A long history takes long, and the work goes on by itself. Wait, then open the same file again |
| `port_in_use` | Another program has the port. If the switch was already confirmed, quit that program or restart the Mac, and do not start the former version |
| `launcher_waits` | The new version waits. Open its address: the page says what is missing, usually the folder of the library, access to it, or space on the disk. Correct that |

**The way back.** Until the switch is confirmed, a failed attempt starts the old service on its own library. After it, no command returns the old release, and the pilot refuses the new store. The old checkout and data folders stay as they were. The attempt's folder under `~/Library/Application Support/KWIZ Upgrades/` holds a verified copy of the old library in `legacy` and a copy of the new library, made before its first start, in `backups`. Keep all of them. Work added after the switch is only in the new library, so ask the maintainer before you use an old one.

**On success**, the dialog shows the release, the verified legacy copy and the commands folder, and names the next step. When you close it, the folder with this installation's files opens: `Knowledge OS`, or `Knowledge OS (<port>)` for a second installation on this Mac. You can copy the paths from the dialog. Open the same address and go to **Models → Storage and backup**. The upgrade keeps the legacy archive for the earlier release and verifies a separate whole-store backup of the migrated installation before starting it. Check the time and health of that backup there. After adding new work, run `./store backup` from the commands folder. Use **Update** there for later releases. Both initial copies are on this Mac's own disk. Connect an external disk and choose it there, in **Models → Storage and backup**, or with the file **Копия на диск** in the folder that opened; macOS asks once whether Knowledge OS may use it. Each installation needs its own choice. Until you do, no other copy is made by itself ([operations.md](operations.md#copies-by-themselves)).

What the new version makes again by itself, what waits for your press and what stays as it is: [operations.md](operations.md#what-an-update-makes-again).

The browser opens a separate local copy for the installation. If the old copy holds changes the server had not confirmed, or the browser can't tell, a notice says so, with the least number of changes when it is known. Keep the site data and the old tabs. **Close** hides the notice for that copy and deletes nothing. In a rare case, when the earlier release was stopped while it was receiving changes, it had already lost some, so no notice is not proof that everything arrived. A tab of the earlier release that stayed open says that the server's history was replaced. Do not clear the site's data, although its text suggests that: it deletes the old copy at once. Copy any local-only work out of that tab, then reload it. Refresh the new tab if it was open during the change. Server history cannot recover a draft that never reached it.

Adding a model does not automatically send existing notes for enrichment. In the Note panel, use **Enrich again** for a current document that retained its base when enrichment was unavailable. If an older DOCX, PDF or CSV lacks the sections needed for enrichment, this same request rereads the retained original locally before asking the model for a description. A note is kept as it is, and no model is asked, when it holds text that a page model read from pictures or pages, or when the local reading of a Word file reports missing text that the note has. Operations then says why. The same happens when the original cannot be read here: it is missing or changed, or Docling is not set up ([The Docling runtime](#the-docling-runtime)). Correct that, then use **Enrich again**. A PDF is not compared: rereading it leaves out running page headers and footers. Reading a Word file keeps the words of a link but not its address, and leaves out the description written for a picture. The original file keeps all of these. No new upload is needed. The description may cost up to USD 0.50. The same model policy, authorization and spending checks apply. Multiple files with identical bytes share the result. Verify the search model separately. For manual graph setup or a named workspace, see [First start, step 2](#first-start-in-order).

### Set up the first graph in Finder

When you double-click **KWIZ.command** or a prepared **Upgrade.command** in Finder, the installer verifies the first upgrade before offering graph setup for the eligible default library. Check the service name and address in the Russian dialog. The upgrade is already complete. You can choose **Позже** (Later) and use the library immediately.

To set up now, confirm that this library has **never had a graph**, enter the library owner's full name, add any other forms used in notes one at a time, and confirm setup. If you are unsure about the library's history, choose **Позже**. The installer creates separate graph definitions alongside your own types, even if both have a label such as Person. It also saves the mention types used by format-2 descriptions. Setup makes no model calls and costs nothing. Configure models and search separately. Running **Update graph** in the Library is a later action that can incur model charges.

To return after **Позже**, open the active installation's checkout in Finder and double-click **apps/updater/Upgrade.command**. It checks the same installation and asks for fresh confirmation. Its verified whole-store backup must still match the current library history. If the history has advanced, follow the backup guidance in the dialog. If setup reports a partial write, keep the library and its graph store together and ask the maintainer for recovery help before another attempt.

### Scripted first upgrade

The same preparation and pause in edits apply. This command proceeds **without dialogs** and performs only the upgrade. The stdio MCP tool provides discovery only. Use the absolute path of one existing plist from [Find local installations on a Mac](#find-local-installations-on-a-mac), replacing the example below. For recovery, repeat it with the same path from the same checkout.

```sh
./apps/updater/Upgrade.command --plist "$HOME/Library/LaunchAgents/<filename>.plist"
```

On success, the `UPGRADE_COMPLETED` event lists the release, the verified legacy copy and the commands folder. Its `counts.history_without_notes` counts older versions that lacked a note. Their original files are preserved.

## Update

[deployment.md](deployment.md), "Update", then the parts below that changed.

An installation of 1.0.2 or later finds the next versions by itself: press **Update now** on its page ([operations.md](operations.md#updating)). To get there from an earlier one, use **Update** with the files of the new version, or `KWIZ.command`.

With the **Update** command ([operations.md](operations.md)), an open browser tab of the app holds the update: it waits for up to an hour, and goes on by itself when every tab is closed.

Files read by the earlier version keep their text. If this version reads or describes them better, the Models page says under Operations how many; press **Renew these files** when the models may be busy. After the update from the pilot that is every finished file; after the update from the November version there are none, because its files are converted at the first start. Set up the models first: files whose text came from a model that is not set up are left as they are.

On an ordinary installation, **Update** checks the backup before installing anything. It asks about lost originals first ([operations.md](operations.md#updating)). It stops if you do not go on without them, if it cannot read the inventory of originals, or if it cannot verify the copy against its receipt. A copy that lacks only the originals you accepted as lost serves the update. Check the reason in **Status**. A manual `store backup` keeps an incomplete copy with a warning and exit code 3. Protected installations use their own backup checks.

After `setup`, **Status** reports `history_missing` if the default or a registered workspace has lost its `sync.sqlite`, or the workspace registry cannot be read. The launcher keeps the app stopped to avoid creating an empty history in its place. Restore access to the original file at the path shown in **Status**, then double-click **Status** to retry startup.

These checks require the updated **Update** command, its helpers and the updated launcher to be installed together before the update starts. Downloading a package that contains them leaves the current commands and launcher in place.

**The first update to this release** is still run by the commands installed before it. Put every key the models file names in its place first: those commands judge by their own rule, and with a missing key they can undo the update after 10 minutes. Move the directory of a workspace that was removed from the registry out of `DATA_DIR` ([deployment.md](deployment.md#workspaces)). Close every page of the app, and do not type in it until the Update window has finished. What to do in the browser afterwards depends on how it ended:

- **The update succeeded.** A tab that stayed open from before does not send its changes and says that the history was replaced. Do not press its button. Copy what you need, then reload the page.
- **The update was undone.** If the new version had already started, every browser used before usually says that the history was replaced, also after a reload and also when nothing was typed. What you typed during the update is then only in that browser page. Copy what you need first, then press **Load restored history** once in each browser. The page of the earlier release deletes that browser's copy at once, without asking. If no page says so, the library in use did not change, and there is nothing to do.

If a page stays on "Opening the Knowledge Lake" after the update, tabs from before it are still open; after 20 seconds the page says so too. First copy out what you typed since the update in any tab still open, then close all tabs of the app, then open one.

From the next update on, what you type meanwhile waits in the browser and is usually sent to the library that comes back. If the page says that the history was replaced, it was not sent: copy it before you press **Load restored history** ([operations.md, "Updating"](operations.md#updating)).

Whoever builds this release's package states this with `--risk`, once for each sentence (`apps/updater/build_package.py`): the installed updater shows the sentences under "Risks" before anything changes. For this release:

```sh
  --risk "Put every key the models file names in its place first: with a missing key this update can be undone after 10 minutes" \
  --risk "Close every page of the app and do not type in it until this window has finished" \
  --risk "Afterwards copy what you typed meanwhile, then reload each open page; if the update was undone, press Load restored history once in each browser" \
  --risk "The former version cannot open the new store: only the copy made by this update leads back"
```

A Mac installed from a bundle takes the git step from a bundle of the commits since the last one it got. Whoever gives it, with `main` at the commit to install (with nothing new since the last bundle, git refuses to make an empty one):

```sh
git bundle create knowledge-os-<n>.bundle delivered/<install>/<n-1>..main
shasum -a 256 knowledge-os-<n>.bundle > knowledge-os-<n>.bundle.sha256
git tag delivered/<install>/<n> main
```

On the Mac, in place of `git fetch && git checkout <commit>` in deployment.md's "Update", with both files in one folder outside the clone (`B` names it):

```sh
B=~/Downloads
(cd "$B" && shasum -a 256 -c knowledge-os-<n>.bundle.sha256)
cd ~/Applications/knowledge-os
git log --oneline -1
git switch main
git status --short
git bundle verify "$B/knowledge-os-<n>.bundle"
git pull --ff-only "$B/knowledge-os-<n>.bundle" main
git log --oneline -1
```

- `shasum` must print `OK`. The first `git log` prints the running commit: write it down, it is the way back.
- `git switch main` matters after a way back: `git checkout <commit>` leaves the clone on no branch, and a pull there moves only that loose position and leaves `main` behind.
- `git status --short` must print nothing: an edit on the Mac can stop the pull. Don't force it; ask the giver.
- `git bundle verify` ends with "Repository lacks these prerequisite commits" when the Mac misses an earlier bundle: ask for one made from the tag of the commit the Mac is at. Stop there if it fails; don't run the pull.
- The last line prints the commit that is now installed: tell it to the giver, who can then check that the Mac is at the tag they made, before they cut the next bundle.

Then run the commands of deployment.md's "Update" after its `git fetch` line.

The parts that changed:

- A rule that lists recordings for a local recipient now reaches the answer model, the reranker and the graph for those recordings too, where it opened only their descriptions before. If you do not want that for a recording, take it off the rule **before** the update; its next description and its next graph run then need the rule again. Look at the rules with `memory-os config check`.
- A protected profile (`KWIZ_PROFILE`; the install in this guide has none) refuses every cloud provider in the models file, used by a job or not, and a page model given only by variables: the start ends `invalid_model_config`, and the Models page names the provider. An install without a profile gets the same refusal (`cloud_forbidden`) with `KOS_LOCAL_MODELS_ONLY=1`, as in "Nothing leaves this Mac".
- Files with pictures left unread, and recordings that waited for the speech weights: some go on by themselves and some need **Retry now** once; see "Pictures that could not be read" and the section before it in [operations.md](operations.md).
- `apps/search/uv.lock`: `(cd apps/search && uv sync --locked)`.
- `apps/mdfy-pipeline/docling-runtime/requirements.txt`: install it again into the Docling runtime, then convert one PDF and check `CONVERT_ROUTE_FINISHED route=docling`.
- `OCR_MODELS` in `apps/mdfy-pipeline/src/memory_os/converters/docling_structured_child.py`: fetch the OCR model it names as in "The Docling runtime", step 3, and check its digest against the table, before the service restarts; until the file is there, every PDF and picture ends `docling_model_weights_unavailable`.
- The image ID (`IMAGE` in `apps/mdfy-pipeline/src/memory_os/harness_worker.py` and in `apps/graph/src/kos_graph/harness/pins.py`, and `ACCEPTED_RUNTIME_IMAGE` in `pins.py`; see `harness-image/README.md`): run `harness-image/build.sh` before the service restarts; until the image is there, descriptions end `sandbox_unverified`. When `ACCEPTED_RUNTIME_IMAGE` in `pins.py` changed too, the next "Update graph" press reads every note again, at a price.

## When a stage does not run

| What the log or the hover says | What to do |
|---|---|
| `STARTUP_FAILED` with `environment_sync_failed`, `invalid_model_config` and the rest | [deployment.md](deployment.md), "Check it before the other devices use it" |
| `DOCLING_RUNTIME_CHECKED outcome=unavailable` with `not_configured`, `interpreter_missing`, `interpreter_broken`, `tokenizer_missing`, `sandbox_missing` or `runtime_unavailable` | The two Docling variables, the runtime, `/usr/bin/sandbox-exec`; then load the agent again |
| `UNIT_FAILED reason=docling_...` (with the profile) or `DOCLING_FALLBACK` (without it), with a `docling_reason` such as `docling_worker_modulenotfounderror`, `docling_worker_packagenotfounderror` or `docling_model_weights_unavailable` | Install the runtime again from `requirements.txt`; check the weights' digests |
| "Not enriched", `model_not_configured`, `profile_missing` | `MEMORY_OS_DSH_PROFILE` is not set |
| "Key refused", `model_key_refused` | The model provider did not accept the key the models file names for `harness_generate` and `harness_review`; check that key |
| `egress_not_allowed`, `profile_refused` | `MEMORY_OS_DSH_PROFILE` is not `synthetic` or `owner`, or differs from the models file's layer |
| `model_not_configured`, `pilot_cap_unset` or `harness_budget_config` | `MEMORY_OS_DSH_PILOT_CAP_USD` is not set, or is not a positive number |
| `harness_budget` on pictures or a description | The spending limit `MEMORY_OS_DSH_PILOT_CAP_USD` has no room left. Raise it and start the app again, or press **Retry now** when it has room again (under `owner`, from the next UTC day) |
| Adding the first folder is refused with `setup_first` | The library is new and empty: "First start", step 2, then add the folder |
| `model_not_configured`, `sandbox_unverified` | Docker is not running, its folder is not on `PATH`, its context is not a `unix://` socket, or the pinned image is missing |
| `egress_not_allowed`, `route_refused` | The Harness jobs differ from the models file above (model, address or provider order), or no `[[egress]]` rule matches their model |
| `egress_not_allowed`, `source_refused` | No `[[egress]]` rule lets this material go to that model |
| `HARNESS_MODEL_REFUSED` (a description) or `HARNESS_BROKER_REFUSED` (the graph) with `"reason":"content"`, or "No answer this time" again and again, with a local model | The model may think before it answers: switch that off at its server, as in "A complete file for local models only" |
| Update graph not offered: `graph_not_set_up`, `key_by_variable`, `key_missing`, `key_file_unsafe`, `pipeline_not_ready` | "First start", step 2 (the files already here stay as they are); a key from a file or the Keychain; make the key file readable only by you (`chmod 600`); wait for `READY_VALIDATED` |
| Run refused `store_not_bound` | Check the active graph folder. For a known first setup, complete the marking step. If this workspace already had a graph, recover its matching store and mark |
| Run refused `no_marker` or `marker_mismatch`, or marking refused `store_already_bound` | Check the port, active folder and workspace. Recover the original marker type and object if renamed or trashed. For a separate graph, restore the Lake and its graph store together from a verified backup if their binding cannot be confirmed. For ordinary setup, the command's message gives the expected names and recovery options |
| `mark-test` refused `other_workspace` | The address and the folder belong to different workspaces. Take both from the same one |
| `mark-test` refused `other_folder` | The server at this address uses another graph folder, or cannot read this one. Check the port. The folder is `GRAPH_DATA_DIR` of the plist, or `<DATA_DIR>/graph` when it is not set; once `setup` has run, `roots` in `<state folder>/generation.json`; for another workspace `workspaces/<id>/graph` |
| `mark-test` refused `other_graph` | This library already contains a graph mark. Locate its original graph folder and mark, or restore them together from a verified backup |
| `mark-test` refused `own_types` | If this library has ever had a graph, recover its store and mark. For a first graph alongside hand-made types, follow [First start, step 2](#first-start-in-order) |
| `separation_not_enabled` | This store already has an ordinary binding. Keep it and repeat marking with `--with-files` alone |
| `assertion_conflict` | A user type has the exact name `Assertion`, which the history view reserves for the graph. Keep the user type. Separate setup stops here |
| `setup_incomplete` | An earlier write of the graph was cut off, and it is not certain whether the Lake has it. With the same address and folder, run `run lake mark-test --url "$MCP" --data "$G" --with-files --separate-user-types` ([First start, step 2](#first-start-in-order)). It can wait up to 45 seconds. If it reports `new`, `resumed` or `already`, start the graph again. If it refuses, do what its `message` says and repeat it. Restore the Lake and graph store together from a verified backup only when that message says so |
| `registry_id_missing` in separate mode | Recover the missing graph definition by its original ID, or restore the matching Lake and graph store from a verified backup |
| `mark-test` refused `marker_ambiguous` | The graph's mark is there more than once. Nothing was changed; send the command's line to whoever installed the app |
| `mark-test` refused `lake_not_empty` (the older option `--new-empty-lake`) | Run the command with `--with-files`; nothing has to be deleted |

## Operating and updating the installed copy

After the first start, the person who runs the copy uses [the operations guide](operations.md): what starts after login, the
Operations view with "Retry now", "Resume service" and "Save diagnostics", and the "Update" and "Status" command files.
Whoever installs puts `update.conf` and `ops.json` beside those files once (clone, state directory, LaunchAgent file, backup
index, the pipeline interpreter, the server address); [deployment.md](deployment.md) says what each holds.
