"""Align one approved full-page or frame transcription with its selected local reading."""

from array import array
import re


# Bound work independently of input and model limits. Larger disagreements stay as alternatives.
MAX_CELLS = 250_000
MAX_ROWS = 2_048
HORIZONTAL = re.compile(r"[ \t\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]+")


def _key(line):
    return HORIZONTAL.sub(" ", line).strip(" ")


def _lines(text):
    return [line for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if _key(line)]


def _adjacent(first, second):
    """Never join across a known layout boundary, a column change or a reversal."""
    if first["kind"] != "paragraph" or second["kind"] != "paragraph":
        return False
    a, b = first["location"], second["location"]
    if any(a.get(k) != b.get(k) for k in ("page", "picture", "column", "region", "cell")):
        return False
    x, y = a.get("bbox"), b.get("bbox")
    if not x or not y or x == y:
        return True
    if x.get("coord_origin") != y.get("coord_origin") or max(x["l"], y["l"]) >= min(x["r"], y["r"]):
        return False
    return x["t"] > y["t"] if x.get("coord_origin") == "BOTTOMLEFT" else x["t"] < y["t"]


def _pairs(left, right, local):
    """Each start has at most one primitive edge, ending at the first common
    line boundary. Longer identical blocks decompose into these same edges.
    Keep a rank only if all longest ordered alignments agree on its edge.
    """
    if left == right:
        if not any(key and (not key.isdecimal() or len(key) > 4) for key in left):
            return [], False
        return [(i, i, i+1, i+1) for i, key in enumerate(left) if key], False
    if not left or not right:
        return [], False
    if len(local) * len(right) > MAX_CELLS:
        return [], True
    # Count additional line comparisons against the same work budget. No
    # unbounded inventory of concatenations or character-level alignment.
    remaining = MAX_CELLS - len(local) * len(right)
    width = len(right) + 1
    prefix = [array("H", [0]) * width for _ in range(len(left) + 1)]
    edges = {}
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            rank = prefix[i][j] = max(prefix[i][j], prefix[i-1][j] if i else 0, prefix[i][j-1] if j else 0)
            if not a:
                continue
            x, y, u, v = i+1, j+1, a, b
            while u != v:
                if len(u) < len(v) and v.startswith(u + " "):
                    if x == len(left) or not left[x] or not _adjacent(local[x-1], local[x]):
                        break
                    u += " " + left[x]
                    x += 1
                elif len(v) < len(u) and u.startswith(v + " "):
                    if y == len(right):
                        break
                    v += " " + right[y]
                    y += 1
                else:
                    break
                remaining -= 1
                if remaining < 0:
                    return [], True
            else:
                if u.isdecimal() and len(u) <= 4 or not any(c.isalpha() for c in u) and x+y > i+j+2:
                    continue
                edges[i, j] = x, y
                prefix[x][y] = max(prefix[x][y], rank + 1)
    best = max(max(row) for row in prefix)
    suffix = [array("H", [0]) * width for _ in prefix]
    possible = {}
    for i in reversed(range(len(left))):
        for j in reversed(range(len(right))):
            score = max(suffix[i+1][j], suffix[i][j+1])
            if (i, j) in edges:
                x, y = edges[i, j]
                rank, length = prefix[i][j], 1 + suffix[x][y]
                if rank + length == best:
                    possible[rank] = None if rank in possible else (i, j, x, y)
                score = max(score, length)
            suffix[i][j] = score
    return [edge for _, edge in sorted(possible.items()) if edge is not None], False


def source_spans(rows, text, offset):
    """Range of each contributing local line in the escaped body, in UTF-8 bytes."""
    from ..markdown_escape import escape_block

    escaped, positions = escape_block(text, with_map=True)
    words = iter(re.finditer(r"[^\n" + HORIZONTAL.pattern[1:-2] + "]+", text))
    base = offset - len(escaped[:len(escaped)-len(escaped.lstrip())].encode())
    previous, result = 0, []
    for row in rows:
        start = last = next(words)
        for _ in range(_key(row["text"]).count(" ")):
            last = next(words)
        a, b = positions[start.start()], positions[last.end()]
        base += len(escaped[previous:a].encode())
        end = base + len(escaped[a:b].encode())
        result.append({"id": row["id"], "location": row["location"], "start_byte": base, "end_byte": end})
        base, previous = end, b
    return result


def remap(records, proposals):
    ids = {part["id"]: record["id"] for record in records
           for part in record["location"].get("source_spans", [])}
    if not ids:
        return proposals
    result = []
    for group in proposals:
        mapped = list(dict.fromkeys(ids.get(key, key) for key in group))
        if not result or result[-1] != mapped:
            result.append(mapped)
    return result


