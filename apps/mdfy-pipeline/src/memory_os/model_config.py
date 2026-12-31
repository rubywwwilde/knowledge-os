"""The one reader of `models.toml` and of the model variables (SPEC-064).

Standard library only and no import from the package, so that search can load this file by path. It turns the
environment and the file into one effective configuration (`Effective`), says why a configuration is not valid
(`Reason`, a closed set), judges egress and transcript consent at run time (`Policy`), resolves keys by reference
and renders the `config check` answer. It never logs or returns a key, a weights path or a base URL in anything it
renders, and a key file's path, a Keychain name or a key's variable only as the place where a missing key is waited
for (`waiting_keys`), never in the log.

A key that is not there is no fault of the file. It stops the jobs of its provider, which wait for it, and nothing
else; every other fault refuses the whole file.
"""

import hashlib
import json
import logging
import math
import os
import re
import stat
import subprocess
import tomllib
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

logger = logging.getLogger("memory_os.model_config")

HARNESS_JOBS = ("harness_generate", "harness_review")
JOBS = ("read_pages", "recognize_speech", "embed", "rerank", "extract_graph", "extract_graph_harness",
        *HARNESS_JOBS, "answer")
# Jobs of the earlier Enrich, retired by SPEC-099: a file may still declare them; their tables are skipped and named.
RETIRED_JOBS = ("enrich_text", "summarize_speech", "direct_summary", "route_question")   # `route_question`: the answer's router, retired by SPEC-326
# The variables of the retired jobs, by job: ignored and named at start (SPEC-099, B4). `MEMORY_OS_TEXT_*` is ignored
# with or without a file; the others are refused with a file (`VARIABLES_REPLACED_BY_FILE`) and ignored without one.
RETIRED_TEXT_VARIABLES = ("MEMORY_OS_TEXT_MODEL", "MEMORY_OS_TEXT_ENDPOINT")
RETIRED_FILELESS_VARIABLES = (
    ("summarize_speech", "MEMORY_OS_SPEECH_TEXT_MODEL"), ("summarize_speech", "MEMORY_OS_SPEECH_TEXT_ENDPOINT"),
    ("summarize_speech", "MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256"), ("summarize_speech", "MEMORY_OS_SPEECH_TEXT_AUTO"),
    ("direct_summary", "MEMORY_OS_DIRECT_TERRA_SUMMARY"))
RESERVED_JOBS = ()   # names the file may not declare yet (`job_not_built`); `extract_graph` was lifted by SPEC-069
SEARCH_MATERIAL = ("text", "transcripts", "queries")   # what a search job sends: every passage and every query
MATERIAL_OF = {"read_pages": "pages",
               "embed": SEARCH_MATERIAL, "rerank": SEARCH_MATERIAL, "extract_graph": "text",
               "extract_graph_harness": "text", "harness_generate": "text", "harness_review": "text",
               "answer": SEARCH_MATERIAL}
SEARCH_JOBS = ("embed", "rerank")
GRAPH_JOBS = ("extract_graph", "extract_graph_harness")   # the graph module's jobs: the pipeline neither runs them nor resolves their keys (SPEC-069, SPEC-089)
ANSWER_JOB = "answer"   # the search child's short answer written from the found passages (SPEC-091): a chat job that module runs
ANSWER_CAPS = {"spend_cap_per_answer": (0.02, 0.10), "spend_cap_per_day": (1.00, 10)}   # key: (default, highest) in USD
CHILD_CHAT_JOBS = (ANSWER_JOB,)   # the chat jobs the search child runs and whose keys it resolves itself
OTHER_MODULE_JOBS = SEARCH_JOBS + GRAPH_JOBS + CHILD_CHAT_JOBS
RESERVED_PROVIDERS = frozenset({"env_embed", "env_rerank", "env_whisper"})
# The cloud keys the launcher and `clean_environment` know. A floor for a file with no cloud provider to compare
# against, not the rule: the rule is comparing references across kinds by variable name (`{ env = N }` equals
# `{ file, var = N }`), see `_key_clash`. SPEC-064, fifth amendment of 2026-12-04.
CLOUD_KEY_NAMES = frozenset({"OPENAI_API_KEY", "OPENROUTER_API_KEY", "OPENCODE_API_KEY"})
CHAT_JOBS = ("read_pages", "extract_graph", "extract_graph_harness", *HARNESS_JOBS, ANSWER_JOB)
HTTP_PROTOCOLS = ("chat-completions", "embeddings", "rerank", "messages")   # `messages`: Anthropic Messages, the Harness jobs only (SPEC-064, sixth amendment)
HARNESS_ROUTE_JOBS = (*HARNESS_JOBS, "extract_graph_harness")   # the three jobs the Harness brokers serve
# The pinned OpenRouter tables of the Harness jobs, by job name (today's `harness_enrich.ROUTE` and the graph's `pins.FILE_PROVIDER`).
HARNESS_PINNED_REQUEST = {
    "harness_generate": {"provider": {"order": ["Wafer", "DeepInfra"], "allow_fallbacks": True}},
    "harness_review": {"provider": {"order": ["Wafer", "DeepInfra"], "allow_fallbacks": True}},
    "extract_graph_harness": {"provider": {"order": ["wafer", "deepinfra"], "allow_fallbacks": False}}}
OPENROUTER_BASE = "https://openrouter.ai/api/v1"
OPENROUTER_HOST = "openrouter.ai"
HARNESS_MODELS = ("deepseek-v4.1-flash", "deepseek/deepseek-v4.1-flash")
SESSION_HEADER_FORM = re.compile(r"x-[a-z0-9-]{1,40}")
USAGE_PATH_FORM = re.compile(r"usage(\.[a-z_]{1,32}){1,3}")
DEFAULT_SETTLED_COST = "usage.cost"
RUNTIMES = ("whisper-cpp", "sentence-transformers")
PROTOCOLS = HTTP_PROTOCOLS + RUNTIMES
SEARCH_PROTOCOL = {"embed": "embeddings", "rerank": "rerank"}
# The closed request parameters, per protocol of the job's request, and the keys the caller sets itself.
REQUEST_KEYS = {"chat-completions": ("reasoning", "reasoning_effort", "provider", "chat_template_kwargs", "temperature"),
                "embeddings": ("provider", "dimensions"), "rerank": ("provider",), "messages": ("provider",)}
REQUEST_RESERVED = {"chat-completions": ("model", "messages", "response_format"), "embeddings": ("model", "input"),
                    "rerank": ("model", "query", "documents", "top_n", "return_documents"),
                    "messages": ("model", "messages", "system", "tools", "tool_choice", "max_tokens", "stream", "thinking")}
ALL_REQUEST_KEYS = frozenset(key for keys in REQUEST_KEYS.values() for key in keys)
LAYERS = ("synthetic", "owner", "customer")
MATERIALS = ("text", "pages", "transcripts", "queries")
LANGUAGE_CODES = ("ru", "kk", "en")
LOOPBACK = frozenset({"127.0.0.1", "::1"})
CONFIG_VARIABLE = "KOS_MODELS_CONFIG"
OFFLINE = "MEMORY_OS_KWIZ_OFFLINE"
LOCAL_ONLY = "KOS_LOCAL_MODELS_ONLY"   # SPEC-327 B1: `1` forbids every cloud recipient on this instance
TEXT_POLICY = "MEMORY_OS_KWIZ_TEXT_SHA256"
OPENAI_BASE = "https://api.openai.com/v1"

NAME_FORM = re.compile(r"[a-z][a-z0-9_]{0,29}")
MODEL_FORM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
ENV_NAME_FORM = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
DIGEST_FORM = re.compile(r"[a-f0-9]{64}")
USE_FORM = re.compile(r"([a-z][a-z0-9_]{0,29})(?::([A-Za-z0-9][A-Za-z0-9._:/-]{0,127}))?")
PATH_SEGMENT = re.compile(r"[a-z][a-z0-9_]{0,29}")
REFUSED_ENV_PREFIXES = ("MEMORY_OS_", "KOS_", "UV_", "HF_", "PYTHON", "SEARCH_")
REFUSED_ENV_NAMES = frozenset({
    "SEARCH_EMBEDDING_MODEL", "SEARCH_RERANKER_MODEL", "PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR"})
# Variables of the transition that the file's rules and jobs replace.
VARIABLES_REPLACED_BY_FILE = (
    "MEMORY_OS_RESTRICT_MODEL_ACCESS", "MEMORY_OS_ALLOWED_SHA256", "MEMORY_OS_ALLOWED_PAGES",
    "MEMORY_OS_ALLOWED_MODEL", "MEMORY_OS_SPEECH_TEXT_MODEL", "MEMORY_OS_SPEECH_TEXT_ENDPOINT",
    "MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256", "MEMORY_OS_SPEECH_TEXT_AUTO", "MEMORY_OS_DIRECT_TERRA_SUMMARY")
SEARCH_VARIABLES = (("SEARCH_EMBEDDING_MODEL", "embed"), ("SEARCH_RERANKER_MODEL", "rerank"))
ZERO_IS_UNSET = frozenset({"MEMORY_OS_RESTRICT_MODEL_ACCESS", "MEMORY_OS_SPEECH_TEXT_AUTO",
                          "MEMORY_OS_DIRECT_TERRA_SUMMARY"})
SECURITY = "/usr/bin/security"
KEY_TIMEOUT_SECONDS = 5
MAX_CONFIG_BYTES = 1024 * 1024

REASONS = (
    "config_file_unsafe", "config_unreadable", "config_file_too_large", "config_file_missing", "config_unparsable", "unknown_key", "field_missing",
    "field_type_invalid", "config_version_unsupported", "layer_invalid", "provider_name_invalid",
    "protocol_unsupported", "locality_invalid", "field_not_for_protocol", "endpoint_invalid",
    "key_literal_refused", "key_reference_invalid", "job_unknown", "job_not_built", "use_entry_invalid",
    "language_invalid", "request_param_reserved", "request_param_unknown", "request_param_invalid",
    "egress_rule_invalid", "local_provider_not_loopback", "proxy_without_forwards_to", "forwards_to_invalid",
    "key_on_local_provider", "customer_layer_cloud", "job_provider_unknown", "job_protocol_mismatch",
    "job_must_be_local", "fallback_crosses_locality", "fallback_not_built", "same_as_invalid",
    "job_without_egress", "legacy_variable_with_file", "override_invalid",
    "override_provider_unknown", "override_provider_mismatch", "job_layer_not_allowed", "search_rule_invalid",
    "key_missing", "key_file_unsafe", "answer_cap_invalid", "job_retired", "cloud_forbidden")


@dataclass(frozen=True)
class Reason:
    reason: str
    config_path: str | None = None
    variable: str | None = None
    line: int | None = None
    job: str | None = None
    provider: str | None = None

    def as_json(self):
        return {"reason": self.reason, "path": self.config_path, "variable": self.variable, "line": self.line,
                **({"provider": self.provider} if self.provider is not None else {})}


@dataclass(frozen=True)
class Provider:
    name: str
    protocol: str
    locality: str                 # local | cloud | undeclared
    base_url: str | None = None
    forwards_to: str | None = None
    weights: str | None = field(default=None, repr=False)
    gpu: bool = False
    key_ref: dict | None = field(default=None, repr=False)
    bad: bool = False
    protocols: tuple = ()          # every protocol it declares; `protocol` is the first
    session_header: str | None = None      # the header a unit's session goes in (SPEC-064, sixth amendment)
    settled_cost: str | None = None        # the dotted `usage` path whose number is a request's spend; None = `usage.cost`
    drawn_allowance: str | None = None     # the dotted `usage` path of the USD drawn from a subscription's allowance

    def speaks(self, protocol):
        return protocol in (self.protocols or (self.protocol,))

    @property
    def http(self):
        return self.protocol in HTTP_PROTOCOLS

    @property
    def runtime(self):
        return self.protocol in RUNTIMES

    @property
    def loopback(self):
        return bool(self.base_url) and urlsplit(self.base_url).hostname in LOOPBACK


@dataclass(frozen=True)
class Job:
    name: str
    state: str                    # configured | off | not_configured
    provider: str | None = None
    model: str | None = None
    same_as: str | None = None
    request: dict | None = None
    language: str | None = None
    origin: str = "built_in"
    reason: str | None = None     # why not configured
    uses: tuple = ()              # every entry of `use`, as (provider, model)
    bad: bool = False
    listed_prices: tuple = ()     # harness_generate and read_pages: ((provider, input, output, listed_on), ...) in USD per million
    app_spend_cap: float | int | None = None   # `extract_graph_harness` only: the USD cap of one Update graph run (SPEC-089 Amendment 1)
    answer_caps: tuple | None = None           # `answer` only: (USD per answer, USD per day) (SPEC-091)
    mcp_enrich_again: bool = False             # `harness_generate` only: agents may start a description (SPEC-114)
    mcp_spend_per_day: float | int | None = None   # `harness_generate` only: that switch's USD per day, null when it is off


@dataclass(frozen=True)
class Rule:
    index: int
    to: str
    layers: tuple
    material: tuple
    models: tuple | None
    sources: str
    listed: dict | None           # sha256 -> frozenset of ordinals, or None for "every ordinal"
    recorded: str | None
    bad: bool = False


@dataclass
class Effective:
    origin: str = "built_in"                      # file | env | built_in
    file_name: str | None = None
    path: str | None = field(default=None, repr=False)      # where the file was read, for `file_changed` alone
    config_sha256: str | None = None
    layer: str | None = None
    version: int | None = None
    providers: dict = field(default_factory=dict)
    jobs: dict = field(default_factory=dict)
    rules: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    overrides: list = field(default_factory=list)       # variable names that changed a job
    override_jobs: int = 0
    keys: dict = field(default_factory=dict, repr=False)  # provider -> key value (resolve mode only)
    key_state: dict = field(default_factory=dict)         # provider -> (source, state)
    refused_keys: dict = field(default_factory=dict, repr=False)      # provider -> the value that it refused (`refuse_key`)
    legacy: dict | None = None
    retired: list = field(default_factory=list)            # retired jobs a file declared (SPEC-099, B4)
    retired_variables: list = field(default_factory=list)  # (job, variable) of retired variables that are set
    weights_state: dict = field(default_factory=dict)
    offline: bool = False
    text_only: bool = False
    local_only: bool = False                      # SPEC-327 B1: `KOS_LOCAL_MODELS_ONLY=1` was in force when this was loaded

    @property
    def valid(self):
        return not self.errors

    @property
    def file_mode(self):
        return self.config_sha256 is not None

    def configured(self):
        return [job for job in self.jobs.values() if job.state == "configured"]

    def provider_of(self, job):
        return self.providers.get(job.provider) if job.provider else None

    def used_providers(self, *, pipeline_only=False):
        """The providers configured jobs use; `pipeline_only` leaves out the jobs of other modules (search's `embed` and
        `rerank`, the graph module's `extract_graph`), whose keys those modules resolve themselves."""
        found = {}
        for job in self.configured():
            if pipeline_only and job.name in OTHER_MODULE_JOBS:
                continue
            if job.provider in self.providers:
                found[job.provider] = self.providers[job.provider]
        return found


