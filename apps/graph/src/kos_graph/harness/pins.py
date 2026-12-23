"""The pins the graph's runner shares with the pipeline's Harness Enrich runtime (SPEC-089 "Runtime"). A test compares them with the
pipeline's `harness_worker.py` and `harness_broker.py` whenever that tree has them."""

from __future__ import annotations

import hashlib
from pathlib import Path

PACKAGE = "@deepseek-ai/dsh"
PACKAGE_VERSION = "0.2.2-rc.5"
PACKAGE_PIN = f"{PACKAGE}@{PACKAGE_VERSION}"
# The image the runner starts, built by apps/mdfy-pipeline/harness-image/build.sh.
IMAGE = "sha256:5df36f2ac2f6dbcd1e5b5c3a2c9de0b865e4785bf4185a4f4067cfc6b9399228"
# The runtime the passes were accepted on, named in the run fingerprint (`passes.runtime_pin_digest`). A rebuild shown to have the same
# content (the same node_modules and Debian packages) keeps it, so no note is read again; a real change of the image changes both.
ACCEPTED_RUNTIME_IMAGE = "sha256:34e5d1377d77f8fd877493b8aa94d1f7e306ffb267b8dd0f6261d7900dfdbe03"
# The broker the passes were accepted on, named in the run fingerprint (`passes.runtime_pin_digest`; SPEC-096 amendment (j), j5). It is the SHA-256 of
# the broker source at the revision before amendment (j), so that a change that alters only the transport (recipient, headers, settlement,
# refusals) reads no note again. A change of what the model is sent sets it to the new file's digest, and `test_harness_broker_body` guards that.
ACCEPTED_BROKER_SHA256 = "5cf97e93202a990b0ea592186512b305d9cc07554a605964549816ba689ec841"
MODEL = "deepseek/deepseek-v4.1-flash"
BASE_URL = "https://openrouter.ai/api/v1"
PROVIDER = {"order": ["wafer", "deepinfra"], "only": ["wafer", "deepinfra"], "allow_fallbacks": True,
            "max_price": {"prompt": 0.30, "completion": 1.20, "request": 0}}
FILE_PROVIDER = {"order": ["wafer", "deepinfra"], "allow_fallbacks": False}   # what the models file's job must say (the same effect)
PROVIDERS = ("wafer", "deepinfra")
# `harness_route`'s answer for today's OpenRouter route: what the runner gives the broker when its caller names no recipient. A test compares it with the broker's.
OPENROUTER_RECIPIENT = {"provider": "openrouter", "scheme": "https", "host": "openrouter.ai", "port": 443, "path": "/api/v1/messages",
                        "model": MODEL, "upstream_pin": True, "session_header": None, "settled_cost": ["cost"], "drawn_allowance": None}
USER_AGENT = "knowledge-os/1.0"                    # the client's own, to every provider (SPEC-064, sixth amendment)
ALLOWANCE_CAUSES = ("insufficient_quota", "billing_hard_limit_reached", "credit_balance_exhausted")   # equal to the broker's and to `model.QUOTA_CODES`

# SPEC-096 part 7: a note run makes up to three passes; a pass's own share, PASS_USD, binds on settled spend (Amendment (h)); the note and command
# caps bind on reservations.
PASS_SECONDS = 600                       # one pass (the runner's bound; the broker's control stays within its 720)
LOCAL_WAIT_SECONDS = 285                 # SPEC-327 B0: a local recipient's broker waits this long for the next byte (equal to the pipeline's; a test compares)
LOCAL_BRIDGE_SECONDS = 300               # the bridge and the agent's idle limit wait 15 seconds more, so the broker names the reason
CLOUD_BRIDGE_SECONDS = 45


def pass_seconds(local, left):
    """One pass's own time: a local recipient's pass has no limit of its own (the note's time ends it), a cloud one keeps `PASS_SECONDS`."""
    return left if local else min(PASS_SECONDS, left)


