"""Keep a real codec-delay clock distinct from estimated duration and genuine offsets."""
import json
from fractions import Fraction

import pytest
from memory_os.speech import probe_decode as media


def responses(monkeypatch, *results):
    replies = iter([(0,b"ffprobe version 9"),(0,b"ffmpeg version 9"),*results])
    monkeypatch.setattr(media,"capture",lambda *args, **_: next(replies))


def metadata(container, **fields):
    stream = dict(index=0, codec_type="audio", **fields)
    fmt = dict(format_name=container, duration="4.038820")
    if "start_time" in fields:
        fmt["start_time"] = fields["start_time"]
    return 0,json.dumps(dict(streams=[stream],format=fmt)).encode()


def test_raw_adts_clock_is_established_at_decoded_eof(monkeypatch):
    responses(monkeypatch,metadata("aac",codec_name="aac"))
    parsed=media.probe(None,("ffprobe","ffmpeg"),None)
    assert parsed.duration is None and parsed.origin==0


@pytest.mark.parametrize(("first_pts","expected"),[("-0.007000",0),("0.013000",Fraction(13,1000))])
def test_matroska_opus_requires_confirming_packet_before_correcting_origin(monkeypatch,first_pts,expected):
    track=metadata("matroska,webm",codec_name="opus",initial_padding=312,sample_rate="48000",
                   time_base="1/1000",start_time="0.013000")
    packet=dict(pts_time=first_pts,side_data_list=[dict(side_data_type="Skip Samples",skip_samples=312)])
    responses(monkeypatch,track,(0,json.dumps(dict(packets=[packet])).encode()))
    assert media.probe(None,("ffprobe","ffmpeg"),None).origin==expected


def test_stream_limit_diagnostic_with_zero_exit_before_json(monkeypatch):
    responses(monkeypatch,(0,b"Number of tracks exceeds max_streams (64)\n{}"))
    with pytest.raises(media.MediaFailure,match="^media_limit$"):
        media.probe(None,("ffprobe","ffmpeg"),None)
