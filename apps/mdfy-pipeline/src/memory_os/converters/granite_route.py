"""Granite Docling V2 reads scanned pages and photographed pages in a second pinned runtime (SPEC-115).

This is the service side. The worker is `granite_child.py`, run by the Granite interpreter under
`/usr/bin/sandbox-exec` with the network denied. The module holds the settings and the start check, the call and its
budget, the checks of what is sent and what comes back, the Kazakh rule, the mapping of the worker's items to the
route's items, the cross-check with the OCR and its list of uncertain words, and the drop rule for a page the OCR
read nothing on.

The route is off (`not_configured`) until `start_check` has run and installed an available state, so nothing changes
for a caller that never runs it. A Granite failure never fails, holds or reroutes a conversion: the page keeps its
OCR items.

The log carries counts, identifiers and reason codes only, never a path, a word of the document or a weight digest.
"""

import base64
import difflib
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
from threading import Lock
from time import monotonic
import unicodedata
from dataclasses import dataclass, field

from . import docling_route, granite_child

PYTHON_SETTING = "MEMORY_OS_GRANITE_PYTHON"
WEIGHTS_SETTING = "MEMORY_OS_GRANITE_WEIGHTS"
SANDBOX = "/usr/bin/sandbox-exec"
NO_NETWORK = "(version 1) (allow default) (deny network*)"

# The constants of part 6, set by the measurement of part 8 and part 9.
GRANITE_MODEL = granite_child.GRANITE_MODEL
GRANITE_ROUTE = granite_child.GRANITE_ROUTE
GRANITE_THRESHOLD = 0.8
GRANITE_MAX_TOKENS = granite_child.GRANITE_MAX_TOKENS
GRANITE_MAX_PIXELS = granite_child.GRANITE_MAX_PIXELS
GRANITE_KAZAKH = False
KK_MIN_WORDS = 3
KK_MIN_SHARE = 0.02
GRANITE_DEADLINE_MARGIN = 20
GRANITE_PAGE_MIN = granite_child.GRANITE_PAGE_MIN
GRANITE_KILL_GRACE = 10
PROBE_TIMEOUT = 10
ASSET_LIMIT = 24 * 1024**2  # the Docling worker's `IMAGE_LIMIT`
PAGE_ITEM_LIMIT = 512
PAGE_TEXT_LIMIT = 32_000
UNCERTAIN_LIMIT = 100
KAZAKH_LETTERS = frozenset("әғқңөұүһ")
CYRILLIC = re.compile("[Ѐ-ԯ]")
WORD = granite_child.WORD
LOOKALIKES = str.maketrans("аеорсухкмтвніј", "aeopcyxkmtbhij")
ITEM_KINDS = frozenset({"heading", "paragraph", "list", "code", "table"})
OUTCOMES = frozenset({"read", "empty", "truncated", "invalid", "not_started"})
# The reasons that mean the runtime is not there: they turn Granite off until the service restarts.
OFF_REASONS = frozenset({"granite_metal_unavailable", "granite_weights_unavailable", "granite_weights_mismatch",
                         "granite_runtime_unavailable"})
GRANITE_PAGE_LIMIT = granite_child.PAGE_LIMIT
CHILD_REASONS = {"metal-unavailable": "granite_metal_unavailable", "weights-unavailable": "granite_weights_unavailable",
                 "weights-mismatch": "granite_weights_mismatch", "module-missing": "granite_runtime_unavailable"}
CHILD_CLASSES = {"input-invalid": "input_invalid", "load-failed": "load_failed", "no-logprobs": "no_logprobs"}
CLASS = re.compile(r"[A-Za-z0-9_]{1,30}")
PROBE_CODE = """
import importlib.util, os, sys
import mlx.core as mx
if not mx.metal.is_available() or mx.default_device().type != mx.DeviceType.gpu:
    sys.exit(3)
for name in ("mlx_vlm", "docling_core"):
    if importlib.util.find_spec(name) is None:
        sys.exit(4)
places = importlib.util.find_spec("docling_core").submodule_search_locations or []
if not any(os.path.isfile(os.path.join(place, "transforms", "deserializer", "doclang.py")) for place in places):
    sys.exit(4)
"""


@dataclass
class State:
    python: str | None = None
    weights: str | None = None
    outcome: str = "unavailable"
    reason: str = "not_configured"
    fault_digests: frozenset = frozenset()
    off: bool = False


_lock = Lock()
_state = {"current": None}


def install(state):
    with _lock:
        _state["current"] = state


def reset():
    """No route: the state of a process that never ran the start check."""
    install(None)


def current():
    """The installed state, whatever it says (the Door compares it with the one it installed)."""
    return _state["current"]


def sweep_work_folders():
    """Remove the `granite-*` work folders a killed service left in the receipts folder (the host removes its own
    after every call). Returns how many were removed; never raises."""
    folder = docling_route.directory()
    removed = 0
    try:
        stale = [] if folder is None else [path for path in Path(folder).glob("granite-*")
                                           if path.is_dir() and not path.is_symlink()]
    except OSError:
        return 0
    for path in stale:
        shutil.rmtree(path, ignore_errors=True)
        removed += not path.exists()
    return removed


