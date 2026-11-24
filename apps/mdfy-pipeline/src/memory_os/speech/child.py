"""Child entry points. Native tool output never leaves the isolated boundary."""

import json
import os
import signal
import subprocess
import sys
import threading
import time


def watch(parent):
    while os.getppid() == parent:
        time.sleep(.1)
    os.killpg(os.getpgrp(), signal.SIGKILL)


def split_native(segments, context, native, *, with_words=False):
    """Keep native words intact and use alignment to split long native passages."""
    eot = native.whisper_token_eot(context)
    groups = []
    for i, segment in enumerate(segments):
        words = []
        for j in range(native.whisper_full_n_tokens(context, i)):
            token = native.whisper_full_get_token_data(context, i, j)
            if token.id >= eot:
                continue
            literal = native.whisper_token_to_bytes(context, token.id)
            if not literal:
                continue
            if not words or literal[:1].isspace():
                words.append([token.t_dtw, token.t_dtw, literal])
            else:
                words[-1][1] = token.t_dtw
                words[-1][2] += literal
        joined = b"".join(word[2] for word in words).decode("utf-8", errors="replace")
        # Keep the original native segment if word alignment is missing.
        if (not words or " ".join(joined.split()) != " ".join(segment.text.split())
                or any(a < 0 or b < a for a, b, _ in words)
                or any(b > c for (_, b, _), (c, _, _) in zip(words, words[1:]))):
            groups.append([segment.t0, segment.t1, segment.text, []])
            continue
        first = 0
        for j in range(1, len(words)):
            start = words[j][0]
            _, previous_end, previous = words[j - 1]
            pause = start - previous_end
            punctuation = previous.rstrip().endswith((b".", b"?", b"!", b";", b":"))
            comma = previous.rstrip().endswith(b",")
            elapsed = start - words[first][0]
            # Prefer punctuation and clear alignment gaps. Keep passages
            # readable even when the recognizer supplied no punctuation.
            if start > words[first][0] and (pause >= 85 or punctuation
                    or (comma and elapsed >= 150) or (elapsed >= 500 and pause >= 25)
                    or elapsed >= 650):
                groups.append(native_group(words[first:j], start))
                first = j
        groups.append(native_group(words[first:], max(segment.t1, words[-1][1] + 1)))
    for i in range(len(groups) - 1):
        if groups[i][0] >= groups[i + 1][0]:
            # Unusable alignment must never compromise native segment ordering.
            groups = [[s.t0, s.t1, s.text, []] for s in segments]
            break
        groups[i][1] = min(groups[i][1], groups[i + 1][0])
    return groups if with_words else [group[:3] for group in groups]


def native_group(words, end):
    text = b"".join(word[2] for word in words).decode("utf-8", errors="replace")
    return [words[0][0], end, text,
            [[start, literal.decode("utf-8", errors="replace")] for start, _, literal in words]]


def recognizer(fd, model_identity, gpu):
    # Use a saved protocol descriptor to separate private native diagnostics.
    with os.fdopen(os.dup(1), "wb") as out:
        os.dup2(2, 1)

        def reply(result):
            out.write(json.dumps(result, ensure_ascii=True, separators=(",", ":")).encode() + b"\n")
            out.flush()

        try:
            import numpy
            import _pywhispercpp as native
            from pywhispercpp.model import Model
            from .recognizer import identity

            if identity(os.fstat(fd)) != model_identity:
                raise OSError("weights identity")
            model = Model(f"/dev/fd/{fd}", n_threads=min(os.cpu_count() or 1, 8),
                          context_params={
                              "use_gpu": gpu, "flash_attn": False, "dtw_token_timestamps": True,
                              "dtw_aheads_preset": native.WHISPER_AHEADS_LARGE_V3_TURBO,
                          }, print_progress=False)
            if not model._ctx or identity(os.fstat(fd)) != model_identity:
                raise OSError("weights identity")
        except Exception:
            reply({"error": "model_load"})
            return 1
        reply({"ready": True})
        while count_line := sys.stdin.buffer.readline(16):
            count = int(count_line)
            if not 0 < count <= 30 * 16000 * 2 or count % 2:
                return 1
            pcm = sys.stdin.buffer.read(count)
            if len(pcm) != count:
                return 1
            pcm_array = numpy.frombuffer(pcm, dtype="<i2").astype(numpy.float32)
            del pcm
            pcm_array *= 1 / 32768
            try:
                segments = model.transcribe(
                    pcm_array, language="auto", translate=False,
                    print_progress=False, print_realtime=False,
                    print_timestamps=False, temperature_inc=0.0, no_context=True,
                )
                del pcm_array
                # Returned Whisper timestamps are integer centiseconds.
                reply(split_native(segments, model._ctx, native, with_words=True))
            except Exception:
                reply({"error": "native_call"})
                return 1
    return 0


def main():
    mode, parent, *args = sys.argv[1:]
    if int(parent):
        threading.Thread(target=watch, args=(int(parent),), daemon=True).start()
    if mode == "guard":
        return subprocess.call(args)
    if mode == "guard-fd":
        fd, *command = args
        return subprocess.call(command, pass_fds=(int(fd),))
    if mode == "recognize":
        fd, encoded_identity, gpu = args
        return recognizer(int(fd), json.loads(encoded_identity), gpu == "1")
    return 1


if __name__ == "__main__":
    sys.exit(main())