class LegacyInvalid(Exception):
    """A legacy variable outside its form; `variable` names it."""

    def __init__(self, variable):
        super().__init__("invalid_model_config")
        self.variable = variable


# ---- paths and small forms --------------------------------------------------------------------------------------


def render_path(*segments):
    text = ""
    for segment in segments:
        if isinstance(segment, int):
            text += f"[{segment}]"
        else:
            piece = segment if isinstance(segment, str) and PATH_SEGMENT.fullmatch(segment) else "?"
            text += ("." if text else "") + piece
    return text[:100]


def endpoint_form_ok(url):
    """Today's rule for an endpoint: `https` on any host, or `http` on loopback; no user, query or fragment."""
    try:
        if not isinstance(url, str) or not url or re.search(r"[\s\\\x00-\x1f\x7f?#]", url):
            return False
        parsed = urlsplit(url)
        if not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.port == 0:
            return False
        loopback = parsed.hostname in LOOPBACK
        return parsed.scheme == "https" or (parsed.scheme == "http" and loopback)
    except ValueError:
        return False


def parse_pair(model, url, key_present):
    """A legacy role pair: `(model, endpoint, https)`; raises `ValueError` for any form it does not accept."""
    if not isinstance(model, str) or not MODEL_FORM.fullmatch(model) or not url:
        raise ValueError()
    if not endpoint_form_ok(url):
        raise ValueError()
    parsed = urlsplit(url)
    https = parsed.scheme == "https"
    if https and not key_present:
        raise ValueError()
    return model, url.rstrip("/"), https


def canonical_request(request):
    return json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_digest(request):
    return hashlib.sha256(canonical_request(request).encode("utf-8")).hexdigest() if request else None


def _is_loopback_url(url):
    try:
        return urlsplit(url).hostname in LOOPBACK
    except ValueError:
        return False


# ---- the file ---------------------------------------------------------------------------------------------------


def _read_file(path):
    """`(bytes, None)` or `(None, Reason)`; phase 1."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None, "absent"
    except OSError:
        return None, Reason("config_unreadable")
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022):
        return None, Reason("config_file_unsafe")
    try:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        descriptor = os.open(path, flags)
        try:
            opened = os.fstat(descriptor)
            if (opened.st_ino, opened.st_dev) != (info.st_ino, info.st_dev):
                return None, Reason("config_file_unsafe")
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                data = stream.read(MAX_CONFIG_BYTES + 1)
            if len(data) > MAX_CONFIG_BYTES:
                return None, Reason("config_file_too_large")   # never parsed cut short
            return data, None
        finally:
            os.close(descriptor)
    except OSError:
        return None, Reason("config_unreadable")


def _toml_line(error):
    line = getattr(error, "lineno", None)
    if isinstance(line, int):
        return line
    found = re.search(r"line (\d+)", str(error))
    return int(found.group(1)) if found else None


class _Shape:
    """Phase 2: collect the form errors of the file and build the normalized pieces."""

    def __init__(self):
        self.errors = []
        self.providers = {}
        self.jobs = {}
        self.rules = []
        self.layer = None
        self.version = None
        self.raw_jobs = {}
        self.retired = []

    def err(self, reason, *path):
        self.errors.append(Reason(reason, render_path(*path) if path else None))


def _is_table(value):
    return isinstance(value, dict)


def _unknown_keys(shape, table, allowed, *prefix):
    for key in table:
        if key not in allowed:
            shape.err("unknown_key", *prefix, key)


def _shape_providers(shape, section):
    if not _is_table(section):
        shape.err("field_type_invalid", "providers")
        return
    for name, body in section.items():
        if not isinstance(name, str) or not NAME_FORM.fullmatch(name) or name in RESERVED_PROVIDERS or name.startswith("legacy_"):
            shape.err("provider_name_invalid", "providers", "?")   # (the names the variables make are reserved too)
            continue
        path = ("providers", name)
        if not _is_table(body):
            shape.err("field_type_invalid", *path)
            continue
        before = len(shape.errors)
        _unknown_keys(shape, body, {"protocol", "locality", "base_url", "forwards_to", "weights", "gpu", "key", "session_header", "settled_cost",
                                  "drawn_allowance"}, *path)
        protocol = body.get("protocol")
        protocols = ()
        if "protocol" not in body:
            shape.err("field_missing", *path, "protocol")
        elif isinstance(protocol, str):
            if protocol not in PROTOCOLS:
                shape.err("protocol_unsupported", *path, "protocol")
            else:
                protocols = (protocol,)
        elif isinstance(protocol, list):
            if not all(isinstance(item, str) for item in protocol):
                shape.err("field_type_invalid", *path, "protocol")
            elif (not protocol or len(set(protocol)) != len(protocol) or len(protocol) > 3
                  or any(item not in HTTP_PROTOCOLS for item in protocol)):
                shape.err("protocol_unsupported", *path, "protocol")   # empty, repeated or holding a local runtime
            else:
                protocols = tuple(protocol)
        else:
            shape.err("field_type_invalid", *path, "protocol")
        locality = body.get("locality")
        if "locality" not in body:
            shape.err("field_missing", *path, "locality")
        elif not isinstance(locality, str):
            shape.err("field_type_invalid", *path, "locality")
        elif locality not in ("local", "cloud"):
            shape.err("locality_invalid", *path, "locality")
        known = bool(protocols)
        chat = known and protocols[0] in HTTP_PROTOCOLS      # an HTTP protocol (one or several)
        base_url = body.get("base_url")
        if "base_url" in body:
            if known and not chat:
                shape.err("field_not_for_protocol", *path, "base_url")
            elif not isinstance(base_url, str):
                shape.err("field_type_invalid", *path, "base_url")
            elif not endpoint_form_ok(base_url):
                shape.err("endpoint_invalid", *path, "base_url")
        elif chat:
            shape.err("field_missing", *path, "base_url")
        weights = body.get("weights")
        if "weights" in body:
            if known and chat:
                shape.err("field_not_for_protocol", *path, "weights")
            elif not isinstance(weights, str) or not weights.startswith("/") or "\x00" in weights:
                shape.err("field_type_invalid", *path, "weights")
        elif known and not chat:
            shape.err("field_missing", *path, "weights")
        gpu = body.get("gpu")
        if "gpu" in body:
            if known and protocols != ("whisper-cpp",):
                shape.err("field_not_for_protocol", *path, "gpu")
            elif not isinstance(gpu, bool):
                shape.err("field_type_invalid", *path, "gpu")
        wire = {}
        for field_name, form in (("session_header", SESSION_HEADER_FORM), ("settled_cost", USAGE_PATH_FORM),
                                 ("drawn_allowance", USAGE_PATH_FORM)):
            if field_name not in body:
                continue
            value = body[field_name]
            if known and not chat:
                shape.err("field_not_for_protocol", *path, field_name)
            elif not isinstance(value, str) or not form.fullmatch(value):
                shape.err("field_type_invalid", *path, field_name)
            else:
                wire[field_name] = value
        forwards = body.get("forwards_to")
        if "forwards_to" in body and not isinstance(forwards, str):
            shape.err("field_type_invalid", *path, "forwards_to")
        key_ref = None
        if "key" in body:
            key_ref = _shape_key(shape, body["key"], path + ("key",))
        if len(shape.errors) > before:
            shape.providers[name] = Provider(name, protocols[0] if known else "?", locality if locality in
                                             ("local", "cloud") else "undeclared", bad=True, protocols=protocols)
            continue
        shape.providers[name] = Provider(
            name, protocols[0], locality, base_url.rstrip("/") if chat else None,
            forwards if isinstance(forwards, str) else None,
            weights if not chat else None, bool(gpu) if protocols == ("whisper-cpp",) else False, key_ref,
            protocols=protocols, **wire)


def _shape_key(shape, value, path):
    if isinstance(value, str):
        shape.err("key_literal_refused", *path)
        return None
    if not _is_table(value) or len(value) != 1 and set(value) != {"file", "var"}:
        shape.err("key_reference_invalid", *path)
        return None
    if set(value) == {"env"} and isinstance(value["env"], str):
        name = value["env"]
        if (not ENV_NAME_FORM.fullmatch(name) or name.startswith(REFUSED_ENV_PREFIXES) or name in REFUSED_ENV_NAMES):
            shape.err("key_reference_invalid", *path)
            return None
        return {"env": name}
    if set(value) == {"file", "var"} and isinstance(value["file"], str) and isinstance(value["var"], str):
        if not value["file"].startswith("/") or "\x00" in value["file"] or not ENV_NAME_FORM.fullmatch(value["var"]):
            shape.err("key_reference_invalid", *path)
            return None
        return {"file": value["file"], "var": value["var"]}
    if set(value) == {"keychain"} and _is_table(value["keychain"]):
        inner = value["keychain"]
        if (set(inner) == {"service", "account"} and all(isinstance(inner[k], str) and inner[k]
                                                         and "\x00" not in inner[k] and len(inner[k]) <= 256
                                                         for k in inner)):
            return {"keychain": {"service": inner["service"], "account": inner["account"]}}
    shape.err("key_reference_invalid", *path)
    return None


_REASONING_EFFORT = ("none", "minimal", "low", "medium", "high")
_PROVIDER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,63}")
_QUANT_NAME = re.compile(r"[a-z0-9]{1,16}")
_KWARG_KEY = re.compile(r"[a-z_][a-z0-9_]{0,63}")


def _request_param_ok(key, value):
    if key == "reasoning":
        if not _is_table(value) or not value or set(value) - {"enabled", "effort", "exclude"}:
            return False
        return (type(value.get("enabled", True)) is bool and type(value.get("exclude", True)) is bool
                and value.get("effort", "low") in ("low", "medium", "high"))
    if key == "dimensions":
        return type(value) is int and 1 <= value <= 8192
    if key == "reasoning_effort":
        return isinstance(value, str) and value in _REASONING_EFFORT
    if key == "temperature":
        return type(value) is int and 0 <= value <= 2   # integers only: a float would make `request_sha256` unstable
    if key == "provider":
        if not _is_table(value) or not value or set(value) - {"order", "allow_fallbacks", "require_parameters",
                                                              "quantizations"}:
            return False
        order, quant = value.get("order"), value.get("quantizations")
        if "order" in value and not (isinstance(order, list) and 1 <= len(order) <= 8 and all(
                isinstance(o, str) and _PROVIDER_NAME.fullmatch(o) for o in order)):
            return False
        if "quantizations" in value and not (isinstance(quant, list) and 1 <= len(quant) <= 8 and all(
                isinstance(q, str) and _QUANT_NAME.fullmatch(q) for q in quant)):
            return False
        return (type(value.get("allow_fallbacks", True)) is bool and type(value.get("require_parameters", True)) is bool)
    if key == "chat_template_kwargs":
        if not _is_table(value) or not 1 <= len(value) <= 16:
            return False
        for name, item in value.items():
            if not _KWARG_KEY.fullmatch(name):
                return False
            if type(item) in (bool, int):
                continue   # a float is refused: its canonical JSON, and so `request_sha256`, is not stable
            if isinstance(item, str) and len(item) <= 64:
                continue
            return False
        return True
    return False


PRICE_CEILING = {"input": 0.30, "output": 1.20}     # the broker's `max_price` (USD per million), the hard stop
_DATE_FORM = re.compile(r"\d{4}-\d{2}-\d{2}")


def _pinned_providers(request):
    route = (request or {}).get("provider")
    order = route.get("order") if isinstance(route, dict) else None
    return tuple(str(name).lower() for name in order) if isinstance(order, list) else ()


def _shape_listed_prices(shape, body, pinned, path, ceiling):
    """`listed_prices` of `harness_generate` and `read_pages`: one row per name of `pinned`, `input` and `output` positive, finite and not
    above `ceiling` (the broker's `max_price`; none for the page job, whose model is the person's choice), and `listed_on` a date.
    Returns the rows or None when the table is absent or bad."""
    table = body["listed_prices"]
    if not _is_table(table) or not table:
        shape.err("field_type_invalid", *path, "listed_prices")
        return None
    before = len(shape.errors)
    rows = []
    for name in table:
        if name not in pinned:
            shape.err("unknown_key", *path, "listed_prices", name)
    for name in pinned:
        row = table.get(name)
        if row is None:
            shape.err("field_missing", *path, "listed_prices", name)
            continue
        if not _is_table(row):
            shape.err("field_type_invalid", *path, "listed_prices", name)
            continue
        _unknown_keys(shape, row, {"input", "output", "listed_on"}, *path, "listed_prices", name)
        values = []
        for key in ("input", "output"):
            value = row.get(key)
            if key not in row:
                shape.err("field_missing", *path, "listed_prices", name, key)
            elif type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                shape.err("field_type_invalid", *path, "listed_prices", name, key)
            elif ceiling is not None and value > ceiling[key]:
                shape.err("field_type_invalid", *path, "listed_prices", name, key)   # above the ceiling
            else:
                values.append(float(value))
        listed_on = row.get("listed_on")
        if "listed_on" not in row:
            shape.err("field_missing", *path, "listed_prices", name, "listed_on")
        elif not isinstance(listed_on, str) or not _DATE_FORM.fullmatch(listed_on):
            shape.err("field_type_invalid", *path, "listed_prices", name, "listed_on")
        elif len(values) == 2:
            rows.append((name, values[0], values[1], listed_on))
    return tuple(rows) if len(shape.errors) == before else None


def _job_request_protocol(name, uses, providers):
    """The protocol a job's request body follows, or None for a local runtime (which takes no request)."""
    if name in HARNESS_ROUTE_JOBS and uses:
        provider = providers.get(uses[0][0])
        if provider is not None and not provider.bad and provider.speaks("messages"):
            return "messages"   # a Harness job on a provider that speaks Messages (SPEC-064, sixth amendment)
    if name in CHAT_JOBS:
        return "chat-completions"
    if name == "recognize_speech":
        return None
    if uses:
        provider = providers.get(uses[0][0])
        if provider is not None and not provider.bad and provider.runtime:
            return None
    return SEARCH_PROTOCOL[name]