def active():
    """The installed state while Granite is available and not turned off, else None."""
    state = _state["current"]
    if state is None or state.outcome != "available" or state.off:
        return None
    return state


def turn_off(trace=None):
    """Granite is off until the service restarts. The line is written once."""
    state = _state["current"]
    with _lock:
        if state is None or state.off:
            return False
        state.off = True
    if trace is not None:
        trace(9, "GRANITE_RUNTIME_CHECKED", outcome="unavailable", reason="runtime_unavailable")
    return True


def worker_env(weights):
    return {"PATH": os.defpath, "GRANITE_WEIGHTS": str(weights), "HF_HUB_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1", "DO_NOT_TRACK": "1",
            "TOKENIZERS_PARALLELISM": "false"}


def runtime(environ=None, *, docling_available=None):
    """`(outcome, reason)` from the settings and the files alone: the first reason that applies (part 4)."""
    environ = os.environ if environ is None else environ
    python, weights = environ.get(PYTHON_SETTING), environ.get(WEIGHTS_SETTING)
    if not python or not weights:
        return "unavailable", "not_configured"
    if docling_available is None:
        docling_available = docling_route.runtime()[0] == "available"
    if not docling_available:
        return "unavailable", "docling_unavailable"
    if not Path(python).is_absolute() or not Path(python).is_file() or not os.access(python, os.X_OK):
        return "unavailable", "interpreter_missing"
    folder = Path(weights)
    if not folder.is_absolute() or not all((folder / name).is_file() for name in granite_child.WEIGHTS):
        return "unavailable", "weights_missing"
    if not Path(SANDBOX).is_file():
        return "unavailable", "sandbox_missing"
    return "available", "-"


def probe(python, weights):
    """Run the interpreter in the worker's sandbox, isolated, bounded by 10 s: `-` or the reason it is unusable.

    It imports `mlx.core` only (Metal and the default device) and looks for the other packages without importing
    them. It reads no weights."""
    try:
        code = subprocess.run([SANDBOX, "-p", NO_NETWORK, python, "-I", "-B", "-c", PROBE_CODE],
                              env=worker_env(weights), check=False, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=PROBE_TIMEOUT).returncode
    except (OSError, subprocess.SubprocessError):
        return "interpreter_broken"
    if code == 0:
        return "-"
    return "metal_unavailable" if code == 3 else "interpreter_broken"


def start_check(trace, *, environ=None, docling_available=None, fault_digests=()):
    """The one call of the Door at start, after `DOCLING_RUNTIME_CHECKED`.

    Checks the Granite runtime, logs `GRANITE_RUNTIME_CHECKED` (importance 9), installs the state the route reads and
    returns it. `fault_digests` are the digests of a `raise:<sha256>:granite` fault of `MEMORY_OS_FAULT`."""
    environ = os.environ if environ is None else environ
    swept = sweep_work_folders()
    outcome, reason = runtime(environ, docling_available=docling_available)
    if outcome == "available":
        found = probe(environ[PYTHON_SETTING], environ[WEIGHTS_SETTING])
        if found != "-":
            outcome, reason = "unavailable", found
    state = State(environ.get(PYTHON_SETTING), environ.get(WEIGHTS_SETTING), outcome, reason, frozenset(fault_digests))
    install(state)
    trace(9, "GRANITE_RUNTIME_CHECKED", outcome=outcome, reason=reason, swept=swept)
    return state


# ---- the Kazakh rule (part 3 step 2) ----

def kazakh_counts(text):
    """`(Kazakh words, Cyrillic words)` of a text, each occurrence counted."""
    tokens = WORD.findall(unicodedata.normalize("NFC", text).lower())
    cyrillic = [token for token in tokens if CYRILLIC.search(token)]
    return sum(bool(KAZAKH_LETTERS & set(token)) for token in cyrillic), len(cyrillic)


def is_kazakh_bearing(text):
    kazakh, cyrillic = kazakh_counts(text)
    return kazakh >= KK_MIN_WORDS and cyrillic > 0 and kazakh / cyrillic >= KK_MIN_SHARE


# ---- text units and words ----

def units_of(item):
    """The text units of an item (a worker block or a route item), in order, as `(unit, text)`."""
    return granite_child.units_of(item)


def ocr_texts(items):
    """The texts of the OCR items of a page or picture, in item order (paragraphs, lists, cells of tables)."""
    texts = []
    for item in items:
        if item.get("kind") == "table":
            texts.extend(cell["text"] for row in item.get("rows") or [] for cell in row
                         if isinstance(cell, dict) and isinstance(cell.get("text"), str))
        elif isinstance(item.get("text"), str):
            texts.append(item["text"])
    return texts


def ocr_words(items):
    return [word for text in ocr_texts(items) for word in WORD.findall(unicodedata.normalize("NFC", text))]


def skeleton(word):
    return unicodedata.normalize("NFC", word).casefold().replace("ё", "е").translate(LOOKALIKES)


