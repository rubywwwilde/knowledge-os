"""Canonical timed Markdown for locally recognized speech."""

from dataclasses import dataclass
from hashlib import sha256
from string import punctuation
import re

import yaml

from ..compact_wire import _literal
from ..notes import MAX_MARKDOWN_BYTES


MAX_SEGMENTS = 10_000
MAX_DURATION_MS = 2 * 60 * 60 * 1000
MAX_SOURCE_BYTES = 2 * 1024 * 1024 * 1024
CONTAINERS = frozenset({"ogg", "wav", "mp3", "mov", "aac", "flac", "matroska"})
APPENDIX = "<!-- mdfy-speech-timeline-v1\n"
DIGEST = re.compile(r"[0-9a-f]{64}")
UINT = r"(?:0|[1-9][0-9]*)"
ROW = re.compile(r's([1-9][0-9]*) ' + ' '.join([f'({UINT})'] * 4))
TEXT_ROW = re.compile(r'- <a id="speech-s([1-9][0-9]*)"></a>\[[0-9:.]+\]\(#speech-s[1-9][0-9]*\) (.+)')
ENTITIES = {f"&#{ord(char)};": char for char in punctuation + "·"}
ENTITY = re.compile(r"&#[0-9]{1,4};")


class SpeechWireError(ValueError):
    """Stable reason for transcript validation or rendering failure."""


@dataclass(frozen=True)
class Segment:
    start_ms: int
    end_ms: int
    text: str
    start_byte: int = 0
    end_byte: int = 0


def _hash(content):
    return sha256(content).hexdigest()


def canonical_text(text):
    if type(text) is not str or any((ord(c) < 32 and not c.isspace()) or
                                   c in "\x1c\x1d\x1e\x1f\x7f" for c in text):
        raise SpeechWireError("media_recognition_failed")
    normalized = " ".join(text.split())
    if not normalized:
        raise SpeechWireError("media_recognition_failed")
    return normalized


def clock_label(milliseconds):
    """The label of a transcript row, `H:MM:SS.mmm`; the header's cut seams use the same form."""
    seconds, ms = divmod(milliseconds, 1000)
    minutes, s = divmod(seconds, 60)
    h, m = divmod(minutes, 60)
    return f"{h}:{m:02}:{s:02}.{ms:03}"


LABEL = re.compile(r"(0|[1-9][0-9]*):([0-5][0-9]):([0-5][0-9])\.([0-9]{3})")
MAX_SEAM_CUTS = 4095


def _int(value, maximum=None):
    return type(value) is int and 0 <= value and (maximum is None or value <= maximum)


def _metadata(digest, size, meta):
    duration = meta["duration_ms"]
    stream = meta["audio_stream"]
    kind = meta["media_kind"]
    container = meta["container"]
    if (_int(size) and size > MAX_SOURCE_BYTES) or (_int(duration) and duration > MAX_DURATION_MS):
        raise SpeechWireError("media_limit")
    if (not isinstance(digest, str) or not DIGEST.fullmatch(digest) or not _int(size) or not size
            or not _int(duration) or not duration
            or not _int(stream, 2**31 - 1) or kind not in {"audio", "video"} or container not in CONTAINERS):
        raise SpeechWireError("media_timeline_invalid")
    default_type = {
        "ogg": f"{kind}/ogg", "wav": "audio/wav", "mp3": "audio/mpeg",
        "mov": f"{kind}/mp4", "aac": "audio/aac", "flac": "audio/flac", "matroska": f"{kind}/matroska",
    }[container]
    return {"kind": "media", "media_type": default_type, "sha256": digest, "size_bytes": size,
            "converter": "whisper", "media_kind": kind, "container": container, "audio_stream": stream,
            "duration_ms": duration, "speech_timeline_version": 1}


def _seam_cuts(meta, duration):
    """The header's `speech_seam_cuts` (SPEC-010 amendment 1): absent, or a list of canonical clock labels."""
    if "speech_seam_cuts" not in meta:
        return None
    labels = meta["speech_seam_cuts"]
    if type(labels) is not list or not 1 <= len(labels) <= MAX_SEAM_CUTS:
        raise SpeechWireError("media_timeline_invalid")
    previous = 1
    for label in labels:
        match = LABEL.fullmatch(label) if type(label) is str else None
        if not match:
            raise SpeechWireError("media_timeline_invalid")
        h, m, s, ms = (int(part) for part in match.groups())
        value = ((h * 60 + m) * 60 + s) * 1000 + ms
        if clock_label(value) != label or not previous <= value <= duration:
            raise SpeechWireError("media_timeline_invalid")
        previous = value
    return list(labels)