NOTE_SECONDS = 1800                      # a note run's passes end by this less HORIZON_MARGIN, counted from its first pass
HORIZON_MARGIN = 30
MIN_PASS_SECONDS = 180                   # a pass starts only while this much remains to the horizon
PASS_REQUESTS = 4000                     # the lead's and every helper's: a guard against a broken counter (Enrich's `PASSES_MAX_REQUESTS`)
NOTE_USD = 0.50                          # all passes of one note run (the owner's word, DEC-373; Enrich's `DESCRIPTION_CAP_USD`)
MIN_PASS_USD = 0.09                      # a pass starts only with at least this budget: USD 0.10 of the binding cap left (Enrich's `MIN_CAP_PASS_USD`); a first reservation (about 0.025 for 32 KB) fits with room
BUDGET_MARGIN_USD = 0.01                 # a pass's cap budget (the broker's `limit`) is min(note left, command left) less this
PASS_USD = 0.17                          # Amendment (g): one pass's own share; Amendment (h): the broker's `share`, refused for good once settled spend reaches it
COLLECT_SECONDS = 10                     # Amendment (g), g1: after the host stops a draft's agent at its time or money, the export is read for at most this; inside HORIZON_MARGIN
REPEAT_LIMIT = 6                         # (n): first cycle switches to B, next cycle stops
REPEAT_CYCLES = 3                        # Amendment (l), l1: a cycle is refused after this many full rounds, and at the least `REPEAT_LIMIT` turns
REPEAT_PERIOD_MAX = 4                    # the longest cycle (in turns) the rule catches; the control's `repeat_periods`
# SPEC-104 part C: a pass is stopped when it forwards no more than its idle bound of requests with no new answer state: IDLE_SMALL for a `SOURCE.md`
# of at most IDLE_SMALL_CHARS characters (C9.2), else `max(IDLE_MIN, ceil(source_chars / IDLE_CHARS))`. The host reads
# the state with an answer-state check, at most every ANSWER_CHECK_SECONDS and bounded by ANSWER_CHECK_TIMEOUT. None of these is in a digest.
IDLE_MIN = 120                           # above the 113 requests of the largest recorded pass that ended by itself (a note above IDLE_SMALL_CHARS)
IDLE_CHARS = 500                         # the bound grows with a note past 60,000 characters
IDLE_SMALL = 60                          # C9.2: 1.6 times the largest `idle_max` (37) of the 48 passes that answered, all on notes of at most 1,621 characters
IDLE_SMALL_CHARS = 2000                  # just above the largest note measured; a larger note keeps IDLE_MIN until stands with larger notes give evidence
WRITE_REPEAT_LIMIT = 3                   # C9.1: the broker refuses a request whose conversation holds one write or edit turn's record this many times, consecutive or not (the control's `write_repeats`)
ANSWER_CHECK_SECONDS = 10
ANSWER_CHECK_TIMEOUT = 5
POLL_TOOLS = ("job_output", "job_list")  # the Harness's job tools: calls of them are not counted toward a run (a quiet job answers the same each time)
PASSES = 3
REQUEST_MAX_BYTES = 16 * 1024 * 1024     # one model request: a memory bound of the broker, `broker.PASSES_REQUEST_MAX_BYTES` (its digest is in the prompt digest)
ANSWER_MAX_BYTES = 1024 * 1024           # the exported answer, its parts together (H1)
ANSWER_PARTS = 16                       # 16 x PART_ITEMS is above H8's 300 roots and 300 links
PART_ITEMS = 40                          # what the prompt names as a part's size (the host does not count it)
MAX_OUTPUT_TOKENS = 16384
INPUT_LAYOUT = "harness-passes-3"
# the bounds of the input files (part 2)
FACTS_MAX_BYTES = 1024 * 1024
HEADER_MAX_BYTES = 512 * 1024
REGISTRY_MAX_BYTES = 256 * 1024
KNOWN_MAX_BYTES = 4 * 1024 * 1024
REVIEW_FILE_MAX_BYTES = 1024 * 1024      # PREVIOUS.json and REMARKS.json, each
BUNDLE_MAX_BYTES = 24 * 1024 * 1024         # past the stored note's own 16 MiB bound, so that bound binds first (SPEC-096 Amendment (f), F10)

BROKER_PATH = Path(__file__).with_name("broker.py")
STUB_BROKER_PATH = Path(__file__).with_name("stub_broker.py")


def broker_sha256() -> str:
    return hashlib.sha256(BROKER_PATH.read_bytes()).hexdigest()