def disagreements(granite_words, ocr_word_list):
    """Part 5 point 3: `{index of a Granite word: the OCR's words of its span}` for each replaced span of at most
    three words on each side, unless the two sides are equal once their skeletons are joined without spaces."""
    left = [skeleton(word) for word in granite_words]
    right = [skeleton(word) for word in ocr_word_list]
    found = {}
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if op == "replace" and i2 - i1 <= 3 and j2 - j1 <= 3:
            if "".join(left[i1:i2]) == "".join(right[j1:j2]):
                continue
            for index in range(i1, i2):
                found[index] = ocr_word_list[j1:j2]
    return found


# ---- the call ----

class GraniteFailure(Exception):
    """A call that gave no valid reply. `cls` is the worker's failure class for the log (`class=`, part 7);
    `started` is False when the call was never made (a check before it failed), which gives its pages `not_started`."""

    def __init__(self, reason, cls="-", started=True):
        self.reason = reason
        self.cls = cls
        self.started = started
        super().__init__(reason)


def budget_seconds(deadline):
    """Part 3 step 3: `min(MEMORY_OS_DOCLING_TIMEOUT_SECONDS, deadline - now - 20)`."""
    limit = docling_route.timeout_seconds()
    if deadline is None:
        return limit
    return min(limit, deadline - monotonic() - GRANITE_DEADLINE_MARGIN)


def _no_constant(name):
    raise ValueError(name)   # NaN, Infinity: not JSON


def _count(value):
    """A non-negative integer the worker reported (a bool is not one)."""
    if type(value) is not int or value < 0:
        raise GraniteFailure("granite_reply_invalid")
    return value


def _finite(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise GraniteFailure("granite_reply_invalid")
    return float(value)


def call_worker(state, pages, budget):
    """One worker call for all candidates of a file. `pages` is `[(key, sha256, png bytes)]`. Returns the reply."""
    # Before every call (part 4): the sandbox, and the interpreter as an absolute path to an executable file.
    python = state.python
    if (not Path(SANDBOX).is_file() or not isinstance(python, str) or not os.path.isabs(python)
            or not os.path.isfile(python) or not os.access(python, os.X_OK)):
        raise GraniteFailure("granite_runtime_unavailable", started=False)
    child = Path(__file__).with_name("granite_child.py")
    command = [SANDBOX, "-p", NO_NETWORK, state.python, "-I", "-B", str(child)]
    work = None
    try:
        # The worker's temporary folder (mode 700) is under the instance's `docling/` folder, where the module keeps
        # its workers' temporary files; the host removes it below. The worker reads its path from the request.
        work = tempfile.mkdtemp(prefix="granite-", dir=docling_route.directory())
        request = json.dumps({"budget_seconds": budget, "work": work, "pages": [
            {"key": key, "sha256": digest, "png": base64.b64encode(data).decode("ascii")} for key, digest, data in pages
        ]}, separators=(",", ":")).encode()
        with tempfile.TemporaryFile() as output:
            # Its own process group, so that a timeout reaches the sandbox, the interpreter and anything they started.
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.PIPE,
                                       env=worker_env(state.weights),
                                       start_new_session=True)
            try:
                _, stderr = process.communicate(input=request, timeout=budget + GRANITE_KILL_GRACE)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except OSError:
                    process.kill()
                process.communicate()
                raise
            except BaseException:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except OSError:
                    pass
                raise
            if process.returncode:
                reasons = re.findall(rb"(?m)^granite-child:([A-Za-z][A-Za-z0-9_-]{0,63})\s*$", stderr)
                if reasons:
                    reason = reasons[-1].decode("ascii")
                    if reason in CHILD_REASONS:
                        raise GraniteFailure(CHILD_REASONS[reason])
                    cls = CHILD_CLASSES.get(reason) or ("worker_" + reason.removeprefix("worker-"))[:30]
                    raise GraniteFailure("granite_worker_failed", re.sub(r"[^A-Za-z0-9_]", "_", cls))
                if process.returncode == 71 and b"execvp" in stderr:   # sandbox-exec could not run the interpreter
                    raise GraniteFailure("granite_runtime_unavailable")
                if b"sandbox_apply:" in stderr or b"ModuleNotFoundError" in stderr:
                    raise GraniteFailure("granite_runtime_unavailable")
                raise GraniteFailure("granite_worker_failed", "worker_exit")
            if output.tell() > granite_child.OUTPUT_LIMIT:
                raise GraniteFailure("granite_reply_invalid")
            output.seek(0)
            reply = json.load(output, parse_constant=_no_constant)
    except subprocess.TimeoutExpired:
        raise GraniteFailure("granite_worker_timeout") from None
    except OSError:
        raise GraniteFailure("granite_worker_failed", "os_error") from None
    except (UnicodeError, ValueError, RecursionError):
        raise GraniteFailure("granite_reply_invalid") from None
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)
    return reply