def _segment(value):
    if isinstance(value, Segment):
        return value.start_ms, value.end_ms, value.text
    if isinstance(value, dict):
        return value["start_ms"], value["end_ms"], value["text"]
    return value


def _geometry(segments, duration):
    cursor = 0
    previous = 0
    for number, candidate in enumerate(segments, 1):
        if number > MAX_SEGMENTS:
            raise SpeechWireError("media_limit")
        start, end, raw_text = _segment(candidate)
        if not _int(start) or not _int(end) or not previous <= start < end <= duration:
            raise SpeechWireError("media_timeline_invalid")
        text = canonical_text(raw_text)
        try:
            length = len(text.encode("utf-8"))
        except UnicodeEncodeError as error:
            raise SpeechWireError("media_recognition_failed") from error
        if cursor + length > MAX_MARKDOWN_BYTES:
            raise SpeechWireError("media_limit")
        yield Segment(start, end, text, cursor, cursor + length)
        cursor += length + 1
        previous = end


def _main_body(segments):
    contents = ["## Time Contents", ""]
    transcript = ["## Transcript", ""]
    previous = -1
    size = 0
    for n, segment in enumerate(segments, 1):
        bucket = segment.start_ms // 300_000
        anchor = f"speech-s{n}"
        if bucket != previous:
            contents.append(f"- [{clock_label(bucket * 300_000)}](#{anchor})")
            previous = bucket
        text = _literal(segment.text)
        size += len(text.encode("utf-8")) + 1
        if size > MAX_MARKDOWN_BYTES:
            raise SpeechWireError("media_limit")
        transcript.append(f'- <a id="{anchor}"></a>[{clock_label(segment.start_ms)}](#{anchor}) {text}')
    return "\n".join([*contents, "", *transcript, "", ""])


def _records(segments):
    return [f"s{n} {segment.start_ms} {segment.end_ms} {segment.start_byte} {segment.end_byte}\n"
            for n, segment in enumerate(segments, 1)]


def _serialize(header, base_body, records, guide="", bindings=(), enriched=None):
    """`enriched` (guide version 5 on) is the part of the header from `speech_guide_version` on: the base keys
    are dumped as before, byte for byte, and these follow as further lines of the same block mapping."""
    yaml_header = yaml.safe_dump(header, sort_keys=False, allow_unicode=True)
    if enriched is not None:
        from ..notes import dump_block, reset_quoted

        reset_quoted()
        yaml_header += dump_block(enriched)
    appendix = APPENDIX + "".join(records) + "".join(line.decode("utf-8") + "\n" for line in bindings) + "-->\n"
    markdown = f"---\n{yaml_header}---\n\n{guide}{base_body}{appendix}"
    if len(markdown.encode("utf-8")) > MAX_MARKDOWN_BYTES:
        raise SpeechWireError("media_limit" if not guide else "section_map_limit")
    return markdown


def build_base(digest, size, meta, segments):
    """Render the exact logical transcript and its immutable playback/byte geometry."""
    header = _metadata(digest, size, meta)
    timed = list(_geometry(segments, header["duration_ms"]))
    if not timed:
        raise SpeechWireError("no_speech")
    records = _records(timed)
    transcript = "\n".join(segment.text for segment in timed).encode("utf-8")
    timeline = "".join(records) + f'{header["duration_ms"]} {header["audio_stream"]}\n'
    header.update(transcript_sha256=_hash(transcript), timeline_sha256=_hash(timeline.encode("ascii")))
    if (cuts := _seam_cuts(meta, header["duration_ms"])) is not None:
        header["speech_seam_cuts"] = cuts
    return _serialize(header, _main_body(timed), records)


