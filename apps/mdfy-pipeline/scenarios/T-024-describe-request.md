# The `describe` request of the shared picture reading (T-024)

Acceptance record of AC-9 in [SPEC-013](../docs/specs/SPEC-013-one-registration-per-format.md) for task T-024. Run by the Implementer's driver on the built tree; an independent Verifier repeats it. Only an invented picture goes to the model: four boxes labelled INTAKE, CHECK, ARCHIVE and REVIEW and three box-to-box arrows (INTAKE to CHECK, CHECK to ARCHIVE, CHECK to REVIEW labelled NO), plus one arrow from the free label OK into ARCHIVE with no box at its tail, so a correct answer has 4 nodes and 3 edges. The driver draws it from a 5x7 bitmap font with the standard library. The only recipient is `gpt-6.1-terra` at `https://api.openai.com/v1`, reached through the counting loopback proxy. The key stays in the driver's environment.

## Tools (under `scenarios/`)

| File | Use |
|---|---|
| `check_describe_request.py` | The driver. Draws the picture, calls `ModelRoles.from_env().page_reader(digest)` through the proxy, runs the stub checks and the PDF comparison, prints one JSON document with every check and a `verdict`. Exit code 0 only when every check is true; a skipped PDF comparison is `pending` and exits 1. |
| `counting_proxy.py` | Loopback proxy that forwards to the real endpoint and keeps only counts and digests per request: mode, images, data parts (text parts after the prompt), digests of the prompt, the system text, the data part; per `scan` response the digest of its normalized `text`. A malformed request gets a 400. |
| `t022_fixtures.py` | The AC-8 PDF fixtures, used for the byte comparison with T-022's reference. |

## Run

From the module directory, with `uv` on `PATH` and `OPENAI_API_KEY` in the environment. `REF_SRC` is a copy of the module's `src/` at T-022's accepted state (`git archive` of that revision); `FONT.ttf` is any TrueType font with Cyrillic letters.

```sh
uv run --locked python -B scenarios/check_describe_request.py NEW_WORK_DIR --font FONT.ttf --reference-src REF_SRC > report.json
```

The proxy reads the key and the driver never prints it. A `model_unreachable` outcome is repeated up to 3 times.

## What each check means

| Check | Meaning |
|---|---|
| `real.describe_has_every_key`, `real.describe_kind_in_closed_list` | The real answer has every `DESCRIBE_SCHEMA` key and a `kind` from the closed list. |
| `real.describe_prompt_equals_pinned_digest` | The prompt text seen at the proxy, and the module's `DESCRIBE_PROMPT`, both hash to the digest in `tests/fixtures/picture_pins.json`. |
| `real.describe_has_one_image_one_data_part` | The describe request holds one image part and one data part. |
| `real.data_part_digest_equals_scan_answer_digest`, `real.reader_digest_equals_scan_answer_digest` | The data part is the same picture's own `scan` answer, normalized (trimmed, LF); the reader's reuse-key digest equals it. |
| `real.withheld_has_no_data_part`, `real.no_scan_has_no_data_part` | `use_transcription=False`, and an ordinal with no earlier `scan`, send no data part. |
| `real.scan_user_text_equals_t022`, `real.mixed_user_text_equals_t022`, `real.system_text_equals_t022_in_every_request` | The `scan` and `mixed` prompts and the system text keep T-022's pinned digests (`tests/fixtures/picture_pins.json`; with a repeated attempt the digests are compared as a set). |
| `real.last_attempt_of_each_label_status_200` | The last attempt of each real request (`scan`, `describe`, withheld, `mixed`, no `scan`) was answered with status 200; an earlier `model_unreachable` that was repeated does not count. |
| `unlisted.*` | In restricted mode an unlisted ordinal of a `picture` unit is refused with `visual_unit_not_authorized` and no request reaches the transport. |
| `stub.missing_key_refused`, `stub.control_character_refused` | A stub answer missing a key, and one with a control character, are each `model_answer_invalid` after one request, with no fallback. |
| `stub.budget_16_then_refused` | 16 describe calls pass and the 17th is `model_budget`: describe shares the 16-call budget. |
| `pdf.<case>.byte_identical` | For each of AC-8's six PDF fixtures the built code and the reference copy send byte-identical request bodies to a recording stub. |

The trace of the real run holds `PAGE_MODEL_STARTED picture=N mode=describe transcription=attached|withheld|absent` and `PAGE_MODEL_ACCEPTED picture=N mode=describe kind=diagram`; the refusal run holds `PAGE_MODEL_REFUSED ... reason=visual_unit_not_authorized`. Since the review before integration these lines are written by `visual_evidence.picture_event` with the function name `read_picture`, always with `language` (`none` when no code is sent). Their keys equal those of the three `PAGE_MODEL_*` lines of `tests/fixtures/trace_samples/image.txt`, apart from the caller's envelope keys (`operation_id`, `sha256`, `reader`) and the optional ones; the module test compares them line by line.

## Latest run (2026-11-24, after the pre-push review fixes)

Verdict `pass`, exit code 0, 28 of 28 checks true.

| Item | Observed |
|---|---|
| Picture | 2,659 bytes, SHA-256 `ad457d51cb415ad79d8a3bf52a34d9bbcaad9603f579c07918b8aecfb9d7bac4` |
| Describe prompt | SHA-256 `2512796512d53e5bc4b5f691c55791116db17f941735599826b73bc3b3302de7`, equal to the pinned digest |
| Real requests | 5, all status 200, no repeat: `scan` (1 image, 0 data parts), `describe` (1 image, 1 data part, digest `2a8242df6099c5b5db30e80de13f90f3371577702b8e9b13af3eb2aa09d954fd`, equal to the `scan` answer's text digest), `describe` withheld (0 data parts), `mixed` (0), `describe` for an ordinal with no `scan` (0) |
| T-022 digests | system `342dcdb7…daa744b`, `scan` prompt `0a837dab…34e7d`, `mixed` prompt `0fe62e20…567695`: all equal in the real requests |
| Real describe answer | every key, `kind` `diagram`, 4 nodes, 3 edges |
| Unlisted ordinal | `visual_unit_not_authorized`, 0 requests at the transport |
| Stubs | missing key and control character: `model_answer_invalid`, 1 request each; budget: 16 passed, 17th `model_budget` |
| PDF fixtures `ru`, `en`, `uk`, `mixed`, `scan`, `ru_white` | each 1 request, byte-identical to the reference copy's |

Findings: none open. A caller reads a picture with `describe` through `read_describe`, which writes the trace; `scan` and `mixed` on pictures log no `mode` until a traced wrapper exists (a later converter task). Not covered here: the language sentence on a real `describe` request (unit-tested only), and the host's relay of the new trace keys (`picture`, `mode`, `transcription`), which is a host task.

## Rerun 2026-11-24 (after the shared picture input's review fixes)

Verdict `pass`, exit code 0, 28 of 28 checks true, with `--font` and `--reference-src` as above. The driver is unchanged and still calls `read_describe` without `accept`; the `describe` trace lines now come from `visual_evidence.picture_event` with the function name `read_picture`.