def check_reply(reply, sent):
    """The shape of the reply and its binding to what was sent."""
    if (not isinstance(reply, dict) or not isinstance(reply.get("pages"), list)
            or reply.get("manifest_sha256") != granite_child.MANIFEST_SHA256
            or not isinstance(reply.get("versions"), dict) or len(reply["pages"]) != len(sent)):
        raise GraniteFailure("granite_reply_invalid")
    for row, (key, digest, _) in zip(reply["pages"], sent):
        if not isinstance(row, dict) or row.get("key") != key:
            raise GraniteFailure("granite_reply_invalid")
        if row.get("sha256") != digest:
            raise GraniteFailure("granite_binding_invalid")
        if (row.get("outcome") not in OUTCOMES or not isinstance(row.get("items"), list)
                or not isinstance(row.get("words"), list)):
            raise GraniteFailure("granite_reply_invalid")
        for name in ("tokens", "scaled", "duration_ms"):
            _count(row.get(name, 0))
        for name in ("aligned", "unaligned"):
            if row.get(name) is not None:
                _count(row[name])
        for word in row["words"]:
            if not isinstance(word, dict):
                raise GraniteFailure("granite_reply_invalid")
            _finite(word.get("p"))
        if not isinstance(row.get("unaligned_words", []), list) or any(
                not isinstance(word, dict) for word in row.get("unaligned_words", [])):
            raise GraniteFailure("granite_reply_invalid")
        if "class" in row and (not isinstance(row["class"], str) or not CLASS.fullmatch(row["class"])):
            raise GraniteFailure("granite_reply_invalid")
    if reply.get("peak_mib") is not None:
        _finite(reply["peak_mib"])


# ---- the reading of one page or picture ----

@dataclass
class Candidate:
    """A scanned page or a picture that may go to Granite. Everything the host knows about it before the reading."""
    key: str                 # the worker's key, such as "p3"
    unit: str                # the log's key: "page" or "picture"
    ordinal: int
    png: bytes               # the PNG the Docling worker read
    size: tuple              # the dimensions its header must give
    ocr_items: list          # the OCR items of the page or picture, before DEC-086's drop
    prefix: str              # "granite:3:" or "picture-1/granite/"
    locate: object           # box on the 512 grid -> the item's location (raises ValueError for a bad box)
    note_location: dict      # the location of the label and the list
    subject: str             # "page 3" or "picture 1", for the label


@dataclass
class PageReading:
    outcome: str
    ordinal: int
    items: list = field(default_factory=list)       # the label, the Granite items, the list of uncertain words
    ids: list = field(default_factory=list)         # the ids of the Granite items, in order
    record: dict = field(default_factory=dict)
    tokens: int = 0
    uncertain: int = 0
    disagreed: int = 0
    dropped: int = 0
    scaled: int = 0
    duration_ms: int = 0
    unaligned: int = 0
    cls: str = "-"


def _bad(reason="invalid"):
    raise ValueError(reason)


def _normal_box(box):
    """A box on the grid, inside it, with a positive width and height; `ValueError` when it is not a box."""
    if (not isinstance(box, list) or len(box) != 4
            or any(type(v) not in (int, float) or v != v or abs(v) == float("inf") for v in box)):
        _bad()
    left, top, right, bottom = (float(v) for v in box)
    grid = granite_child.GRID
    if min(left, top, right, bottom) < -0.01 or max(left, top, right, bottom) > grid + 0.01:
        _bad()
    left, top, right, bottom = (min(max(v, 0.0), float(grid)) for v in (left, top, right, bottom))
    if right <= left:
        left, right = (left - 1, right) if right >= grid else (left, right + 1)
    if bottom <= top:
        top, bottom = (top - 1, bottom) if bottom >= grid else (top, bottom + 1)
    return [max(left, 0.0), max(top, 0.0), right, bottom]


def _reserved(text):
    from . import docling_comparison as common

    return bool(common.MARKER.search(text) or common.TEXT_MARKER.search(text) or "mdfy-v3-0-" in text)


def validate_blocks(blocks):
    """Part 3 step 7, on the worker's blocks: `ValueError` for any defect."""
    if not blocks or len(blocks) > PAGE_ITEM_LIMIT:
        _bad()
    total, numbers = 0, set()
    for block in blocks:
        if not isinstance(block, dict) or block.get("kind") not in ITEM_KINDS or type(block.get("n")) is not int:
            _bad()
        if block["n"] in numbers:
            _bad()
        numbers.add(block["n"])
        block["box"] = _normal_box(block.get("box"))
        kind = block["kind"]
        if kind == "table":
            rows = block.get("rows")
            if not isinstance(rows, list) or not rows or any(not isinstance(row, list) or not row for row in rows):
                _bad()
            for row in rows:
                for cell in row:
                    if not isinstance(cell, dict) or not isinstance(cell.get("text"), str):
                        _bad()
                    for key in ("rowspan", "colspan"):
                        if type(cell.get(key, 1)) is not int or not 1 <= cell.get(key, 1) <= 16384:
                            _bad()
                    total += len(cell["text"])
                    if _reserved(cell["text"]):
                        _bad()
            if not any(cell["text"].strip() for row in rows for cell in row):
                _bad()
        else:
            text = block.get("text")
            if not isinstance(text, str) or not text.strip():
                _bad()
            total += len(text)
            if _reserved(text):
                _bad()
            if kind == "heading" and (type(block.get("level")) is not int or not 1 <= block["level"] <= 6):
                _bad()
            if kind == "list":
                members = block.get("members")
                if (not isinstance(members, list) or not members
                        or len(members) != len(text.split("\n"))):
                    _bad()
                for member in members:
                    if (not isinstance(member, dict) or not isinstance(member.get("id"), str)
                            or not isinstance(member.get("marker"), str) or type(member.get("ordered")) is not bool):
                        _bad()
                    member["box"] = _normal_box(member.get("box"))
        if "caption_for" in block and block["caption_for"] not in {b.get("n") for b in blocks}:
            _bad()
    if total > PAGE_TEXT_LIMIT:
        _bad()