def _shape_jobs(shape, section):
    if not _is_table(section):
        shape.err("field_type_invalid", "jobs")
        return
    for name, body in section.items():
        if name in RESERVED_JOBS:
            shape.err("job_not_built", "jobs", name)
            continue
        if name in RETIRED_JOBS:
            shape.retired.append(name)   # skipped, not an error: the file stays valid (SPEC-099, B4)
            continue
        if name not in JOBS:
            shape.err("job_unknown", "jobs", name)
            continue
        path = ("jobs", name)
        if not _is_table(body):
            shape.err("field_type_invalid", *path)
            continue
        before = len(shape.errors)
        _unknown_keys(shape, body, {"use", "same_as", "language", "request", "listed_prices"}
                      if name == "read_pages" else {"use", "same_as", "request", "listed_prices",
                                                                    "mcp_enrich_again", "mcp_spend_per_day"}
                      if name == "harness_generate" else {"use", "same_as", "request", "app_spend_cap"}
                      if name == "extract_graph_harness" else {"use", "same_as", "request", "spend_cap_per_answer",
                                                               "spend_cap_per_day"}
                      if name == ANSWER_JOB else {"use", "same_as", "request"}, *path)
        cap = body.get("app_spend_cap")
        if "app_spend_cap" in body and name == "extract_graph_harness":
            if (isinstance(cap, bool) or not isinstance(cap, (int, float)) or not math.isfinite(cap)
                    or not 0 < cap <= 1):
                shape.err("field_type_invalid", *path, "app_spend_cap")   # the CLI's range (0, 1.00]; no new reason
                cap = None
        mcp = None
        if name == "harness_generate":
            mcp = _shape_mcp_enrich_again(shape, body, path)
        caps = None
        if name == ANSWER_JOB:
            caps = []
            for key, (default, highest) in ANSWER_CAPS.items():
                value = body.get(key, default)
                if key in body and (isinstance(value, bool) or not isinstance(value, (int, float))):
                    shape.err("field_type_invalid", *path, key)
                elif not (math.isfinite(value) and 0 < value <= highest):
                    shape.err("answer_cap_invalid", *path, key)
                caps.append(value)
            caps = tuple(caps)
        uses = []
        if "use" in body:
            value = body["use"]
            if not isinstance(value, list):
                shape.err("field_type_invalid", *path, "use")
            else:
                for index, entry in enumerate(value):
                    found = USE_FORM.fullmatch(entry) if isinstance(entry, str) else None
                    if found is None:
                        shape.err("use_entry_invalid", *path, "use", index)
                    else:
                        uses.append((found.group(1), found.group(2)))
        if "same_as" in body and not isinstance(body["same_as"], str):
            shape.err("field_type_invalid", *path, "same_as")
        language = body.get("language")
        if "language" in body:
            if not isinstance(language, str):
                shape.err("field_type_invalid", *path, "language")
            elif language not in LANGUAGE_CODES:
                shape.err("language_invalid", *path, "language")
        request = None
        if "request" in body:
            request = body["request"]
            protocol_of_job = _job_request_protocol(name, uses, shape.providers)
            if not _is_table(request):
                shape.err("field_type_invalid", *path, "request")
                request = None
            elif protocol_of_job is None:
                shape.err("field_not_for_protocol", *path, "request")   # a local runtime takes no request parameters
                request = None
            else:
                for key, value in request.items():
                    if key in REQUEST_RESERVED[protocol_of_job]:
                        shape.err("request_param_reserved", *path, "request", key)
                    elif key in REQUEST_KEYS[protocol_of_job]:
                        if not _request_param_ok(key, value):
                            shape.err("request_param_invalid", *path, "request", key)
                    elif key in ALL_REQUEST_KEYS:
                        shape.err("field_not_for_protocol", *path, "request", key)   # a key of another protocol
                    else:
                        shape.err("request_param_unknown", *path, "request", key)
        prices = None
        if name == "harness_generate" and "listed_prices" in body:
            prices = _shape_listed_prices(shape, body, _pinned_providers(request), path, PRICE_CEILING)
        elif name == "read_pages" and "listed_prices" in body:
            # By the upstreams its request names in order, or else by the provider of its `use`.
            prices = _shape_listed_prices(shape, body, _pinned_providers(request) or tuple(entry[0] for entry in uses), path, None)
        bad = len(shape.errors) > before
        shape.raw_jobs[name] = body
        shape.jobs[name] = {"uses": tuple(uses), "use_given": "use" in body and isinstance(body.get("use"), list),
                            "same_as": body.get("same_as") if isinstance(body.get("same_as"), str) else
                            (None if "same_as" not in body else "?"),
                            "request": dict(request) if request and not bad else None,
                            "language": language if language in LANGUAGE_CODES else None, "bad": bad,
                            "listed_prices": prices or (),
                            "app_spend_cap": cap if name == "extract_graph_harness" else None,
                            "answer_caps": caps if name == ANSWER_JOB and not bad else None,
                            "mcp": mcp}


MCP_DAY_DEFAULT, MCP_DAY_LOWEST, MCP_DAY_HIGHEST = 2.00, 0.50, 10   # SPEC-114: USD a day for agents' descriptions


def _shape_mcp_enrich_again(shape, body, path):
    """SPEC-114, S3: `mcp_enrich_again` (a boolean, default false) and `mcp_spend_per_day` (USD 0.50 to 10, default 2.00,
    given only with the switch on) of `harness_generate`. Returns `(enabled, limit)`; a bad value is `field_type_invalid`
    and counts as off."""
    enabled = False
    if "mcp_enrich_again" in body:
        value = body["mcp_enrich_again"]
        if not isinstance(value, bool):
            shape.err("field_type_invalid", *path, "mcp_enrich_again")
        else:
            enabled = value
    limit = None
    if "mcp_spend_per_day" in body:
        value = body["mcp_spend_per_day"]
        if (not enabled or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                or not MCP_DAY_LOWEST <= value <= MCP_DAY_HIGHEST):
            shape.err("field_type_invalid", *path, "mcp_spend_per_day")
        else:
            limit = value
    if enabled and limit is None:
        limit = MCP_DAY_DEFAULT
    return enabled, limit


def _shape_rules(shape, section):
    if not isinstance(section, list):
        shape.err("field_type_invalid", "egress")
        return
    for index, body in enumerate(section):
        path = ("egress", index)
        if not _is_table(body):
            shape.err("field_type_invalid", *path)
            continue
        before = len(shape.errors)
        _unknown_keys(shape, body, {"to", "layers", "material", "models", "sources", "listed", "recorded"}, *path)
        for key in ("to", "layers", "material", "sources"):
            if key not in body:
                shape.err("field_missing", *path, key)
        layers = body.get("layers")
        owner = isinstance(layers, list) and "owner" in layers
        if owner:
            for key in ("models", "recorded"):
                if key not in body:
                    shape.err("field_missing", *path, key)
        if "sources" in body and body.get("sources") == "listed" and "listed" not in body:
            shape.err("field_missing", *path, "listed")
        to = body.get("to")
        if "to" in body and not isinstance(to, str):
            shape.err("field_type_invalid", *path, "to")
        elif isinstance(to, str) and not NAME_FORM.fullmatch(to):
            shape.err("egress_rule_invalid", *path, "to")
        for key, allowed in (("layers", LAYERS), ("material", MATERIALS)):
            if key in body:
                value = body[key]
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    shape.err("field_type_invalid", *path, key)
                elif not value or any(v not in allowed for v in value) or len(set(value)) != len(value):
                    shape.err("egress_rule_invalid", *path, key)
        models = body.get("models")
        if "models" in body:
            if not isinstance(models, list) or not all(isinstance(m, str) for m in models):
                shape.err("field_type_invalid", *path, "models")
            elif not 1 <= len(models) <= 16 or any(not MODEL_FORM.fullmatch(m) for m in models):
                shape.err("egress_rule_invalid", *path, "models")
        sources = body.get("sources")
        if "sources" in body:
            if not isinstance(sources, str):
                shape.err("field_type_invalid", *path, "sources")
            elif sources not in ("all", "listed"):
                shape.err("egress_rule_invalid", *path, "sources")
        listed = None
        if "listed" in body:
            value = body["listed"]
            if not isinstance(value, list) or not all(_is_table(v) for v in value):
                shape.err("field_type_invalid", *path, "listed")
            elif sources == "all" or not 1 <= len(value) <= 64:
                shape.err("egress_rule_invalid", *path, "listed")
            else:
                listed = {}
                for position, entry in enumerate(value):
                    digest, pages = entry.get("sha256"), entry.get("pages")
                    if (set(entry) - {"sha256", "pages"} or not isinstance(digest, str)
                            or not DIGEST_FORM.fullmatch(digest)
                            or ("pages" in entry and not (isinstance(pages, list) and 1 <= len(pages) <= 16 and all(
                                type(p) is int and 1 <= p <= 9999 for p in pages)))):
                        shape.err("egress_rule_invalid", *path, "listed", position)
                        listed = None
                        break
                    listed[digest] = frozenset(pages) if "pages" in entry else None
        recorded = body.get("recorded")
        if "recorded" in body:
            if not isinstance(recorded, str):
                shape.err("field_type_invalid", *path, "recorded")
            elif len(recorded) > 200:
                shape.err("egress_rule_invalid", *path, "recorded")
            elif owner and not recorded.strip():
                shape.err("field_missing", *path, "recorded")   # the owner's consent must say where it is written
        if len(shape.errors) > before:
            shape.rules.append(Rule(index, to if isinstance(to, str) else "", (), (), None, "all", None, None, True))
            continue
        shape.rules.append(Rule(index, to, tuple(layers), tuple(body["material"]),
                                tuple(models) if models is not None else None, sources, listed,
                                recorded))


def _shape(data):
    shape = _Shape()
    _unknown_keys(shape, data, {"version", "instance", "providers", "jobs", "egress"})
    if "version" not in data:
        shape.err("field_missing", "version")
    elif type(data["version"]) is not int:
        shape.err("field_type_invalid", "version")
    elif data["version"] != 1:
        shape.err("config_version_unsupported", "version")
    else:
        shape.version = 1
    instance = data.get("instance")
    if "instance" in data and not _is_table(instance):
        shape.err("field_type_invalid", "instance")
    else:
        instance = instance or {}
        _unknown_keys(shape, instance, {"layer"}, "instance")
        layer = instance.get("layer")
        if "layer" not in instance:
            shape.err("field_missing", "instance", "layer")
        elif not isinstance(layer, str):
            shape.err("field_type_invalid", "instance", "layer")
        elif layer not in LAYERS:
            shape.err("layer_invalid", "instance", "layer")
        else:
            shape.layer = layer
    if "providers" in data:
        _shape_providers(shape, data["providers"])
    if "jobs" in data:
        _shape_jobs(shape, data["jobs"])
    if "egress" in data:
        _shape_rules(shape, data["egress"])
    return shape


# ---- policy (phase 3) -------------------------------------------------------------------------------------------


def _target(providers, name):
    """The provider whose egress rules apply to `name`: itself, or what it forwards to."""
    provider = providers.get(name)
    if provider is not None and provider.forwards_to and provider.forwards_to in providers:
        return provider.forwards_to
    return name


def _rule_could_match(rule, providers, provider_name, layer, material, model):
    if isinstance(material, str) and "queries" in rule.material:
        return False   # a rule for search applies to search's jobs only: it never widens a chat job's egress
    return (not rule.bad and rule.to == _target(providers, provider_name) and layer in rule.layers
            and all(item in rule.material for item in ((material,) if isinstance(material, str) else material))
            and (rule.models is None or model in rule.models))


def _answer_rule_matches(rule, job, providers=None, layer=None):
    """Whether a rule is an answer rule for `job`, the `answer` job (SPEC-091): it names the job's model explicitly (a rule
    without `models` never matches), holds `text`, `transcripts` and `queries`, says `sources = "all"`, goes to the job's
    provider (after `forwards_to`) and names the instance's layer. A rule without `queries` is not an answer rule."""
    return (not rule.bad and rule.models is not None and job.model in rule.models
            and all(item in rule.material for item in SEARCH_MATERIAL) and rule.sources == "all"
            and rule.to == _target(providers or {}, job.provider) and (layer is None or layer in rule.layers))


def _owner_search_consent(rules, providers, provider_name, model):
    """The owner's declared consent for one search job on a cloud provider (SPEC-064, third amendment of 2026-12-02,
    DEC-336): a valid rule for search to that provider (after `forwards_to`) naming the layer `owner`, listing the job's
    model and saying in `recorded` which consent covers it. Judged per job; a chat job never reaches this check."""
    return any(not rule.bad and "queries" in rule.material and "text" in rule.material
               and "transcripts" in rule.material and rule.sources == "all" and "owner" in rule.layers
               and rule.models is not None and model in rule.models and bool((rule.recorded or "").strip())
               and rule.to == _target(providers, provider_name) for rule in rules)


def _is_cloud(provider):
    return provider.locality in ("cloud", "undeclared")


def _fits(name, provider, model):
    """Whether a provider can serve a job: the job's protocol, and a model exactly for an HTTP protocol."""
    if name == "recognize_speech":
        return provider.protocol == "whisper-cpp" and model is None
    if name in SEARCH_JOBS:
        if provider.runtime:
            return provider.protocol == "sentence-transformers" and model is None
        return provider.speaks(SEARCH_PROTOCOL[name]) and model is not None
    if name in HARNESS_ROUTE_JOBS:
        return (provider.speaks("chat-completions") or provider.speaks("messages")) and model is not None
    return provider.speaks("chat-completions") and model is not None


def _key_identity(reference):
    """What makes two key references the same: text only, no file-system access."""
    if "env" in reference:
        return ("env", reference["env"])
    if "file" in reference:
        return ("file", os.path.normpath(reference["file"]).casefold(), reference["var"])
    inner = reference["keychain"]
    return ("keychain", inner["service"], inner["account"])


def _key_var(reference):
    return reference.get("env") or reference.get("var")


def _key_clash(reference, cloud_refs):
    """True when a local provider's key reference equals a cloud provider's, or names a launcher's cloud key."""
    if _key_var(reference) in CLOUD_KEY_NAMES:
        return True
    mine = _key_identity(reference)
    for other in cloud_refs:
        if _key_identity(other) == mine:
            return True
        # `{ env = N }` equals `{ file, var = N }` (either side; the stricter reading, refusing too much is harmless)
        if "keychain" not in reference and "keychain" not in other and \
                ("env" in reference) != ("env" in other) and _key_var(reference) == _key_var(other):
            return True
    return False