def read_rows(visible, lines):
    """Parse the transcript rows with their timeline lines into `(start_ms, end_ms, text)`."""
    rows = visible.split("## Transcript\n\n")[1].strip("\n").split("\n")
    candidates = []
    if not 1 <= len(lines) == len(rows) <= MAX_SEGMENTS:
        raise SpeechWireError("media_timeline_invalid")
    for number, (line, row) in enumerate(zip(lines, rows, strict=True), 1):
        record = ROW.fullmatch(line)
        display = TEXT_ROW.fullmatch(row)
        if (not record or not display or record[1] != str(number) or display[1] != str(number)
                or len(line.encode("utf-8")) > 96):
            raise SpeechWireError("media_timeline_invalid")
        text = ENTITY.sub(lambda match: ENTITIES.get(match[0], match[0]), display[2])
        candidates.append((int(record[2]), int(record[3]), text))
    return candidates


def timed_segments(candidates, duration_ms):
    """Validate `(start_ms, end_ms, text)` rows against the playback geometry."""
    return list(_geometry(candidates, duration_ms))


def read_base(markdown, *, expected_digest=None):
    """Reconstruct and byte-check a base note before using any material in it."""
    from ..notes import split_note

    header, body = split_note(markdown)
    if expected_digest is not None and header["sha256"] != expected_digest:
        raise SpeechWireError("media_timeline_invalid")
    visible, appendix = body.split(APPENDIX)
    if not appendix.endswith("-->\n"):
        raise SpeechWireError("media_timeline_invalid")
    candidates = read_rows(visible, appendix[:-4].splitlines())
    if build_base(header["sha256"], header["size_bytes"], header, candidates) != markdown:
        raise SpeechWireError("media_timeline_invalid")
    segments = timed_segments(candidates, header["duration_ms"])
    return header, visible, segments


def converted(markdown, digest):
    """The base note under a described recording's note: the text that the description's marks enclose, with the base's own header, taken
    only when it is the one the conversion left (`digest`). Its timeline is in the text, so nothing is recognized again."""
    if _hash(markdown.encode("utf-8")) == digest:
        return markdown
    from ..harness_note_reader import ReaderError, read_note
    try:
        read = read_note(markdown.encode("utf-8"))
        visible, appendix = read["source"].decode("utf-8").split(APPENDIX)
        header = read["header"]
        base = build_base(header["sha256"], header["size_bytes"], header, read_rows(visible, appendix.removesuffix("-->\n").splitlines()))
    except (ReaderError, ValueError, KeyError, IndexError) as error:
        raise SpeechWireError("media_timeline_invalid") from error
    if _hash(base.encode("utf-8")) != digest:
        raise SpeechWireError("media_timeline_invalid")
    return base


def eligible_ranges(markdown):
    """The byte ranges of the base's body that hold segment text, and the checked header.

    Each `## Transcript` row's text, the entity-escaped text after the row's anchor, its time link and the
    space that follows, and the line feed that ends the row, is eligible. The headings, anchors, time links, Time
    Contents and appendix are not. The base is read by `read_base` first, and each range is checked against that read's segments."""
    from ..notes import split_note

    header, _, segments = read_base(markdown)
    body = split_note(markdown)[1].encode("utf-8")
    start = body.find(b"## Transcript\n\n")
    if start < 0:
        raise SpeechWireError("media_timeline_invalid")
    ranges = []
    rows = body[start:].split(b"\n")
    offset = start
    lines = []
    for line in rows:
        lines.append((offset, line))
        offset += len(line) + 1
    for number, (at, line) in enumerate(lines[2:], 1):
        if not line:
            break
        match = TEXT_ROW.fullmatch(line.decode("utf-8"))
        if not match or int(match[1]) != number or number > len(segments):
            raise SpeechWireError("media_timeline_invalid")
        prefix = len(line.decode("utf-8")[:match.start(2)].encode("utf-8"))
        text = match[2]
        unescaped = ENTITY.sub(lambda m: ENTITIES.get(m[0], m[0]), text)
        if unescaped != segments[number - 1].text:
            raise SpeechWireError("media_timeline_invalid")
        end = at + prefix + len(text.encode("utf-8"))
        # The `\n` that ends the row is eligible too, so that the view keeps one row a line (amendment 10 corrected,
        # point 1). The next row's anchor and time link stay masked.
        ranges.append((at + prefix, end + 1 if body[end:end + 1] == b"\n" else end))
    if len(ranges) != len(segments):
        raise SpeechWireError("media_timeline_invalid")
    return header, ranges