def _word_places(blocks):
    """The words of the blocks in order: `[(item, unit, ordinal, word)]`."""
    return [(block["n"], unit, ordinal, word) for block in blocks for unit, text in units_of(block)
            for ordinal, word in granite_child.words_of(text)]


def _drop_words(blocks, low):
    """Part 5 point 4: take the words in `low` (a set of `(item, unit, ordinal)`) out of the blocks.

    Returns the blocks left and the number of words taken. Ids and members are not renumbered."""
    dropped = 0

    def strip(text, ordinals):
        """Take the words out; only the whitespace left where a word stood is collapsed."""
        nonlocal dropped
        pieces, last = [], 0
        for index, found in enumerate(WORD.finditer(text)):
            if index in ordinals:
                pieces.append(text[last:found.start()])
                last = found.end()
                dropped += 1
        pieces.append(text[last:])
        out = pieces[0]
        for piece in pieces[1:]:
            body = piece.lstrip(" \t")
            lead = piece[:len(piece) - len(body)]
            left = out.rstrip(" \t")
            if not left or left.endswith("\n"):
                out = out + body           # the word led its line: its indentation stays, the space after it goes
            elif not body or body.startswith("\n"):
                out = left + body          # the word ended its line: the space before it goes
            else:
                out = left + " " + body    # a word between two words: one space where it stood
        return out

    ordinals_of = {}
    for item, unit, ordinal in low:
        ordinals_of.setdefault((item, unit), set()).add(ordinal)
    kept = []
    for block in blocks:
        n, kind = block["n"], block["kind"]
        if kind == "table":
            rows = []
            for r, row in enumerate(block["rows"]):
                touched, cells = False, []
                for j, cell in enumerate(row):
                    ordinals = ordinals_of.get((n, f"c{r}.{j}"))
                    if ordinals:
                        touched = True
                        text = strip(cell["text"], ordinals)
                        cell = dict(cell, text=text if WORD.search(text) else "")
                    cells.append(cell)
                if touched and not any(cell["text"].strip() for cell in cells):
                    continue
                rows.append(cells)
            if rows:
                kept.append(dict(block, rows=rows))
        elif kind == "list":
            lines, members = block["text"].split("\n"), []
            texts = []
            for i, (line, member) in enumerate(zip(lines, block["members"])):
                ordinals = ordinals_of.get((n, f"m{i}"))
                if ordinals:
                    line = strip(line, ordinals)
                    if not WORD.search(line):
                        continue
                texts.append(line)
                members.append(member)
            if texts:
                kept.append(dict(block, text="\n".join(texts), members=members))
        else:
            ordinals = ordinals_of.get((n, "t"))
            if ordinals:
                text = strip(block["text"], ordinals)
                if not WORD.search(text):
                    continue
                block = dict(block, text=text)
            kept.append(block)
    numbers = {block["n"] for block in kept}
    kept = [block for block in kept if block.get("caption_for") is None or block["caption_for"] in numbers]
    return kept, dropped


def _supplement(candidate, kind, text):
    location = dict(candidate.note_location) | {"origin": "generated", "granite_note": kind}
    return {"id": f"{candidate.prefix}{kind}", "kind": "paragraph" if kind == "label" else "list", "text": text,
            "location": location, "supplement": True}


LABEL = ("The text below was read from the scan of {subject} by a local model (Granite Docling V2), not by OCR. "
         "Words the model is unsure of are listed after it, with the OCR's word beside it where the two disagree.")


def _entry_text(word, probability, alternative):
    notes = []
    if alternative:
        notes.append("OCR: " + " ".join(alternative))
    if probability is not None and probability < GRANITE_THRESHOLD:
        notes.append(f"low confidence {probability:.2f}")
    return word + (" (" + "; ".join(notes) + ")" if notes else "")


