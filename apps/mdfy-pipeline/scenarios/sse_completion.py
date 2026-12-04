"""Answer a streamed Chat Completions request from a stored JSON completion (SPEC-072).

Every text-role request now carries `"stream": true`. Recordings and scripted answers hold complete JSON
completions, so a provider tool strips the key before it hashes or forwards the body (a recording made before the
key existed still matches) and, when the request asked to stream, turns its JSON answer into an event stream here.
Standard library only.
"""
import json

PIECE = 256  # characters of content per delta


def strip_stream(raw):
    """(the request body without its `stream` key, whether it asked to stream). The bytes are those a
    request made before the key existed has: the key is the last one and is dropped textually when it can be."""
    tail = b', "stream": true}'
    if raw.endswith(tail):
        return raw[:-len(tail)] + b"}", True
    try:
        request = json.loads(raw)
    except ValueError:
        return raw, False
    if type(request) is not dict or "stream" not in request:
        return raw, False
    streamed = request.pop("stream") is True
    return json.dumps(request, ensure_ascii=False).encode(), streamed


def event(delta, finish=None):
    choice = {"index": 0, "delta": delta, "finish_reason": finish}
    return b"data: " + json.dumps({"choices": [choice]}, ensure_ascii=False).encode() + b"\n\n"


def stream_of(payload):
    """The event stream of one JSON completion: content deltas, then the finish reason and `[DONE]`; None when
    the payload is not a completion with a message."""
    try:
        choice = json.loads(payload)["choices"][0]
        message, finish = choice["message"], choice["finish_reason"]
        content, refusal = message.get("content") or "", message.get("refusal")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None
    events = [event({"role": "assistant"})]
    events += [event({"content": content[at:at + PIECE]}) for at in range(0, len(content), PIECE)]
    if refusal:
        events.append(event({"refusal": refusal}))
    events.append(event({}, finish))
    events.append(b"data: [DONE]\n\n")
    return b"".join(events)


def reply(streamed, status, payload):
    """(content type, body) to send: the stream of a 200 completion when the request asked for one, else as is."""
    if streamed and status == 200:
        body = stream_of(payload)
        if body is not None:
            return "text/event-stream", body
    return "application/json", payload