def _build_jobs(shape, errors):
    """Phase 3 for jobs; returns the `Job` objects of the file."""
    providers, raw = shape.providers, shape.jobs
    bad_jobs, bad_providers = set(), set()
    # local_provider_not_loopback
    for name, provider in providers.items():
        if provider.bad:
            continue
        if provider.http and provider.locality == "local" and not provider.loopback:
            errors.append(Reason("local_provider_not_loopback", render_path("providers", name, "base_url")))
            bad_providers.add(name)
    # proxy_without_forwards_to, forwards_to_invalid
    for name, provider in providers.items():
        if provider.bad or not provider.http:
            continue
        proxy = provider.locality == "cloud" and provider.loopback
        if proxy and not provider.forwards_to:
            errors.append(Reason("proxy_without_forwards_to", render_path("providers", name)))
            bad_providers.add(name)
        elif provider.forwards_to:
            target = providers.get(provider.forwards_to)
            if (not proxy or target is None or target.bad or target.locality != "cloud"
                    or not target.http or target.loopback or target.name == name):
                errors.append(Reason("forwards_to_invalid", render_path("providers", name, "forwards_to")))
                bad_providers.add(name)
    # key_on_local_provider: a key on a local provider only on loopback and not one a cloud provider references
    cloud_refs = [p.key_ref for p in providers.values() if not p.bad and p.locality == "cloud" and p.key_ref]
    for name, provider in providers.items():
        if not provider.bad and provider.locality == "local" and provider.key_ref is not None:
            if not (provider.http and provider.loopback) or _key_clash(provider.key_ref, cloud_refs):
                errors.append(Reason("key_on_local_provider", render_path("providers", name, "key")))
                bad_providers.add(name)
    # customer_layer_cloud
    layer = shape.layer
    customer_bad = set()
    if layer == "customer":
        for name, provider in providers.items():
            if provider.locality == "cloud":   # also a provider refused for its form: both reasons in one pass
                errors.append(Reason("customer_layer_cloud", render_path("providers", name), provider=name))
                customer_bad.add(name)
    elif layer is not None:
        for rule in shape.rules:
            target = providers.get(rule.to)
            if (not rule.bad and "customer" in rule.layers and target is not None and not target.bad
                    and target.locality == "cloud"):
                errors.append(Reason("customer_layer_cloud", render_path("egress", rule.index), provider=rule.to))
    # job_provider_unknown / job_protocol_mismatch / job_must_be_local
    for name, job in raw.items():
        if job["bad"]:
            bad_jobs.add(name)
            continue
        for position, (pname, model) in enumerate(job["uses"]):
            path = render_path("jobs", name, "use", position)
            provider = providers.get(pname)
            if provider is None:
                errors.append(Reason("job_provider_unknown", path))
                bad_jobs.add(name)
            elif provider.bad:
                bad_jobs.add(name)
            elif (provider.runtime or name == "recognize_speech") and provider.locality != "local":
                errors.append(Reason("job_must_be_local", path))   # a local runtime declared cloud, or speech off this Mac
                bad_jobs.add(name)
            elif not _fits(name, provider, model):
                errors.append(Reason("job_protocol_mismatch", path))
                bad_jobs.add(name)
            elif (name in SEARCH_JOBS and provider.locality == "cloud" and shape.layer == "owner"
                  and not _owner_search_consent(shape.rules, providers, pname, model)):
                errors.append(Reason("job_layer_not_allowed", path))   # off synthetic only by the owner's declared consent
                bad_jobs.add(name)
            if pname in bad_providers or pname in customer_bad:
                bad_jobs.add(name)
    # fallback
    for name, job in raw.items():
        if job["bad"] or len(job["uses"]) < 2:
            continue
        known = [providers[p] for p, _ in job["uses"] if p in providers and not providers[p].bad]
        if len(known) != len(job["uses"]):
            continue
        path = render_path("jobs", name, "use")
        if len({p.locality for p in known}) > 1:
            errors.append(Reason("fallback_crosses_locality", path))
        else:
            errors.append(Reason("fallback_not_built", path))
        bad_jobs.add(name)
    # same_as_invalid: no remaining job follows another
    for name, job in raw.items():
        if not job["bad"] and job["same_as"] is not None:
            errors.append(Reason("same_as_invalid", render_path("jobs", name)))
            bad_jobs.add(name)
    # build the job objects
    jobs = {}
    for name in JOBS:
        job = raw.get(name)
        if job is None:
            jobs[name] = Job(name, "not_configured", origin="built_in", reason="model_not_configured")
            continue
        if name in bad_jobs:
            jobs[name] = Job(name, "not_configured", origin="file", reason="model_not_configured", bad=True)
            continue
        if job["use_given"] and not job["uses"]:
            jobs[name] = Job(name, "off", origin="file", reason="off", language=job["language"])
        elif job["uses"]:
            pname, model = job["uses"][0]
            jobs[name] = Job(name, "configured", pname, model, None, job["request"], job["language"], "file",
                             uses=tuple(job["uses"]), listed_prices=job["listed_prices"])
        else:
            jobs[name] = Job(name, "not_configured", origin="file", reason="model_not_configured",
                             language=job["language"])
    cap = (raw.get("extract_graph_harness") or {}).get("app_spend_cap")
    if cap is not None:   # the Update graph button's switch, carried in every state of the job (SPEC-089 Amendment 1)
        jobs["extract_graph_harness"] = replace(jobs["extract_graph_harness"], app_spend_cap=cap)
    mcp = (raw.get("harness_generate") or {}).get("mcp")
    if mcp is not None and mcp[0]:   # carried in every state of the job, as the cap above (SPEC-114)
        jobs["harness_generate"] = replace(jobs["harness_generate"], mcp_enrich_again=True, mcp_spend_per_day=mcp[1])
    answer = raw.get(ANSWER_JOB)
    if answer is not None and answer["answer_caps"] is not None and jobs[ANSWER_JOB].state == "configured":
        jobs[ANSWER_JOB] = replace(jobs[ANSWER_JOB], answer_caps=answer["answer_caps"])   # SPEC-091: checked at the shape
    elif jobs[ANSWER_JOB].state == "configured":
        jobs[ANSWER_JOB] = replace(jobs[ANSWER_JOB], answer_caps=tuple(default for default, _ in ANSWER_CAPS.values()))
    # the key of a provider a configured job uses: an https provider has one, and search's by file or Keychain
    flagged = set()
    for name, job in jobs.items():
        provider = providers.get(job.provider) if job.state == "configured" and not job.bad else None
        if provider is None or provider.bad or not provider.http or provider.name in flagged:
            continue
        if name in SEARCH_JOBS + CHILD_CHAT_JOBS and provider.key_ref is not None and "env" in provider.key_ref:
            # The search child resolves its key itself and receives nothing from the server.
            errors.append(Reason("key_reference_invalid", render_path("providers", provider.name, "key")))
            flagged.add(provider.name)
        elif provider.locality == "cloud" and not provider.loopback and provider.key_ref is None:
            errors.append(Reason("field_missing", render_path("providers", provider.name, "key")))
            flagged.add(provider.name)
    return jobs, bad_jobs


def _egress_rule_errors(shape, providers, errors):
    for rule in shape.rules:
        if rule.bad:
            continue
        target = providers.get(rule.to)
        path = render_path("egress", rule.index, "to")
        if target is None:
            errors.append(Reason("egress_rule_invalid", path))   # (a provider refused for its form is known: no second reason)
        elif target.bad:
            continue
        elif target.locality == "cloud" and target.loopback:
            errors.append(Reason("egress_rule_invalid", path))
        elif target.locality == "local" and tuple(rule.material) != ("transcripts",):
            errors.append(Reason("egress_rule_invalid", render_path("egress", rule.index, "material")))
    for rule in shape.rules:
        # A rule for search names every kind of its material and every source: search judges no rule itself.
        if rule.bad or "queries" not in rule.material:
            continue
        if "text" not in rule.material or "transcripts" not in rule.material:
            errors.append(Reason("search_rule_invalid", render_path("egress", rule.index, "material")))
        elif rule.sources != "all":
            errors.append(Reason("search_rule_invalid", render_path("egress", rule.index, "sources")))


def _job_egress_errors(jobs, providers, rules, layer, bad_jobs, errors, *, only=None, bad_providers=()):
    for name, job in jobs.items():
        if only is not None and name not in only:
            continue
        if (job.state != "configured" or name in bad_jobs or name == "recognize_speech"
                or job.provider in bad_providers):
            continue
        provider = providers.get(job.provider)
        if provider is None or provider.bad or not _is_cloud(provider):
            continue
        # A rule already refused for its form is no reason to refuse the job a second time.
        if any(rule.bad and rule.to == _target(providers, job.provider) for rule in rules):
            continue
        material = MATERIAL_OF[name]
        if name in CHILD_CHAT_JOBS:   # the answer needs a search rule that names the model and the layer
            matched = any(_answer_rule_matches(rule, job, providers, layer) for rule in rules)
        else:
            matched = any(_rule_could_match(rule, providers, job.provider, layer, material, job.model) for rule in rules)
        if not matched:
            errors.append(Reason("job_without_egress", render_path("jobs", name, "use")))


# ---- environment (phase 4) --------------------------------------------------------------------------------------


def _apply_environment(environ, eff, bad_jobs, errors):
    for variable in VARIABLES_REPLACED_BY_FILE:
        # A flag left at "0" is no setting today either (the default of the same variable).
        if variable in environ and not (variable in ZERO_IS_UNSET and environ[variable] == "0"):
            errors.append(Reason("legacy_variable_with_file", variable=variable))
    providers = eff.providers
    changed = {}
    overridden = []
    for name, prefix in (("read_pages", "PAGE"),):
        model_var, endpoint_var = f"MEMORY_OS_{prefix}_MODEL", f"MEMORY_OS_{prefix}_ENDPOINT"
        model, endpoint = environ.get(model_var), environ.get(endpoint_var)
        if not model and not endpoint:
            continue
        if not model or not MODEL_FORM.fullmatch(model):
            errors.append(Reason("override_invalid", variable=model_var))
            continue
        if not endpoint or not endpoint_form_ok(endpoint):
            errors.append(Reason("override_invalid", variable=endpoint_var))
            continue
        match = [p for p in providers.values() if not p.bad and p.speaks("chat-completions")
                 and p.base_url == endpoint.rstrip("/")]
        if not match:
            errors.append(Reason("override_provider_unknown", variable=endpoint_var))
            continue
        previous = eff.jobs[name]
        job_file = previous if previous.origin == "file" else None
        changed[name] = Job(name, "configured", match[0].name, model, None,
                            job_file.request if job_file and job_file.state == "configured" else None,
                            previous.language, "env", uses=((match[0].name, model),))
        overridden += [model_var, endpoint_var]
    language = environ.get("MEMORY_OS_VISUAL_LANGUAGE")
    if language is not None:
        if language not in LANGUAGE_CODES:
            errors.append(Reason("override_invalid", variable="MEMORY_OS_VISUAL_LANGUAGE"))
        else:
            base = changed.get("read_pages", eff.jobs["read_pages"])
            changed["read_pages"] = replace(base, language=language)
            overridden.append("MEMORY_OS_VISUAL_LANGUAGE")
    whisper = environ.get("MEMORY_OS_WHISPER_MODEL")
    gpu = environ.get("MEMORY_OS_WHISPER_GPU")
    if gpu is not None and gpu not in ("0", "1"):
        errors.append(Reason("override_invalid", variable="MEMORY_OS_WHISPER_GPU"))
        gpu = None
    if whisper is not None and (not whisper.startswith("/") or "\x00" in whisper):
        errors.append(Reason("override_invalid", variable="MEMORY_OS_WHISPER_MODEL"))
        whisper = None
    current = eff.jobs["recognize_speech"]
    existing = providers.get(current.provider) if current.state == "configured" else None
    has_weights = whisper is not None or (existing is not None and not existing.bad and existing.weights)
    if whisper is not None or (gpu is not None and has_weights):
        provider = existing
        if provider is None or provider.bad:
            provider = Provider("env_whisper", "whisper-cpp", "local", weights=whisper)
        provider = replace(provider, weights=whisper if whisper is not None else provider.weights,
                           gpu=(gpu == "1") if gpu is not None else provider.gpu)
        providers[provider.name] = provider
        changed["recognize_speech"] = Job("recognize_speech", "configured", provider.name, None, None, None, None,
                                          "env", uses=((provider.name, None),))
        overridden += [v for v, x in (("MEMORY_OS_WHISPER_MODEL", whisper), ("MEMORY_OS_WHISPER_GPU", gpu))
                       if x is not None]
    for variable, job_name in SEARCH_VARIABLES:
        # These variables override a local runtime's weights only, never a job on an HTTP provider.
        configured = eff.jobs[job_name]
        provider = providers.get(configured.provider) if configured.state == "configured" else None
        if environ.get(variable) and provider is not None and provider.http:
            errors.append(Reason("override_provider_mismatch", variable=variable))
    if changed:
        jobs = dict(eff.jobs)
        jobs.update(changed)
        eff.jobs = jobs
        _job_egress_errors(eff.jobs, providers, eff.rules, eff.layer, bad_jobs, errors, only=set(changed))
    eff.overrides = overridden
    eff.override_jobs = len(changed)


# ---- keys -------------------------------------------------------------------------------------------------------


KEYCHAIN_ABSENT = 44      # what `security` ends with when there is no such entry


def _security(arguments):
    """Run `security` in a child with a minimal environment; returns `(status, stdout)` and never raises."""
    environment = {"PATH": "/usr/bin:/bin"}
    for name in ("HOME", "USER"):
        if name in os.environ:
            environment[name] = os.environ[name]
    try:
        done = subprocess.run([SECURITY, *arguments], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, env=environment, timeout=KEY_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return 1, b""
    return done.returncode, done.stdout


def _key_file_value(reference):
    """`(state, value)`: `found`, `missing` or `unsafe`; the value only when found."""
    path = reference["file"]
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return "missing", None
    except OSError:
        return "missing", None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return "unsafe", None
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        try:
            # The file that was opened is the file that was checked, and it is still safe.
            opened = os.fstat(descriptor)
            if (not stat.S_ISREG(opened.st_mode) or opened.st_uid != os.getuid() or opened.st_mode & 0o077
                    or (opened.st_ino, opened.st_dev) != (info.st_ino, info.st_dev)):
                return "unsafe", None
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                text = stream.read(1024 * 1024).decode("utf-8", "replace")
        finally:
            os.close(descriptor)
    except OSError:
        return "missing", None
    for line in text.splitlines():
        name, separator, value = line.partition("=")
        if separator and name.strip() == reference["var"]:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] == '"':
                value = value[1:-1]
            return ("found", value) if value else ("missing", None)
    return "missing", None