def build_reading(candidate, row):
    """Turn one worker page into a `PageReading`, applying validation, the drop rule and the guard."""
    reading = PageReading(row["outcome"], candidate.ordinal, tokens=int(row.get("tokens") or 0),
                          scaled=int(row.get("scaled") or 0), duration_ms=int(row.get("duration_ms") or 0),
                          unaligned=int(row.get("unaligned") or 0))
    if row["outcome"] == "invalid" and isinstance(row.get("class"), str):
        reading.cls = row["class"]
    reading.record = {"outcome": row["outcome"], "tokens": reading.tokens, "scaled": reading.scaled,
                      "duration_ms": reading.duration_ms, "aligned": row.get("aligned"),
                      "unaligned": row.get("unaligned")} | ({"class": reading.cls} if reading.cls != "-" else {})
    if row["outcome"] != "read":
        return reading
    blocks = row["items"]
    try:
        validate_blocks(blocks)
        probability = {}
        places = {(w.get("item"), w.get("unit"), w.get("ord")): w for w in row["words"] if isinstance(w, dict)}
        sequence = _word_places(blocks)
        known = {(item, unit, ordinal): word for item, unit, ordinal, word in sequence}
        for place, found in places.items():
            if known.get(place) != found.get("word") or type(found.get("p")) not in (int, float):
                _bad()
            probability[place] = float(found["p"])
        unplaced = set()
        for found in row.get("unaligned_words") or []:
            place = (found.get("item"), found.get("unit"), found.get("ord"))
            if known.get(place) != found.get("word") or place in probability:
                _bad()
            unplaced.add(place)
        witnessed = bool(ocr_words(candidate.ocr_items))
        low = {place for place, value in probability.items() if value < GRANITE_THRESHOLD}
        if not witnessed:
            blocks, reading.dropped = _drop_words(blocks, low | unplaced)
            if not any(units_of(block) and any(text.strip() for _, text in units_of(block)) for block in blocks):
                reading.outcome = "empty"
                reading.record |= {"outcome": "empty", "dropped": reading.dropped}
                return reading
            sequence = _word_places(blocks)
        uncertain = {}
        if witnessed:
            found = disagreements([word for *_, word in sequence], ocr_words(candidate.ocr_items))
            reading.disagreed = len(found)
            for index, alternative in found.items():
                uncertain[sequence[index][:3]] = alternative
            for place in low:
                uncertain.setdefault(place, [])
        # The route's items.
        items = []
        for block in blocks:
            n = block["n"]
            location = candidate.locate(block["box"])
            if not isinstance(location, dict):
                _bad()
            item = {"id": f"{candidate.prefix}{n}", "kind": block["kind"], "location": dict(location)}
            if block["kind"] == "table":
                item["rows"] = block["rows"]
            else:
                item["text"] = block["text"]
            if block["kind"] == "heading":
                item["level"] = block["level"]
            if block["kind"] == "list":
                item["location"]["members"] = [
                    dict(candidate.locate(member["box"])) | {"id": f"{candidate.prefix}{member['id']}",
                                                             "marker": member["marker"], "ordered": member["ordered"]}
                    for member in block["members"]]
            if "caption_for" in block:
                item["kind"] = "paragraph"
                item["location"]["caption_for"] = f"{candidate.prefix}{block['caption_for']}"
            items.append(item)
        order = {place[:3]: index for index, place in enumerate(sequence)}
        entries = sorted(((order[place], place) for place in uncertain if place in order), key=lambda pair: pair[0])
        lines, listed = [], []
        for _, place in entries[:UNCERTAIN_LIMIT]:
            word = known[place]
            lines.append(_entry_text(word, probability.get(place), uncertain[place]))
            listed.append({"item": place[0], "unit": place[1], "ord": place[2], "word": word,
                           "p": probability.get(place), "ocr": uncertain[place]})
        if len(entries) > UNCERTAIN_LIMIT:
            lines.append(f"and {len(entries) - UNCERTAIN_LIMIT} more")
        reading.uncertain = len(entries)
        label = _supplement(candidate, "label", LABEL.format(subject=candidate.subject))
        extra = [_supplement(candidate, "uncertain", "\n".join(lines))] if lines else []
        if any(_reserved(entry["text"]) for entry in (label, *extra)):
            _bad()
        reading.items = [label, *items, *extra]
        reading.ids = [item["id"] for item in items]
        reading.record |= {"items": len(items), "uncertain": listed, "uncertain_total": len(entries),
                           "disagreed": reading.disagreed, "dropped": reading.dropped, "witnessed": witnessed}
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        reading.outcome = "invalid"
        reading.items, reading.ids, reading.dropped, reading.disagreed, reading.uncertain = [], [], 0, 0, 0
        reading.record = {"outcome": "invalid", "tokens": reading.tokens, "scaled": reading.scaled,
                          "duration_ms": reading.duration_ms}
    return reading


def check_png(candidate):
    data = candidate.png
    return granite_child.png_size(data) == tuple(candidate.size) and len(data) <= ASSET_LIMIT


# ---- one file's reading ----

