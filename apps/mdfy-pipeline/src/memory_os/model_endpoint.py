"""SPEC-324, Amendment 1: does a model's endpoint answer? The one request both the pipeline's worker and the graph module make.

Standard library only: the graph module loads this file by its path, as it loads `container_runtime.py` and `model_config.py`.
One `GET <base_url>/models`, 3 seconds, no redirect followed, the body never read. Any status below 500 is an answer (a server that
asks for a key still answers). It sends no content and makes no model call.
"""
from __future__ import annotations

import http.client
import urllib.error
import urllib.request

TIMEOUT = 3
CODES = ("endpoint_timeout", "endpoint_error", "endpoint_unreachable")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


# `ProxyHandler({})`: the request goes to the address itself, never through the Mac's web proxy (the model's own call does not either).
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def _open(url, timeout):
    return _opener.open(url, timeout=timeout)


def check(base_url: str, opener=None) -> str | None:
    """None when the endpoint answers, else `endpoint_timeout`, `endpoint_error` (HTTP 500 and above) or `endpoint_unreachable`."""
    try:
        with (opener or _open)(base_url.rstrip("/") + "/models", timeout=TIMEOUT):
            return None
    except urllib.error.HTTPError as error:
        return "endpoint_error" if error.code >= 500 else None
    except urllib.error.URLError as error:
        return "endpoint_timeout" if isinstance(error.reason, TimeoutError) else "endpoint_unreachable"
    except TimeoutError:
        return "endpoint_timeout"
    except (OSError, http.client.HTTPException, ValueError):
        return "endpoint_unreachable"