def _key_status(reference, environ, mode):
    """`(source, state, value)` for one reference; `value` only in `resolve` mode."""
    if "env" in reference:
        value = environ.get(reference["env"], "")
        if mode == "defer":
            return "env", "deferred", None
        return "env", ("found" if value else "missing"), (value if mode == "resolve" and value else None)
    if "file" in reference:
        state, value = _key_file_value(reference)
        return "file", state, value if mode == "resolve" else None
    keychain = reference["keychain"]
    arguments = ["find-generic-password", "-s", keychain["service"], "-a", keychain["account"]]
    if mode == "resolve":
        status, output = _security(arguments + ["-w"])
        value = output.decode("utf-8", "replace").rstrip("\n") if status == 0 else ""
        # An entry that is there and not given: the Keychain is locked, the question on the screen was refused, or nobody answered it.
        return "keychain", ("found" if value else "missing" if status in (0, KEYCHAIN_ABSENT) else "unreadable"), (value or None)
    status, _ = _security(arguments)
    return "keychain", ("found" if status == 0 else "missing"), None


def _key_kind(reference):
    return "env" if "env" in reference else "file" if "file" in reference else "keychain"


def _resolve_keys(eff, environ, mode):
    """The state of every key that a configured job needs. A key that is missing or not safe to read is no error of the file: its jobs
    wait for it (`waiting_key`), and it is never replaced by another provider's."""
    pipeline = set(eff.used_providers(pipeline_only=True))
    for name, provider in eff.used_providers().items():
        reference = provider.key_ref
        if not provider.http or reference is None:
            eff.key_state[name] = ("none", "none")   # (a missing key of an https provider was refused earlier)
            continue
        if name not in pipeline:
            # Search's provider: the search child resolves the key itself. A check shows its state, and it is no
            # reason; `serve` does not look it up at all.
            if mode == "resolve":
                eff.key_state[name] = (_key_kind(reference), "deferred")
            else:
                source, state, _ = _key_status(reference, environ, mode)
                eff.key_state[name] = (source, state)
            continue
        source, state, value = _key_status(reference, environ, mode)
        if value:
            eff.keys[name] = value
        eff.key_state[name] = (source, state)


# Why a key is waited for, for the owner's own page; the jobs themselves are given one of the codes of `waiting_key`.
WAITING = {"missing": "key_missing", "unsafe": "key_file_unsafe", "unreadable": "key_unreadable", "refused": "key_refused",
           "changed": "models_file_changed"}


def waiting_key(eff, provider_name):
    """Why the jobs of this provider wait, or None: `key_file_unsafe` (never read, so never used), `model_key_refused` (the provider does
    not accept it, so it is not sent again), else `key_missing`: there is none that may be used."""
    state = eff.key_state.get(provider_name, ("none", "none"))[1]
    return {"unsafe": "key_file_unsafe", "refused": "model_key_refused"}.get(state, "key_missing") if state in WAITING else None


def waiting_keys(eff):
    """The keys that are waited for: the provider, the reason, every configured job on it, and the place where the key is expected. Never
    a value. For the owner's own page, door and terminal: a place is not for the log.

    Once the models file names another place for the key, or none, this process still waits at the old one, where nobody will put it now:
    only a new start helps, and the reason says so."""
    found, moved = [], _moved_keys(eff)
    for name, provider in eff.used_providers().items():
        if waiting_key(eff, name) is None:
            continue
        reference, kind = provider.key_ref, _key_kind(provider.key_ref)
        place = ({"path": reference["file"], "name": reference["var"]} if kind == "file" else
                 {"name": reference["env"]} if kind == "env" else dict(reference["keychain"]))
        found.append({"provider": name, "reason": "models_file_changed" if name in moved else WAITING[eff.key_state[name][1]],
                      "jobs": [job.name for job in eff.configured() if job.provider == name], "place": {"source": kind, **place}})
    return found


def refuse_key(eff, provider_name, key):
    """The provider does not accept the key it was sent (HTTP 401): it is not sent again, and the jobs wait until another one stands in its
    place. False when no key was named for this provider, so that none can be waited for."""
    provider = getattr(eff, "providers", {}).get(provider_name)
    if provider is None or provider.key_ref is None or not eff.file_mode:
        return False
    if eff.keys.get(provider_name) == key:      # else another request was refused first, or another key has come meanwhile
        eff.refused_keys[provider_name] = eff.keys.pop(provider_name)
        eff.key_state[provider_name] = (_key_kind(provider.key_ref), "refused")
    return True


def file_changed(eff):
    """Whether the models file is no longer the one this process goes by, or cannot be read."""
    if eff.path is None:
        return False
    raw, problem = _read_file(eff.path)
    return problem is not None or hashlib.sha256(raw).hexdigest() != eff.config_sha256


def _moved_keys(eff):
    """The providers for which the models file of now names another place of the key than the file this process goes by. None of them when
    it is the same file, or one that cannot be used."""
    if not file_changed(eff):
        return frozenset()
    now = load({}, config_path=eff.path, keys="skip")
    return frozenset(() if now.errors else (name for name, provider in now.providers.items()
                                            if name in eff.providers and provider.key_ref != eff.providers[name].key_ref))


def unseen_keys(eff):
    """The providers whose key `look_for_keys` has to look at: those that wait, and those of other modules' jobs that `serve` has not
    looked at yet (such a module reads its key itself; here only whether it is there is asked, and never of a variable, which this
    process is not given). A Keychain entry that may not be read, or whose key was refused, is left alone until the next start: asking for
    it can put a question on the owner's screen."""
    pipeline = eff.used_providers(pipeline_only=True)
    return [name for name, provider in eff.used_providers().items()
            if waiting_key(eff, name) is not None and eff.key_state[name] not in (("keychain", "unreadable"), ("keychain", "refused"))
            or name not in pipeline and provider.http and provider.key_ref is not None and "env" not in provider.key_ref
            and eff.key_state.get(name, ("none", "none"))[1] == "deferred"]


def look_for_keys(eff, environ):
    """Look once more at the keys of `unseen_keys`, by the references of this very load. Returns the providers whose state changed. May
    take seconds (the Keychain), so no caller holds a lock.

    A key that comes starts all that waits for it, and by the rules this process was started with. So none is taken once the models file
    is another one: the owner may have withdrawn a rule meanwhile. `resolve_key` holds the search and graph jobs to the same. A key that
    is not there, or not usable, says so as before: its place is still what the person needs."""
    pipeline, changed, edited = eff.used_providers(pipeline_only=True), [], file_changed(eff)
    for name in unseen_keys(eff):
        reference = eff.providers[name].key_ref
        # Whether a Keychain entry is there is asked first: asking for its value can put a question on the owner's screen.
        source, state, value = _key_status(reference, environ, "check")
        if name in pipeline:
            # A refused key in a file is compared under an edited models file too: while it is the same, another one has to come first.
            if state == "found" and (not edited or source == "file" and name in eff.refused_keys):
                source, state, value = _key_status(reference, environ, "resolve")
                edited = file_changed(eff)      # the question on the screen may have stood for long
            if state == "found" and value is not None and value == eff.refused_keys.get(name):
                state, value = "refused", None
            elif edited and state == "found":
                state, value = "changed", None
        if value:
            eff.keys[name] = value
        if eff.key_state.get(name) != (source, state):
            eff.key_state[name] = (source, state)
            changed.append(name)
    return changed


def weights_readable(path):
    """Admission probe only. The recognizer still verifies the opened weights before inference."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return False
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            return stat.S_ISREG(os.fstat(fd).st_mode)
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return False


def _weights_state(eff):
    for name, provider in eff.used_providers().items():
        if provider.weights:
            try:
                present = (weights_readable(provider.weights) if eff.offline else
                           os.path.isfile(provider.weights) or os.path.isdir(provider.weights))
            except (OSError, ValueError):
                present = False
            eff.weights_state[name] = "found" if present else "missing"


# ---- the no-file mode -------------------------------------------------------------------------------------------


def legacy_settings(environ, *, defer_key=False):
    """Today's variables, validated as today: a plain dict, or `LegacyInvalid` naming the variable."""
    key = environ.get("OPENAI_API_KEY", "") or ("deferred" if defer_key else "")
    pairs = {}
    for prefix in ("PAGE",):
        model, url = environ.get(f"MEMORY_OS_{prefix}_MODEL"), environ.get(f"MEMORY_OS_{prefix}_ENDPOINT")
        if not model and not url:
            pairs[prefix] = None
            continue
        try:
            pairs[prefix] = parse_pair(model, url, bool(key))
        except ValueError:
            raise LegacyInvalid(f"MEMORY_OS_{prefix}_MODEL" if not model or not MODEL_FORM.fullmatch(model)
                                else f"MEMORY_OS_{prefix}_ENDPOINT") from None
    language = environ.get("MEMORY_OS_VISUAL_LANGUAGE")
    if language is not None and language not in LANGUAGE_CODES:
        raise LegacyInvalid("MEMORY_OS_VISUAL_LANGUAGE")
    digest = environ.get("MEMORY_OS_ALLOWED_SHA256")
    numbers = environ.get("MEMORY_OS_ALLOWED_PAGES")
    restricted = environ.get("MEMORY_OS_RESTRICT_MODEL_ACCESS", "0")
    restriction = None
    if not (restricted == "0" and digest is None and numbers is None):
        if (restricted != "1" or not DIGEST_FORM.fullmatch(digest or "")
                or (numbers is None and pairs["PAGE"] is not None)
                or (numbers is not None and not re.fullmatch(r"[1-9][0-9]{0,3}(,[1-9][0-9]{0,3}){0,15}", numbers))):
            raise LegacyInvalid("MEMORY_OS_RESTRICT_MODEL_ACCESS")
        approved = environ.get("MEMORY_OS_ALLOWED_MODEL")
        if not approved or any(p and (p[0] != approved or p[1] != OPENAI_BASE) for p in pairs.values()):
            raise LegacyInvalid("MEMORY_OS_ALLOWED_MODEL")
        restriction = {"digest": digest, "pages": frozenset(map(int, numbers.split(","))) if numbers else frozenset(),
                       "model": approved}
    return {"page": pairs["PAGE"], "language": language, "restriction": restriction, "key_present": bool(key)}


def retired_variables(environ, *, file_mode):
    """The retired variables that are set, as `(job, variable)` (SPEC-099, B4): they are ignored and named at start.
    With a file only `MEMORY_OS_TEXT_*` is ignored; the others are refused (`legacy_variable_with_file`)."""
    found = [("enrich_text", name) for name in RETIRED_TEXT_VARIABLES if environ.get(name)]
    if not file_mode:
        found += [(job, name) for job, name in RETIRED_FILELESS_VARIABLES
                  if name in environ and not (name in ZERO_IS_UNSET and environ[name] == "0")]
    return found


def _legacy_effective(environ, defer_key=False):
    settings = legacy_settings(environ, defer_key=defer_key)
    eff = Effective(legacy=settings)
    page = settings["page"]
    providers, jobs = {}, {}

    def add(provider_name, pair):
        https = pair[2]
        providers[provider_name] = Provider(provider_name, "chat-completions", "undeclared", base_url=pair[1],
                                            key_ref={"env": "OPENAI_API_KEY"} if https else None)
        return Job(provider_name, "configured", provider_name, pair[0], origin="env")

    jobs["read_pages"] = (replace(add("legacy_page", page), name="read_pages", language=settings["language"])
                          if page else Job("read_pages", "not_configured", origin="built_in",
                                           reason="model_not_configured", language=settings["language"]))
    whisper = environ.get("MEMORY_OS_WHISPER_MODEL")
    if whisper:
        providers["env_whisper"] = Provider("env_whisper", "whisper-cpp", "local", weights=whisper,
                                            gpu=environ.get("MEMORY_OS_WHISPER_GPU") == "1")
        jobs["recognize_speech"] = Job("recognize_speech", "configured", "env_whisper", None, origin="env")
    else:
        jobs["recognize_speech"] = Job("recognize_speech", "not_configured", reason="model_not_configured")
    jobs["embed"] = Job("embed", "not_configured", reason="model_not_configured")
    jobs["rerank"] = Job("rerank", "not_configured", reason="model_not_configured")
    jobs.update({name: Job(name, "not_configured", reason="model_not_configured") for name in HARNESS_JOBS})
    jobs["extract_graph"] = Job("extract_graph", "not_configured", reason="model_not_configured")
    jobs["extract_graph_harness"] = Job("extract_graph_harness", "not_configured", reason="model_not_configured")
    jobs[ANSWER_JOB] = Job(ANSWER_JOB, "not_configured", reason="model_not_configured")
    eff.providers, eff.jobs = providers, {name: jobs[name] for name in JOBS}
    eff.retired_variables = retired_variables(environ, file_mode=False)
    touched = any(j.state == "configured" for j in jobs.values()) or any(
        name in environ for name in VARIABLES_REPLACED_BY_FILE + ("MEMORY_OS_VISUAL_LANGUAGE",))
    eff.origin = "env" if touched else "built_in"
    return eff


def _legacy_env_names(eff):
    return ["OPENAI_API_KEY"] if any(p.key_ref for p in eff.used_providers().values()) else []


# ---- loading ----------------------------------------------------------------------------------------------------


def configured_path(environ, config_path=None):
    return config_path if config_path is not None else (environ.get(CONFIG_VARIABLE) or None)


def _offline_environment(environ, path):
    if environ[OFFLINE] != "1":
        return Reason("override_invalid", variable=OFFLINE)
    if not path:
        return Reason("config_file_missing")
    if (not os.path.isabs(path) or "\x00" in os.fspath(path)
            or (CONFIG_VARIABLE in environ and environ[CONFIG_VARIABLE] != os.fspath(path))):
        return Reason("override_invalid", variable=CONFIG_VARIABLE)
    for variable in (*VARIABLES_REPLACED_BY_FILE, *RETIRED_TEXT_VARIABLES,
                     "MEMORY_OS_PAGE_MODEL", "MEMORY_OS_PAGE_ENDPOINT", "MEMORY_OS_VISUAL_LANGUAGE",
                     "MEMORY_OS_WHISPER_MODEL", "MEMORY_OS_WHISPER_GPU", "MEMORY_OS_DSH_PROFILE",
                     "MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS", "MEMORY_OS_GRANITE_WEIGHTS",
                     "MEMORY_OS_GRANITE_PYTHON", "MEMORY_OS_DOCLING_TOKENIZER", "MEMORY_OS_DOCLING_PYTHON",
                     "MEMORY_OS_T325_DIRECTORY", "MEMORY_OS_T325_TOKENIZER", "MEMORY_OS_T325_PYTHON",
                     *(name for name, _ in SEARCH_VARIABLES)):
        if variable in environ:
            return Reason("override_invalid", variable=variable)
    return None