class ReadResult:
    """What one file's Granite step found. `pages` has every candidate the host judged, by key."""

    def __init__(self, kind, state, digest):
        self.kind = kind
        self.state = state
        self.digest = digest
        self.pages = {}
        self.by_ordinal = {}
        self.kept_ocr = 0
        self.outcome = "done"
        self.reason = "-"
        self.cls = "-"
        self.duration_ms = 0
        self.peak_mib = 0
        self.manifest = None
        self.versions = None
        self.finished = False
        self.worked = False   # a `GRANITE_READ_FINISHED` line is due (a file with candidates)

    def read(self):
        """`{ordinal: PageReading}` of the pages Granite read."""
        return {reading.ordinal: reading for reading in self.pages.values() if reading.outcome == "read"}

    @property
    def count(self):
        return len(self.read())

    def receipt(self, key):
        """The receipt's `granite` section; `key` is `pages` (office) or `pictures` (image)."""
        return {"model": GRANITE_MODEL, "route": GRANITE_ROUTE, "threshold": GRANITE_THRESHOLD,
                "manifest_sha256": self.manifest, "versions": self.versions, "outcome": self.outcome,
                "reason": self.reason, "kept_ocr": self.kept_ocr,
                key: {str(reading.ordinal): reading.record for reading in self.pages.values()}}

    def fail(self, reason):
        """The reading could not be used after all (a render that raised): every page goes back to OCR."""
        self.outcome, self.reason = "failed", reason
        for reading in self.pages.values():
            if reading.outcome == "read":
                reading.outcome = "invalid"
                reading.record["outcome"] = "invalid"
                reading.items, reading.ids = [], []

    def finish(self, trace):
        """The one `GRANITE_READ_FINISHED` line of the file (when it had candidates), and the off switch."""
        if self.finished:
            return
        self.finished = True
        if self.worked:
            trace(8, "GRANITE_READ_FINISHED", outcome=self.outcome, count=self.count, granite_reason=self.reason,
                  **{"class": self.cls}, duration_ms=self.duration_ms, peak_mib=self.peak_mib)
        if self.reason in OFF_REASONS:
            turn_off(trace)


def _outcome_of(reason):
    if reason in {"granite_worker_timeout", "granite_no_time"}:
        return "timeout"
    return "unavailable" if reason in OFF_REASONS else "failed"


def _placeholder(result, candidate, outcome, trace):
    """A candidate page the worker did not read: it keeps its OCR, and its one line says why (part 3, A29)."""
    reading = PageReading(outcome, candidate.ordinal, record={"outcome": outcome})
    result.pages[candidate.key] = reading
    _page_line(trace, candidate, reading)


def read(kind, digest, candidates, admitted, deadline, trace):
    """Part 3: the Kazakh rule, the file's time, calls of at most 64 pages, and the judged pages.

    `admitted` counts the scans or pictures that the admission step let through (the line `GRANITE_READ_STARTED` is
    written for any file with at least one). Returns None while Granite is off. The caller writes
    `DOCLING_SCAN_OCR_DROPPED`, then calls `finish` on the result."""
    state = active()
    if state is None or not admitted:
        return None
    result = ReadResult(kind, state, digest)
    send = []
    for candidate in candidates:
        if not GRANITE_KAZAKH and is_kazakh_bearing(" ".join(ocr_texts(candidate.ocr_items))):
            result.kept_ocr += 1
        else:
            send.append(candidate)
    # The file's time is fixed once: file end = now + min(setting, deadline - now - 20 s).
    budget = budget_seconds(deadline)
    file_end = monotonic() + budget
    trace(8, "GRANITE_READ_STARTED", kind=kind, pages=len(send), kept_ocr=result.kept_ocr,
          budget_ms=int(max(0, budget) * 1000))
    if not send:
        return result
    result.worked = True
    chunks = [send[at:at + GRANITE_PAGE_LIMIT] for at in range(0, len(send), GRANITE_PAGE_LIMIT)]
    calls = 0
    for position, chunk in enumerate(chunks):
        rest = [candidate for later in chunks[position:] for candidate in later]
        try:
            if calls == 0 and digest in state.fault_digests:
                trace(10, "FAULT_FIRED", step="granite", mode="raise")
                raise GraniteFailure("granite_metal_unavailable", started=False)
            left = file_end - monotonic()
            if left < GRANITE_PAGE_MIN:
                if calls == 0:
                    raise GraniteFailure("granite_no_time", started=False)
                for candidate in rest:
                    _placeholder(result, candidate, "not_started", trace)
                break
            sendable, total = [], 0
            for candidate in chunk:
                total += len(candidate.png)
                if check_png(candidate) and total <= ASSET_LIMIT:
                    sendable.append(candidate)
                else:
                    reading = PageReading("invalid", candidate.ordinal, record={"outcome": "invalid", "reason": "png"})
                    result.pages[candidate.key] = reading
                    _page_line(trace, candidate, reading)
            if not sendable:
                continue
            calls += 1
            by_key = {candidate.key: candidate for candidate in sendable}
            sent = [(c.key, hashlib.sha256(c.png).hexdigest(), c.png) for c in sendable]
            began = monotonic()
            try:
                reply = call_worker(state, sent, left)
                check_reply(reply, sent)
                peak = int(_finite(reply.get("peak_mib") or 0))
            finally:
                result.duration_ms += int((monotonic() - began) * 1000)
            result.manifest, result.versions = reply["manifest_sha256"], reply["versions"]
            result.peak_mib = max(result.peak_mib, peak)
            # Every reading of the call is built before any is kept or logged: a reply that breaks half-way leaves
            # all the call's pages `failed` with their OCR.
            built = [(by_key[row["key"]], build_reading(by_key[row["key"]], row)) for row in reply["pages"]]
            ran_out = False
            for candidate, reading in built:
                result.pages[candidate.key] = reading
                _page_line(trace, candidate, reading)
                ran_out = ran_out or reading.outcome == "not_started"
            if ran_out:   # the call ran out of its budget: it ends the file's calls
                for candidate in [c for later in chunks[position + 1:] for c in later]:
                    _placeholder(result, candidate, "not_started", trace)
                break
        except GraniteFailure as failure:
            result.outcome, result.reason, result.cls = _outcome_of(failure.reason), failure.reason, failure.cls
            _fail_pages(result, chunk, rest, failure, trace)
            break
        except Exception:  # noqa: BLE001 - a reply the checks did not foresee is an invalid reply, never a failed file
            failure = GraniteFailure("granite_reply_invalid")
            result.outcome, result.reason = _outcome_of(failure.reason), failure.reason
            _fail_pages(result, chunk, rest, failure, trace)
            break
    return result