def _candidate(row):
    place = row["location"]
    # Preserve table cells, labels, structured blocks and independent embedded regions.
    return (row["kind"] in ("paragraph", "heading") and place.get("origin") not in ("generated", "layout")
            and not isinstance(place.get("picture"), str) and not place.get("table_text_for")
            and not place.get("regions") and not place.get("members") and not place.get("caption_for"))


def reconcile(items, text, where, prefix, reader, decisions):
    """Retain local identities and boxes. New scan-only items have frame/page scope only."""
    scan = _lines(text)
    count = sum(len(_lines(item.get("text", ""))) for item in items if _candidate(item))
    bounded = count + len(scan) <= MAX_ROWS and len(items) <= MAX_ROWS
    local, keys = [], []
    for row in items:
        lines = _lines(row.get("text", "")) if bounded and _candidate(row) else []
        if not lines or row["kind"] == "heading":
            # A heading is written on one line of the note, however many it is printed on: it pairs whole or not at all.
            local.append(row)
            keys.append(" ".join(map(_key, lines)) or None)
            continue
        for n, line in enumerate(lines):
            item = dict(row, text=line)
            if n:
                # Keep the original item as the chunk anchor. Continuations are
                # supplements in the same interval, each with its own rendered range.
                item.update(id=f"{prefix}/local-{len(local)}", supplement=True)
            local.append(item)
            keys.append(_key(line))
    right = [_key(line) for line in scan]
    if not bounded:
        scan = [text]
    pairs, limited = _pairs(keys, right, local) if bounded else ([], True)
    left_count = sum(len(_lines(row["text"])) for a, b, x, y in pairs for row in local[a:x])
    right_count = sum(y-b for a, b, x, y in pairs)
    conflicts = bool(count or any(item["kind"] == "table" for item in items))
    unmatched = count + len(right) - left_count - right_count
    uncertain = unmatched if conflicts or limited else 0
    decisions.append({"reader": reader, "local_lines": count, "scan_lines": len(right),
                      "paired": len(pairs), "paired_local": left_count, "paired_scan": right_count,
                      "retained": unmatched + len(pairs), "uncertain": uncertain, "alignment_limited": int(limited)})
    result = []

    def retain(row, origin, status):
        place = dict(row["location"], origin=origin, scan_match=status,
                     origins=[reader, "page_model"] if status == "paired" else [origin])
        if origin == "page_model":
            place["mode"] = "scan"
        result.append(dict(row, location=place))

    i = j = 0
    for a, b, x, y in [*pairs, (len(local), len(scan), 0, 0)]:
        for k in range(i, a):
            row = local[k]
            if _candidate(row) or row["kind"] == "table":
                retain(row, reader, "alternative" if uncertain else "single")
            else:
                result.append(row)
        for k in range(j, b):
            retain({"id": f"{prefix}/line-{k+1}", "kind": "paragraph", "location": where,
                    "text": scan[k], "supplement": True}, "page_model", "alternative" if uncertain else "single")
        if a < len(local):
            joined = dict(local[a], text="\n".join(scan[b:y]))
            if (x-a > 1 or y-b > 1) and joined["kind"] != "heading":
                # Keep the complete scan wording, including any protected quote.
                joined.update(location=where, contributors=local[a:x])
            retain(joined, "page_model", "paired")
        i, j = x, y
    if not uncertain:
        return result
    # Keep uncertainty visible even to a plain Markdown reader. The labels have
    # their own ranges and are explicitly excluded from the evidence projection.
    marked, prior = [], None
    for row in result:
        place = row["location"]
        current = place["origin"] if place.get("scan_match") == "alternative" else None
        if current and current != prior:
            name = {"page_model": "scan", "ocr": "OCR", "granite": "local model"}[current]
            marked.append({"id": f"{prefix}/alternative-{len(marked)}", "kind": "paragraph",
                           "text": f"Uncertain alignment ({name} reading)",
                           "location": dict(where, origin="generated"), "supplement": True})
        marked.append(row)
        prior = current
    return marked


def trace_single(trace, rows, key, number, local):
    count = sum(len(_lines(row.get("text", ""))) for row in rows if _candidate(row)
                and row["location"].get("origin") != "page_model")
    trace(8, "SCAN_RECONCILED", **{key: number}, reader="granite" if local else "ocr",
          local_lines=count, scan_lines=0, paired=0, paired_local=0, paired_scan=0, retained=count, uncertain=0, alignment_limited=0)