def _offline_policy(eff, data):
    """After ordinary validation, before any overrides, key lookups or weights probes."""
    if eff.layer != "owner":
        return Reason("layer_invalid", "instance.layer")
    for name, provider in eff.providers.items():
        path = render_path("providers", name)
        if provider.locality != "local":
            return Reason("job_must_be_local", path)
        if provider.forwards_to is not None:
            return Reason("forwards_to_invalid", path)
        if provider.key_ref is not None:
            return Reason("key_on_local_provider", path)
        if provider.protocols == ("whisper-cpp",):
            continue
        if provider.protocols != ("messages",):
            return Reason("protocol_unsupported", path)
        if not provider.loopback or urlsplit(provider.base_url).scheme != "http":
            return Reason("endpoint_invalid", path)

    if eff.jobs["recognize_speech"].state != "configured":
        return Reason("field_missing", "jobs.recognize_speech")
    if eff.jobs["harness_generate"].mcp_enrich_again:
        return Reason("job_layer_not_allowed", "jobs.harness_generate.mcp_enrich_again")
    if eff.retired:
        return Reason("job_retired", render_path("jobs", eff.retired[0]))
    recipients = {}
    for job in eff.configured():
        if job.name == "recognize_speech":  # _fits and _build_jobs require one local whisper-cpp
            continue
        if job.name not in HARNESS_ROUTE_JOBS:
            return Reason("job_layer_not_allowed", render_path("jobs", job.name))
        recipient = harness_recipient(eff, job.name)
        if recipient.get("free") is not True:
            return Reason("job_protocol_mismatch", render_path("jobs", job.name))
        recipients[job.name] = recipient
    if recipients.get("harness_generate") != recipients.get("harness_review"):
        return Reason("job_layer_not_allowed", "jobs.harness_review")
    for rule in eff.rules:
        # Inspect the original list: a repeated digest could otherwise hide an earlier page selector.
        if (rule.layers != ("owner",) or rule.sources != "listed" or not rule.models
                or eff.providers[rule.to].protocol != "messages"
                or any("pages" in item for item in data["egress"][rule.index]["listed"])):
            return Reason("egress_rule_invalid", render_path("egress", rule.index))
    return None


def _local_only_state(environ):
    """`(on, problem)` of `KOS_LOCAL_MODELS_ONLY`. The loader's callers do not all hand it the whole environment (the graph passes the
    models file's name only), so the process environment is read as well; the setting is on when either holds `1`, and a value
    other than `1` in either refuses the start: a typing error must not open the cloud."""
    values = [source[LOCAL_ONLY] for source in (environ, os.environ) if LOCAL_ONLY in source]
    if not values:
        return False, None
    if any(value != "1" for value in values):
        return False, Reason("override_invalid", variable=LOCAL_ONLY)
    return True, None


def _local_only_errors(eff):
    """Every provider of the result must be declared `local` and on loopback, or a local runtime, used by a job or not. A `cloud`
    provider (a forwarding proxy on loopback too) and a provider with no declared locality (a page model given by variables) are not."""
    found = []
    for name, provider in eff.providers.items():
        if provider.locality == "local" and (provider.runtime or provider.loopback):
            continue
        found.append(Reason("cloud_forbidden", config_path=render_path("providers", name) if eff.file_mode else None, provider=name))
    return found


def load(environ, *, config_path=None, keys="resolve", embed_only=False):
    """The effective configuration of `environ`.

    `keys` is `resolve` (key values are read, for `serve`), `check` (presence only), `defer` (an `env` key is only
    listed) or `skip` (no key check). A refused configuration comes back with `errors` filled, never as an exception.
    `embed_only` (search's call): with no file, only `SEARCH_EMBEDDING_MODEL` is read, so a fault in a variable of
    another job cannot refuse the embedder.
    """
    path = configured_path(environ, config_path)
    offline = OFFLINE in environ
    text_only = TEXT_POLICY in environ
    if text_only and not offline:
        return Effective(origin="file", errors=[Reason("override_invalid", variable=TEXT_POLICY)])
    if offline and (problem := _offline_environment(environ, path)):
        return Effective(origin="file", errors=[problem], offline=True)
    raw = None
    if path:
        raw, problem = _read_file(path)
        if problem == "absent":
            if offline or config_path is not None:
                # A path named on purpose (`--config`) that names nothing is a mistake, not the no-file mode.
                return Effective(origin="file", errors=[Reason("config_file_missing")])
            raw = None
        elif problem is not None:
            return Effective(origin="file", errors=[problem])
    if raw is None:
        try:
            eff = _legacy_effective({name: value for name, value in environ.items() if name in ("SEARCH_EMBEDDING_MODEL", "SEARCH_RERANKER_MODEL")}
                                    if embed_only else environ, defer_key=keys == "defer")
        except LegacyInvalid as error:
            return Effective(origin="env", errors=[Reason("override_invalid", variable=error.variable)])
        _apply_embed(eff, environ)
        eff.local_only, problem = _local_only_state(environ)
        if problem is not None:
            return Effective(origin="env", errors=[problem])
        if eff.local_only:
            eff.errors = [*eff.errors, *_local_only_errors(eff)]
        if keys != "skip" and not eff.errors:
            _resolve_keys_legacy(eff, environ, keys)
        _weights_state(eff)
        return eff
    sha = hashlib.sha256(raw).hexdigest()
    if text_only and sha != environ[TEXT_POLICY]:
        return Effective(origin="file", errors=[Reason("override_invalid", variable=TEXT_POLICY)], offline=True)
    name = "(private)" if offline else os.path.basename(path)
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return Effective(origin="file", file_name=name, config_sha256=sha, errors=[Reason("config_unparsable")])
    except tomllib.TOMLDecodeError as error:
        return Effective(origin="file", file_name=name, config_sha256=sha,
                         errors=[Reason("config_unparsable", line=_toml_line(error))])
    shape = _shape(data)
    errors = list(shape.errors)
    jobs, bad_jobs = _build_jobs(shape, errors)
    _egress_rule_errors(shape, shape.providers, errors)
    bad_providers = {n for n, p in shape.providers.items() if p.bad}
    _job_egress_errors(jobs, shape.providers, shape.rules, shape.layer, bad_jobs, errors,
                       bad_providers=bad_providers | {e.config_path.split(".")[1] for e in errors
                                                      if e.reason == "customer_layer_cloud" and e.config_path
                                                      and e.config_path.startswith("providers.")
                                                      and len(e.config_path.split(".")) == 2})
    eff = Effective(origin="file", file_name=name, path=os.path.abspath(path), config_sha256=sha, layer=shape.layer, version=shape.version,
                    providers=dict(shape.providers), jobs=jobs, rules=shape.rules, retired=list(shape.retired),
                    retired_variables=retired_variables(environ, file_mode=True))
    if offline:
        eff.offline = True
        eff.text_only = text_only
        if text_only and (set(shape.providers) != {"asr"} or set(data.get("jobs", {})) != {"recognize_speech"}
                          or shape.rules):
            errors.append(Reason("override_invalid", variable=TEXT_POLICY))
        if not errors and (problem := _offline_policy(eff, data)):
            errors.append(problem)
        eff.errors = errors
        if not errors:
            _weights_state(eff)
        return eff  # Keyless, file only. Never apply a legacy environment or resolve keys.
    _apply_environment(environ, eff, bad_jobs, errors)
    eff.errors = errors
    if not errors:
        _apply_embed(eff, environ)
    eff.local_only, problem = _local_only_state(environ)
    if problem is not None:
        errors.append(problem)
    elif eff.local_only:
        errors.extend(_local_only_errors(eff))      # after every present refusal, before any key is read
    if keys != "skip" and not errors:
        _resolve_keys(eff, environ, keys)
    _weights_state(eff)
    return eff


def _apply_embed(eff, environ):
    """`SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL` set the weights of `embed` and `rerank`, or make a local
    `env_embed` / `env_rerank` provider (a job on an HTTP provider is refused earlier: `override_provider_mismatch`)."""
    for variable, job_name in SEARCH_VARIABLES:
        weights = environ.get(variable)
        if not weights or "\x00" in weights:
            continue
        current = eff.jobs.get(job_name)
        provider = eff.providers.get(current.provider) if current is not None and current.state == "configured" else None
        if provider is not None and provider.http:
            continue
        other = eff.jobs.get("rerank" if job_name == "embed" else "embed")
        if provider is not None and other is not None and other.state == "configured" and other.provider == provider.name:
            provider = None   # one runtime provider serves both jobs: this variable changes only its own job
        name = "env_embed" if job_name == "embed" else "env_rerank"
        provider = (replace(provider, weights=weights) if provider is not None
                    else Provider(name, "sentence-transformers", "local", weights=weights))
        eff.providers[provider.name] = provider
        eff.jobs[job_name] = Job(job_name, "configured", provider.name, None, origin="env",
                                 uses=((provider.name, None),))
        if eff.file_mode:
            eff.overrides = [*eff.overrides, variable]
            eff.override_jobs += 1


def _resolve_keys_legacy(eff, environ, mode):
    for name, provider in eff.used_providers().items():
        if provider.key_ref:
            value = environ.get("OPENAI_API_KEY", "")
            eff.key_state[name] = ("env", "deferred" if mode == "defer" else ("found" if value else "missing"))
            if value and mode == "resolve":
                eff.keys[name] = value
        else:
            eff.key_state[name] = ("none", "none")


# ---- run-time policy --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    allowed: bool
    pages: frozenset | None = None     # None: every ordinal

    def allows_ordinal(self, ordinal):
        return self.allowed and (self.pages is None or ordinal in self.pages)


class Policy:
    """Egress and transcript consent of a file's rules, judged per request."""

    def __init__(self, eff):
        self.layer = eff.layer
        self.providers = eff.providers
        self.rules = [r for r in eff.rules if not r.bad]

    def decide(self, provider_name, material, model, digest):
        provider = self.providers.get(provider_name)
        if provider is None or not _is_cloud(provider):
            return Decision(True)
        target = _target(self.providers, provider_name)
        limits, matched = [], False
        for rule in self.rules:
            if not _rule_could_match(rule, self.providers, provider_name, self.layer, material, model):
                continue
            if rule.sources == "all":
                return Decision(True)
            if digest in (rule.listed or {}):
                entry = rule.listed[digest]
                if entry is None:
                    return Decision(True)
                matched = True
                limits.append(entry)
        if not matched:
            return Decision(False)
        return Decision(True, frozenset().union(*limits))

    def transcript_consent(self, provider_name, model, digest):
        for rule in self.rules:
            if not _rule_could_match(rule, self.providers, provider_name, self.layer, "transcripts", model):
                continue
            if rule.sources == "all" or digest in (rule.listed or {}):
                return True
        return False


    def transcript_digests(self, provider_name, model):
        """The digests of the recordings that rules of the file name for exactly this recipient, model and layer, by the matching
        of `transcript_consent` (SPEC-327 B5, DEC-446), as a sorted list. Only a local recipient has any: a cloud answer or reranker
        needs a rule for all sources. A rule for all sources lists nothing: its flag already says it."""
        provider = self.providers.get(provider_name)
        if provider is None or _is_cloud(provider):
            return []
        found = set()
        for rule in self.rules:
            if rule.sources == "all" or not _rule_could_match(rule, self.providers, provider_name, self.layer, "transcripts", model):
                continue
            found.update(digest for digest in (rule.listed or {}) if isinstance(digest, str) and _DIGEST.fullmatch(digest))
        return sorted(found)


def _job_rule_matches(eff, rule, job, material):
    """Whether `rule` could let the material of `job` go to its provider: the answer job's own matcher, else the common one."""
    if job.name in CHILD_CHAT_JOBS:
        return _answer_rule_matches(rule, job, eff.providers, eff.layer)
    return not rule.bad and _rule_could_match(rule, eff.providers, job.provider, eff.layer, material, job.model)


def egress_summary(eff, job):
    """`(egress, listed)` of a configured job: `all`, `listed`, `local`, `none` or `unrestricted`."""
    provider = eff.provider_of(job)
    if provider is None:
        return None, None
    if not eff.file_mode:
        if eff.legacy and eff.legacy["restriction"] is not None and job.name == "read_pages":
            return "listed", 1
        return "unrestricted", None
    if not _is_cloud(provider):
        return "local", None
    material = MATERIAL_OF.get(job.name)
    rules = [r for r in eff.rules if _job_rule_matches(eff, r, job, material)]
    if not rules:
        return "none", None
    if any(r.sources == "all" for r in rules):
        return "all", None
    return "listed", sum(len(r.listed or {}) for r in rules)


# ---- the answer of `config check` -------------------------------------------------------------------------------


def env_names(eff):
    if not eff.file_mode:
        return _legacy_env_names(eff)
    names = set()
    for provider in eff.used_providers(pipeline_only=True).values():
        if provider.key_ref and "env" in provider.key_ref:
            name = provider.key_ref["env"]
            if not (name.startswith(REFUSED_ENV_PREFIXES) or name in REFUSED_ENV_NAMES):
                names.add(name)
    return sorted(names)


def models_of(eff):
    seen = []
    for job in eff.configured():
        if job.model and job.model not in seen:
            seen.append(job.model)
    return seen


def job_protocol(name, provider):
    """The protocol a job uses on its provider."""
    if name in SEARCH_JOBS:
        return provider.protocol if provider.runtime else SEARCH_PROTOCOL[name]
    if name in HARNESS_ROUTE_JOBS and provider is not None and provider.speaks("messages"):
        return "messages"
    return "whisper-cpp" if name == "recognize_speech" else "chat-completions"


def _material_list(name):
    """What a job sends, as a list: `[]` for the job that sends nothing out (`recognize_speech`)."""
    material = MATERIAL_OF.get(name)
    return [] if material is None else [material] if isinstance(material, str) else list(material)


def _job_rules(eff, job, provider, leaf_at):
    """Positions in the check's `leaves` of the egress rules that could match a configured cloud job (SPEC-092)."""
    if not eff.file_mode or not leaf_at or provider is None or not _is_cloud(provider):
        return []
    material = MATERIAL_OF.get(job.name)
    if material is None:
        return []
    return [leaf_at[id(rule)] for rule in eff.rules if id(rule) in leaf_at and _job_rule_matches(eff, rule, job, material)]