def _fail_pages(result, chunk, rest, failure, trace):
    """The pages of a call that gave no valid reply, and of every call after it (part 3, the outcome table)."""
    if failure.started:
        page_outcome = "timeout" if failure.reason == "granite_worker_timeout" else "failed"
    else:
        page_outcome = "not_started"
    in_call = {candidate.key for candidate in chunk}
    for candidate in rest:
        if candidate.key in result.pages:
            continue
        _placeholder(result, candidate, page_outcome if candidate.key in in_call else "not_started", trace)


def _page_line(trace, candidate, reading):
    trace(7, "GRANITE_PAGE_READ", **{candidate.unit: candidate.ordinal}, outcome=reading.outcome,
          items=len(reading.ids), tokens=reading.tokens, uncertain=reading.uncertain, disagreed=reading.disagreed,
          dropped=reading.dropped, unaligned=reading.unaligned, scaled=reading.scaled, **{"class": reading.cls},
          duration_ms=reading.duration_ms)


# ---- the PDF's admission (part 3 steps 1 and 5) ----

def pdf_scans(items, admission, digest, deadline, trace):
    """The Granite step of a PDF, after the page model's readings: `ReadResult` or None while Granite is off.

    Admitted: the full-page scans whose picture slot did not end `read`. The result is empty when no scan was
    admitted; `result.read()` is what `keep_one_reading` takes."""
    state = active()
    if state is None:
        return None
    outcomes = {slot["picture"]: slot.get("outcome") for slot in admission.pictures}
    admitted, candidates = 0, []
    for scan in items:
        if scan["kind"] != "picture" or not str(scan["id"]).startswith("full-page-scan:"):
            continue
        place = scan["location"]
        if outcomes.get(place.get("picture")) == "read":
            continue
        admitted += 1
        page = place["page"]
        try:
            png = base64.b64decode(scan["image"], validate=True)
        except (KeyError, TypeError, ValueError):
            continue
        width, height = place["page_width"], place["page_height"]
        ocr = [item for item in items if item["kind"] != "picture" and item["location"].get("page") == page]
        candidates.append(Candidate(
            key=f"p{page}", unit="page", ordinal=page, png=png,
            size=(math.ceil(width * 2), math.ceil(height * 2)), ocr_items=ocr, prefix=f"granite:{page}:",
            locate=_pdf_locator(page, width, height), note_location={"page": page, "page_width": width,
                                                                    "page_height": height},
            subject=f"page {page}"))
    if not admitted:
        return ReadResult("pdf", state, digest)
    return read("pdf", digest, candidates, admitted, deadline, trace)


def _pdf_locator(page, width, height):
    grid = granite_child.GRID

    def locate(box):
        left, top, right, bottom = box
        return {"page": page, "page_width": width, "page_height": height,
                "bbox": {"l": left * width / grid, "t": top * height / grid, "r": right * width / grid,
                         "b": bottom * height / grid, "coord_origin": "TOPLEFT"}, "origin": "granite"}
    return locate


def rewrite_proposals(proposals, replaced, local, page_of):
    """Part 3 step 8: in each proposal a left-out OCR id of a Granite-read page becomes the page's Granite ids, once.

    A page that no proposal named gets one proposal of its Granite ids in page order, before the first proposal
    that names an item of a later page. `page_of` maps an id to its page (the OCR items' and the Granite ones)."""
    rewritten, named = [], set()
    for chunk in proposals:
        row = []
        for ref in chunk:
            target = replaced.get(ref, ref)
            if isinstance(target, list):
                named.add(page_of.get(ref))
                row.extend(target)
            else:
                row.append(target)
        rewritten.append(list(dict.fromkeys(row)))
    for page in sorted(local):
        if page in named or not local[page].ids:
            continue
        position = len(rewritten)
        for index, chunk in enumerate(rewritten):
            if any(page_of.get(ref, 0) > page for ref in chunk):
                position = index
                break
        rewritten.insert(position, list(local[page].ids))
    return rewritten
