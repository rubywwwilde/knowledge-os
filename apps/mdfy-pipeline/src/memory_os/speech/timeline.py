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
GUIDE_START = "<!--mdfy-speech-guide-->\n"
GUIDE_END = "<!--mdfy-speech-guide-end-->\n"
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


def _clock(milliseconds):
    seconds, ms = divmod(milliseconds, 1000)
    minutes, s = divmod(seconds, 60)
    h, m = divmod(minutes, 60)
    return f"{h}:{m:02}:{s:02}.{ms:03}"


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
            contents.append(f"- [{_clock(bucket * 300_000)}](#{anchor})")
            previous = bucket
        text = _literal(segment.text)
        size += len(text.encode("utf-8")) + 1
        if size > MAX_MARKDOWN_BYTES:
            raise SpeechWireError("media_limit")
        transcript.append(f'- <a id="{anchor}"></a>[{_clock(segment.start_ms)}](#{anchor}) {text}')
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


def build_enriched(header, visible, segments, fields, guide, bindings, guide_version=2):
    """Keep the canonical base body and timeline rows while appending semantic bindings."""
    if guide_version >= 5:
        return _serialize(header, visible, _records(segments), guide, bindings,
                          {"speech_guide_version": guide_version, **fields})
    return _serialize({**header, "speech_guide_version": guide_version, **fields},
                      visible, _records(segments), guide, bindings)