def _job_row(eff, job, leaf_at=None):
    row = {"job": job.name, "state": job.state, "provider": None, "model": None, "protocol": None,
           "locality": None, "key_source": None, "key": None, "weights": None, "request": None,
           "request_sha256": None, "egress": None, "listed": None, "same_as": job.same_as, "origin": job.origin,
           "reason": None, "material": _material_list(job.name), "rules": []}
    if job.name == "extract_graph_harness":
        row["app_spend_cap"] = job.app_spend_cap   # the number the file gives, whatever the job's state, else null
    if job.name in HARNESS_JOBS:
        # SPEC-113 (Q-070): the file's names go wherever the file's text goes (its transcript, for a recording), under the same rule;
        # they are no material of their own.
        row["names_with"] = "text"
    if job.name == "harness_generate":
        row["mcp_enrich_again"] = job.mcp_enrich_again       # whatever the job's state (SPEC-114)
        row["mcp_spend_per_day"] = job.mcp_spend_per_day if job.mcp_enrich_again else None
    if job.name == ANSWER_JOB:
        caps = job.answer_caps if job.state == "configured" and job.answer_caps else (None, None)
        row["cap_answer"], row["cap_day"] = caps   # USD per answer and per day (SPEC-091), null when the job is not configured
    if job.state != "configured":
        row["reason"] = job.reason or ("off" if job.state == "off" else "model_not_configured")
        return row
    provider = eff.provider_of(job)
    row.update(provider=job.provider, model=job.model, protocol=job_protocol(job.name, provider),
               locality=provider.locality)
    source, state = eff.key_state.get(job.provider, ("none", "none"))
    if provider.http:
        row.update(key_source=source if provider.key_ref else "none", key=state if provider.key_ref else "none")
    if provider.weights:
        row["weights"] = eff.weights_state.get(job.provider)
    row["request"], row["request_sha256"] = job.request, request_digest(job.request)
    row["egress"], row["listed"] = (("local", None) if provider.locality == "local"
                                    else egress_summary(eff, job))
    row["rules"] = _job_rules(eff, job, provider, leaf_at)
    return row


def harness_media_allowed(eff, profile=None):
    """Whether media may go to the Harness (SPEC-081, amendments 10 and 11). The one place of this test: `describe_routes`
    calls it, and so does the worker's `_harness_media` (without a profile). It answers yes for a file-mode instance of
    layer `synthetic`, whatever the profile, and for one of layer `owner` only when the profile is exactly `owner`."""
    if eff is None or not eff.file_mode:
        return False
    return eff.layer == "synthetic" or (eff.layer == "owner" and profile == "owner")


def describe_routes(eff, environ):
    """The routes `door_steps.describe` takes (SPEC-099, B2): text `harness` | `none`, media `harness` | `none`. The Harness
    whenever the profile variable is present (media: and the layer admits it), whatever its jobs' state."""
    profile = environ.get("MEMORY_OS_DSH_PROFILE")
    return {"text": "harness" if profile is not None else "none",
            "media": "harness" if profile is not None and harness_media_allowed(eff, profile) else "none"}


def report(eff, *, defer_env_keys=False, environ=None):
    """The `--json` object of `config check`."""
    leaves, consents, leaf_at = [], [], {}
    for rule in eff.rules:
        target = eff.providers.get(rule.to)
        if rule.bad or target is None or target.bad:
            continue
        entry = {"to": rule.to, "layers": list(rule.layers), "models": list(rule.models) if rule.models else None,
                 "sources": rule.sources, "listed": len(rule.listed) if rule.listed else None,
                 "recorded": None if eff.offline else rule.recorded}
        if target.locality == "cloud" and not target.loopback:
            leaf_at[id(rule)] = len(leaves)
            leaves.append({**entry, "material": list(rule.material)})
        elif target.locality == "local":
            consents.append(entry)
    jobs = [_job_row(eff, eff.jobs[name], leaf_at) for name in JOBS] if eff.jobs else []
    leaving = any(j.state == "configured" and eff.providers.get(j.provider) is not None
                  and _is_cloud(eff.providers[j.provider]) for j in eff.jobs.values())
    return {
        "version": 1, "valid": eff.valid, "origin": eff.origin, "config_sha256": eff.config_sha256,
        "layer": eff.layer, "local_only": eff.local_only, "routes": describe_routes(eff, os.environ if environ is None else environ),
        "jobs": jobs, "leaves": leaves, "consents": consents, "nothing_leaves": eff.valid and not leaving,
        "env_overrides": list(eff.overrides), "env_names": env_names(eff) if eff.valid else [],
        "models": models_of(eff) if eff.valid else [],
        "models_configured": (eff.jobs["read_pages"].state == "configured"
                              or all(eff.jobs[n].state == "configured" for n in HARNESS_JOBS))
        if eff.valid and eff.jobs else False,
        "waiting_keys": waiting_keys(eff) if eff.valid else [],
        "errors": [error.as_json() for error in eff.errors]}


REASON_WORDS = {
    "model_not_configured": "no model is set",
    "speech_text_not_authorized": "no rule names transcripts",
    "egress_not_allowed": "no rule lets the material go",
    "off": "switched off",
    "job_retired": "the earlier Enrich was removed; Harness passes is the only Enrich",
}


def request_words(request):
    """Request parameters in words: `reasoning: enabled false; provider: order x, allow_fallbacks false`."""
    def shown(value):
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, list):
            return "/".join(str(item) for item in value)
        return str(value)

    parts = []
    for key, value in request.items():
        if isinstance(value, dict):
            parts.append(f"{key}: " + ", ".join(f"{name} {shown(item)}" for name, item in value.items()))
        else:
            parts.append(f"{key} {shown(value)}")
    return "(" + " | ".join(parts) + ")"


def place_words(place):
    """Where a key is expected, in words."""
    if place["source"] == "file":
        return f"file {place['path']}, name {place['name']}"
    if place["source"] == "keychain":
        return f"Keychain entry {place['service']}, account {place['account']}"
    return f"variable {place['name']}"


def waiting_words(row):
    """What a person does about a key that `config check` finds not usable, and how the jobs go on: the words of the Models page."""
    if row["place"]["source"] == "env":
        return "Set it and start the app again."
    others = [job for job in row["jobs"] if job not in GRAPH_JOBS]
    return " ".join(filter(None, (
        "The key's file is not used: it must be an ordinary file, not a link, that belongs to you and that only you can read (chmod 600)."
        if row["reason"] == "key_file_unsafe" else "",
        "Start the graph again once the key is there." if not others else "They go on by themselves once the key is there"
        + (", but not the graph: start it again yourself." if len(others) < len(row["jobs"]) else "."),
        "Files already described keep their unread pictures until Retry now." if "read_pages" in row["jobs"] else "")))


def render_words(eff, answer):
    """The words of `config check`: no key, weights path or base URL; a key's place only when the key is not there."""
    lines = []
    if eff.file_mode and eff.config_sha256:
        lines.append(f"Models file: {eff.file_name} (sha256 {eff.config_sha256})" + (f", layer {eff.layer}" if eff.layer else ""))
    elif eff.origin == "file":
        lines.append("Models file: could not be read")
    else:
        lines.append(f"No models file: settings come from {'variables' if eff.origin == 'env' else 'nothing'}"
                     f" (origin {eff.origin})")
    if eff.local_only:
        lines.append("Cloud models: forbidden on this instance")
    if eff.overrides:
        lines.append("Overridden by variables: " + ", ".join(eff.overrides))
    for name in eff.retired:
        lines.append(f"  {name}: retired and ignored ({REASON_WORDS['job_retired']})")
    for job, variable in eff.retired_variables:
        lines.append(f"  {job}: retired and ignored, variable {variable} has no effect ({REASON_WORDS['job_retired']})")
    for row in answer["jobs"]:
        name = row["job"]
        if row["state"] == "off":
            lines.append(f"  {name}: off")
        elif row["state"] == "not_configured":
            reason = row["reason"]
            lines.append(f"  {name}: not run \u2014 {reason} ({REASON_WORDS.get(reason, reason)})")
        else:
            subject = f"{row['provider']}" + (f" / {row['model']}" if row["model"] else "")
            parts = [subject, row["locality"] if row["locality"] != "local" else "stays here"]
            if name in SEARCH_JOBS:
                parts.insert(1, f"protocol {row['protocol']}")
            if row["key"] and row["key"] != "none":
                parts.append(f"key from {row['key_source']}: {row['key']}")
            if row["weights"]:
                parts.append(f"weights: {row['weights']}")
            if row["request"]:
                parts.append("request " + request_words(row["request"]))
            if name == ANSWER_JOB and row.get("cap_answer") is not None:
                parts.append(f"caps {row['cap_answer']} per answer, {row['cap_day']} per day")
            if row["same_as"]:
                parts.append(f"same as {row['same_as']}")
            egress = row["egress"] + (f" {row['listed']}" if row["listed"] else "")
            parts += [f"egress: {egress}", f"origin: {row['origin']}"]
            if row.get("names_with"):
                parts.append(f"the file's names go with the {row['names_with']}")
            lines.append(f"  {name}: " + "; ".join(parts))
    if not eff.valid:
        lines.append("Configuration not valid: what leaves this Mac was not judged.")
    elif answer["nothing_leaves"]:
        lines.append("Nothing leaves this Mac.")
    else:
        lines.append("What leaves this Mac:")
        for item in answer["leaves"]:
            lines.append("  to " + item["to"] + ": " + ", ".join(item["material"]) + "; layers " + ", ".join(item["layers"])
                         + "; models " + (", ".join(item["models"]) if item["models"] else "any model") + "; sources "
                         + (f"listed {item['listed']}" if item["sources"] == "listed" else "all")
                         + (f"; recorded: {item['recorded']}" if item["recorded"] else ""))
        if not answer["leaves"]:
            lines.append("  (jobs on providers with no declared locality send to their endpoint; no rule limits them)")
    for item in answer["consents"]:
        lines.append("Transcript consent to local provider " + item["to"] + ": layers " + ", ".join(item["layers"])
                     + "; sources " + (f"listed {item['listed']}" if item["sources"] == "listed" else "all")
                     + (f"; recorded: {item['recorded']}" if item["recorded"] else ""))
    for row in answer["waiting_keys"]:
        lines.append(f"WAITING for a key, {row['provider']}: {place_words(row['place'])} ({row['reason']}); jobs: "
                     + ", ".join(row["jobs"]) + ". " + waiting_words(row))
    for error in eff.errors:
        extra = "".join(f" {k}={v}" for k, v in (("path", error.config_path), ("variable", error.variable),
                                                 ("line", error.line)) if v is not None)
        lines.append(f"ERROR {error.reason}{extra}")
    return lines


# ---- the log ----------------------------------------------------------------------------------------------------


def _trace(importance, function, block, operation, /, **facts):
    details = " ".join(f"{key}={value}" for key, value in facts.items())
    logger.log(logging.ERROR if importance == 10 else logging.INFO,
               "[IMP:%d][%s][%s] operation=%s %s", importance, function, block, operation, details)


def log_loaded(eff, operation, function="config"):
    cloud = sum(1 for j in eff.configured() if j.provider in eff.providers and _is_cloud(eff.providers[j.provider]))
    _trace(8, function, "MODEL_CONFIG_LOADED", operation, origin=eff.origin, config_sha256=eff.config_sha256 or "-",
           **({"config_version": eff.version} if eff.file_mode else {}), layer=eff.layer or "-",
           jobs=len(eff.configured()), cloud_jobs=cloud, env_overrides=eff.override_jobs,
           **({"local_only": 1} if eff.local_only else {}))


def log_jobs(eff, operation, function="start"):
    for name in eff.retired:
        _trace(8, function, "MODEL_JOB_NOT_CONFIGURED", operation, job=name, reason="job_retired")
    for job, variable in eff.retired_variables:
        _trace(8, function, "MODEL_JOB_NOT_CONFIGURED", operation, job=job, variable=variable,
               reason="job_retired", origin="env")
    for job in eff.jobs.values():
        if job.name in OTHER_MODULE_JOBS and not eff.file_mode:
            continue   # search's jobs are reported from the file only
        if job.state == "configured":
            provider = eff.provider_of(job)
            source = (eff.key_state.get(job.provider, ("none", "none"))[0] if provider.key_ref else "none")
            egress, _ = (("local", None) if provider.locality == "local" else egress_summary(eff, job))
            _trace(8, function, "MODEL_JOB_CONFIGURED", operation, job=job.name, provider=job.provider,
                   model=job.model or "-", locality=provider.locality, key_source=source, egress=egress,
                   same_as=job.same_as or "-", request_params=len(job.request or {}),
                   request_sha256=request_digest(job.request) or "-", origin=job.origin)
        else:
            _trace(8, function, "MODEL_JOB_NOT_CONFIGURED", operation, job=job.name,
                   reason=job.reason or ("off" if job.state == "off" else "model_not_configured"))


def log_waiting(eff, operation, function="start"):
    """Say which providers' jobs wait for a key: codes and a count, never the place."""
    for row in waiting_keys(eff):
        _trace(9, function, "MODEL_KEY_WAITING", operation, reason=row["reason"], provider=row["provider"],
               key_source=row["place"]["source"], jobs=len(row["jobs"]))


def log_refused(errors, operation, function="config"):
    for error in errors:
        facts = {"reason": error.reason}
        for key, value in (("config_path", error.config_path), ("variable", error.variable), ("line", error.line),
                           ("job", error.job), ("provider", error.provider)):
            if value is not None:
                facts[key] = value
        _trace(10, function, "MODEL_CONFIG_REFUSED", operation, **facts)


# ---- search's call ----------------------------------------------------------------------------------------------


class ResolvedKey:
    """A key given to the search child: it prints as `<key>`; only the explicit `value()` reads it."""

    __slots__ = ("_value",)

    def __init__(self, value):
        object.__setattr__(self, "_value", value)

    def value(self):
        return self._value

    def __repr__(self):
        return "<key>"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("a key is not serialised")

    def __getstate__(self):
        raise TypeError("a key is not serialised")

    def __setattr__(self, name, value):
        raise AttributeError("a key is not changed")


def _search_job(environ, name):
    """The `embed` or `rerank` job for search, or `{"refused": REASON}`; never raises."""
    try:
        eff = load(environ, keys="skip", embed_only=True)
        if eff.errors:
            return {"refused": eff.errors[0].reason}
        job = eff.jobs.get(name)
        if job is None or job.state != "configured":
            return {"refused": "model_not_configured"}
        provider = eff.providers[job.provider]
        if provider.runtime:
            return {"provider": job.provider, "protocol": "sentence-transformers", "weights": provider.weights,
                    "origin": job.origin, "locality": "local"}
        found = {"provider": job.provider, "protocol": SEARCH_PROTOCOL[name], "base_url": provider.base_url,
                 "model": job.model, "request": dict(job.request) if job.request else None,
                 "locality": provider.locality, "origin": job.origin}
        if name == "rerank":
            found["transcripts"] = _rerank_transcripts(eff, job, provider)   # SPEC-106, Part 4: speech passages may go
            found["transcripts_listed"] = Policy(eff).transcript_digests(job.provider, job.model)   # SPEC-327 B5
        return found
    except Exception:
        return {"refused": "config_unreadable"}


def _wire(provider):
    """The three provider fields a chat client needs (SPEC-064, sixth amendment): the session header and the allowance path or
    None, the settled-cost path defaulted to `usage.cost`; as the dotted text, never a key."""
    return {"session_header": provider.session_header, "settled_cost": provider.settled_cost or DEFAULT_SETTLED_COST,
            "drawn_allowance": provider.drawn_allowance}


def harness_route(environ, name):
    """`harness_recipient` over one load of the models file named by `environ`: the loader the graph uses, once per command.
    Enrich never calls it per description: `serve` takes each job's recipient from its start-time load (`ModelRoles`)."""
    try:
        eff = load(environ, keys="skip", embed_only=True)
    except Exception:
        return {"refused": "route_refused"}
    return harness_recipient(eff, name)


def harness_recipient(eff, name):
    """The recipient of a Harness job in a loaded configuration (SPEC-064, sixth amendment), or `{"refused": "route_refused"}`; a pure
    function of `eff`: never reads the file, never raises, never logs.

    `name` is `harness_generate`, `harness_review` or `extract_graph_harness`. Admitted when the job is configured on a `cloud`
    provider with no `forwards_to`, with one `use` entry, and one of two branches holds: the pinned one (exactly OpenRouter's route
    with the name's pinned table and none of the three provider fields) or the declared one (an `https` provider that is not
    OpenRouter's host, with its own `settled_cost` and no `request`). Egress, consent and key are judged by their own calls.
    """
    refused = {"refused": "route_refused"}
    try:
        if name not in HARNESS_ROUTE_JOBS:
            return refused
        if eff.errors:
            return refused
        job = eff.jobs.get(name)
        if job is None or job.state != "configured" or job.bad or len(job.uses) != 1:
            return refused
        provider = eff.providers.get(job.provider)
        if (provider is not None and not provider.bad and provider.http and provider.locality == "local"
                and provider.loopback and not provider.forwards_to and provider.base_url):
            # The local branch (seventh amendment): a model on this Mac, by its address, key and model id, like a cloud one.
            # Nothing leaves loopback, it reports no cost and is settled at 0; no upstream pin and no request table.
            parts = urlsplit(provider.base_url)
            # http only: the broker's container reaches the Mac by Docker's host name, which no local certificate names; and the
            # broker always speaks Anthropic Messages, so the provider must declare `messages`.
            if job.request or not job.model or parts.scheme != "http" or not provider.speaks("messages"):
                return refused
            wire = _wire(provider)
            return {"provider": provider.name, "scheme": "http", "host": parts.hostname, "port": parts.port or 80,
                    "path": parts.path.rstrip("/") + "/messages", "model": job.model, "upstream_pin": False,
                    "session_header": wire["session_header"], "settled_cost": ["cost"], "drawn_allowance": None,
                    "free": True}
        if (provider is None or provider.bad or not provider.http or provider.locality != "cloud" or provider.forwards_to
                or not provider.base_url):
            return refused
        parts = urlsplit(provider.base_url)
        bare = provider.base_url.rstrip("/")
        declares = (provider.session_header, provider.settled_cost, provider.drawn_allowance)
        if bare == OPENROUTER_BASE:
            if (any(declares) or job.model != "deepseek/deepseek-v4.1-flash"
                    or job.request != HARNESS_PINNED_REQUEST[name]):
                return refused
            pin = True
        else:
            if (parts.scheme != "https" or parts.hostname == OPENROUTER_HOST or parts.port not in (None, 443)
                    or not provider.settled_cost or provider.settled_cost == DEFAULT_SETTLED_COST
                    or job.request or job.model not in HARNESS_MODELS):
                return refused
            pin = False
        wire = _wire(provider)
        return {"provider": provider.name, "scheme": "https", "host": parts.hostname, "port": 443,
                "path": parts.path.rstrip("/") + "/messages", "model": job.model, "upstream_pin": pin,
                "session_header": wire["session_header"],
                "settled_cost": wire["settled_cost"].split(".")[1:],
                "drawn_allowance": wire["drawn_allowance"].split(".")[1:] if wire["drawn_allowance"] else None,
                "free": False}
    except Exception:
        return refused


def extract_graph_job(environ, name="extract_graph"):
    """The `extract_graph` job (or, by `name`, `extract_graph_harness`, SPEC-089) for the graph module (SPEC-069), or `{"refused": REASON}`; never raises.

    A chat job on the `chat-completions` protocol, material `text`. It is judged like every chat job: a cloud provider
    needs an egress rule for `text`, and a customer instance refuses every cloud provider (`customer_layer_cloud`).
    """
    try:
        eff = load(environ, keys="skip", embed_only=True)
    except Exception:
        return {"refused": "config_unreadable"}
    return graph_job_of(eff, name)


def graph_job_of(eff, name="extract_graph"):
    """`extract_graph_job` over a loaded configuration: a pure function of `eff`, never raising."""
    try:
        if eff.errors:
            return {"refused": eff.errors[0].reason}
        if name not in GRAPH_JOBS:
            return {"refused": "model_not_configured"}
        job = eff.jobs.get(name)
        if job is None or job.state != "configured":
            return {"refused": "model_not_configured"}
        provider = eff.providers[job.provider]
        if eff.layer == "customer" and _is_cloud(provider):
            return {"refused": "customer_layer_cloud"}   # the same rule as at load, kept here as a second check
        reference = provider.key_ref or {}
        return {"provider": job.provider, "protocol": job_protocol(name, provider), "base_url": provider.base_url,
                "model": job.model, "request": dict(job.request) if job.request else None,
                "locality": provider.locality, "origin": job.origin, "layer": eff.layer,
                "key_env": reference.get("env"), **_wire(provider)}
    except Exception:
        return {"refused": "config_unreadable"}


def scheduled_graph_job(environ):
    """The direct job and the app's route selection from one read. Never resolve a key here."""
    try:
        eff = load(environ, keys="skip", embed_only=True)
        direct = graph_job_of(eff)
        if "refused" not in direct:
            provider = eff.providers[direct["provider"]]
            if (eff.jobs["extract_graph_harness"].app_spend_cap is None
                    and len(eff.jobs["extract_graph"].uses) == 1
                    and provider.locality == "local" and provider.loopback and provider.forwards_to is None
                    and (provider.key_ref is None or "env" not in provider.key_ref) and eff.file_mode):
                # No key named is allowed for a local provider on loopback (SPEC-327 B4 D7); a key named by a variable is not
                # A changed consent or egress rule invalidates the prepared request as well.
                return {**direct, "config_sha256": eff.config_sha256}
    except Exception:
        pass
    return {"refused": "scheduled_local_required"}


def graph_harness_route(environ, name="extract_graph_harness"):
    """What the graph's Harness command needs of the models file, from ONE load (SPEC-096 amendment (j), j1): the Harness job, its
    recipient and the direct `extract_graph` job of the second look, as `{"job", "recipient", "direct"}`; never raises."""
    try:
        eff = load(environ, keys="skip", embed_only=True)
    except Exception:
        refused = {"refused": "config_unreadable"}
        return {"job": refused, "recipient": {"refused": "route_refused"}, "direct": refused}
    return {"job": graph_job_of(eff, name), "recipient": harness_recipient(eff, name), "direct": graph_job_of(eff)}


_DIGEST = re.compile(r"[0-9a-f]{64}")


def extract_graph_allows(job, source_digest, environ, material, also=(), name="extract_graph"):
    """Whether the file's egress rule lets one source go to the `extract_graph` job's provider (SPEC-069 amendment 27).

    `job` is what `extract_graph_job` returned; `source_digest` is the raw lowercase SHA-256 hex of the source (anything else is refused
    `field_type_invalid`); `material` is `text` or `transcripts` (anything else is refused
    `field_type_invalid`). Text is judged by `Policy.decide(..., "text", ...)` and allowed only with no page limit; transcripts by
    `Policy.transcript_consent`, which gives a local provider no free pass. `also` is a dict digest -> material, or pairs of
    `(digest, material)`, each judged by its own material in the same load; a malformed one is judged `False`. The answer is
    `{"allowed": True, "scope": "all"|"listed", "also": {digest: bool}}`, `{"allowed": False, "reason": "egress_not_allowed"}` or
    `{"refused": REASON}`; never raises, never logs.
    """
    try:
        if material not in ("text", "transcripts"):
            return {"refused": "field_type_invalid"}
        if not isinstance(source_digest, str) or not _DIGEST.fullmatch(source_digest):
            return {"refused": "field_type_invalid"}
        eff = load(environ, keys="skip", embed_only=True)
        if eff.errors:
            return {"refused": eff.errors[0].reason}
        configured = eff.jobs.get(name) if name in GRAPH_JOBS else None
        if (configured is None or configured.state != "configured" or not isinstance(job, dict)
                or configured.provider != job.get("provider") or configured.model != job.get("model")):
            return {"refused": "model_not_configured"}
        provider = eff.providers[configured.provider]
        if eff.layer == "customer" and _is_cloud(provider):
            return {"refused": "customer_layer_cloud"}     # the second check extract_graph_job keeps
        policy = Policy(eff)

        def whole(digest, kind):
            if kind not in ("text", "transcripts") or not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
                return False
            if kind == "transcripts":
                return bool(policy.transcript_consent(configured.provider, configured.model, digest))
            decision = policy.decide(configured.provider, "text", configured.model, digest)
            return decision.allowed and decision.pages is None

        if not whole(source_digest, material):
            return {"allowed": False, "reason": "egress_not_allowed"}
        every = any(r.sources == "all" for r in policy.rules
                    if _rule_could_match(r, eff.providers, configured.provider, eff.layer, material, configured.model))
        if material == "text" and not _is_cloud(provider):
            every = True
        pairs = also.items() if isinstance(also, dict) else (also or ())
        return {"allowed": True, "scope": "all" if every else "listed",
                "also": {str(d): whole(d, k) for d, k in pairs}}
    except Exception:
        return {"refused": "config_unreadable"}


def _answer_transcripts(eff, job, provider):
    """Whether speech passages may go to the answer job's provider: a cloud one by its answer rule, which names `transcripts`
    (`search_rule_invalid` otherwise); a local one only by a rule of the file naming `transcripts` to it for this layer, every
    source, and this model or any."""
    if _is_cloud(provider):
        return any(_answer_rule_matches(rule, job, eff.providers, eff.layer) for rule in eff.rules)
    return any(not rule.bad and rule.to == job.provider and "transcripts" in rule.material and eff.layer in rule.layers
               and rule.sources == "all" and (rule.models is None or job.model in rule.models) for rule in eff.rules)


def _rerank_transcripts(eff, job, provider):
    """Whether speech passages may go to the rerank job's HTTP provider (SPEC-106, Part 4). A cloud provider is judged by the
    search rule the job already needs (it names `transcripts`, `search_rule_invalid` otherwise), so the answer is yes; a local
    one only by a rule of the file naming `transcripts` to it for this layer, every source, and this model or any, else the child
    keeps the job not run (`transcripts_not_allowed`)."""
    if _is_cloud(provider):
        return True
    return any(not rule.bad and rule.to == job.provider and "transcripts" in rule.material and eff.layer in rule.layers
               and rule.sources == "all" and (rule.models is None or job.model in rule.models) for rule in eff.rules)


def answer_job(environ):
    """The `answer` job for the search child (SPEC-091), or `{"refused": REASON}`; never raises.

    A chat job on the `chat-completions` protocol over `text`, `transcripts` and `queries`. It is judged at load like every chat
    job, and its cloud provider needs an answer rule (`_answer_rule_matches`). The answer holds the provider, the protocol, the
    address, the model, the job's request extras, the locality, where the job came from, whether speech passages may go
    (`transcripts`) and the two caps in USD (`capPerAnswer`, `capPerDay`); no key.
    """
    try:
        eff = load(environ, keys="skip", embed_only=True)
        if eff.errors:
            return {"refused": eff.errors[0].reason}
        job = eff.jobs.get(ANSWER_JOB)
        if job is None or job.state != "configured":
            return {"refused": "model_not_configured"}
        provider = eff.providers[job.provider]
        if eff.layer == "customer" and _is_cloud(provider):
            return {"refused": "customer_layer_cloud"}
        reference = provider.key_ref or {}
        per_answer, per_day = job.answer_caps or tuple(default for default, _ in ANSWER_CAPS.values())
        return {"provider": job.provider, "protocol": "chat-completions", "base_url": provider.base_url,
                "model": job.model, "request": dict(job.request) if job.request else None,
                "locality": provider.locality, "origin": job.origin, "layer": eff.layer, "key_env": reference.get("env"),
                "transcripts": _answer_transcripts(eff, job, provider),
                "transcripts_listed": Policy(eff).transcript_digests(job.provider, job.model), "capPerAnswer": per_answer, "capPerDay": per_day,
                **_wire(provider)}
    except Exception:
        return {"refused": "config_unreadable"}


def embed_job(environ):
    """The embed job for search, or `{"refused": REASON}`; never raises."""
    return _search_job(environ, "embed")


def rerank_job(environ):
    """The rerank job for search, or `{"refused": REASON}`; never raises."""
    return _search_job(environ, "rerank")


def resolve_key(job, environ):
    """The key of a job's provider as a `ResolvedKey`, or `{"refused": REASON}`; never raises, never logs.

    `job` is what `embed_job`, `rerank_job`, `answer_job` or `extract_graph_job` returned. The job must still be configured on that
    provider and model.
    """
    try:
        eff = load(environ, keys="skip", embed_only=True)
        if eff.errors:
            return {"refused": eff.errors[0].reason}
        names = [name for name in SEARCH_JOBS if (job.get("protocol") == SEARCH_PROTOCOL[name]
                                                  or job.get("protocol") == "sentence-transformers")]
        if job.get("protocol") in ("chat-completions", "messages"):
            names = [ANSWER_JOB] if "capPerAnswer" in job else list(GRAPH_JOBS)
        for name in names:
            candidate = eff.jobs.get(name)
            current = (answer_job(environ) if name == ANSWER_JOB
                       else extract_graph_job(environ, name)
                       if name in GRAPH_JOBS else _search_job(environ, name))
            # The job given must be the job configured now: same provider, model, address, protocol, locality and
            # request. A job from before an edit never gets the key of what the provider became.
            if (candidate is None or candidate.state != "configured" or "refused" in current
                    or any(job.get(key) != current.get(key) for key in (
                        "provider", "protocol", "base_url", "model", "locality", "request", "layer", "key_env"))):
                continue
            provider = eff.providers[candidate.provider]
            if provider.key_ref is None or not provider.http:
                return {"refused": "key_not_referenced"}
            _, state, value = _key_status(provider.key_ref, environ, "resolve")
            if state == "unsafe":
                return {"refused": "key_file_unsafe"}
            return ResolvedKey(value) if state == "found" and value else {"refused": "key_missing"}
        return {"refused": "model_not_configured"}
    except Exception:
        return {"refused": "config_unreadable"}
