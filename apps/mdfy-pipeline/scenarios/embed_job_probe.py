"""Call `embed_job` the way search will: the module loaded by path, in an isolated interpreter (SPEC-064, AC-13).

    python -I scenarios/embed_job_probe.py WORK_DIR

The probe writes invented files into the new, empty `WORK_DIR`, loads `src/memory_os/model_config.py` by its path
(nothing of the package on the path, nothing outside the standard library), calls `embed_job(environ)` for each case
and prints one JSON object per line: the case and the answer with `weights` replaced by whether it is set. It prints
no path. No case may raise.
"""
import ast
import importlib.util
import json
import os
import sys
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "src" / "memory_os" / "model_config.py"

HEAD = 'version = 1\n[instance]\nlayer = "synthetic"\n'
EMBEDDER = ('[providers.embedder_local]\nprotocol = "sentence-transformers"\nlocality = "local"\n'
            'weights = "{weights}"\n')
RERANKER = ('[providers.reranker_local]\nprotocol = "sentence-transformers"\nlocality = "{locality}"\n'
            'weights = "{weights}"\n')
EMBED_JOB = '[jobs.embed]\nuse = ["embedder_local"]\n'
RERANK_JOB = '[jobs.rerank]\nuse = ["reranker_local"]\n'
LITERAL = '[providers.bad]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://x.invalid/v1"\nkey = "literal"\n'
OPENROUTER = ('[providers.openrouter]\nprotocol = ["chat-completions", "embeddings", "rerank"]\nlocality = "cloud"\n'
              'base_url = "https://openrouter.ai/api/v1"\nkey = {key}\n'
              '[jobs.embed]\nuse = ["openrouter:qwen/qwen3-embedding-8b"]\n[jobs.embed.request]\ndimensions = 1024\n'
              '[jobs.rerank]\nuse = ["openrouter:qwen/qwen3-reranker-8b"]\n{rerank_request}')
SEARCH_RULE = ('[[egress]]\nto = "openrouter"\nlayers = ["{layer}"]\nmaterial = [{material}]\n{models}'
               'sources = "{sources}"\n{listed}{recorded}')


def load():
    specification = importlib.util.spec_from_file_location("model_config_by_path", MODULE)
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)
    return module


def write(directory, name, text, mode=0o600):
    path = directory / name
    path.write_text(text)
    path.chmod(mode)
    return str(path)


def openrouter(work, name, *, layer="synthetic", key=None, material='"text", "transcripts", "queries"',
               sources="all", rerank_request="", rule_layer=None):
    secret = work / "openrouter.env"
    secret.write_text("OPENROUTER_API_KEY=invented-key\n")
    secret.chmod(0o600)
    key = key or f'{{ file = "{secret}", var = "OPENROUTER_API_KEY" }}'
    rule_layer = rule_layer or layer
    owner = rule_layer == "owner"
    rule = SEARCH_RULE.format(
        layer=rule_layer, material=material, sources=sources,
        models='models = ["qwen/qwen3-embedding-8b", "qwen/qwen3-reranker-8b"]\n' if owner else "",
        listed='listed = [{ sha256 = "' + "a" * 64 + '" }]\n' if sources == "listed" else "",
        recorded='recorded = "a note"\n' if owner else "")
    text = HEAD.replace("synthetic", layer) + OPENROUTER.format(key=key, rerank_request=rerank_request) + rule
    return write(work, name, text)


def main(argv):
    if len(argv) != 2:
        print("usage: embed_job_probe.py WORK_DIR", file=sys.stderr)
        return 2
    work = Path(argv[1])
    work.mkdir(parents=True, exist_ok=False)
    present = work / "weights"
    present.mkdir()
    embedder = EMBEDDER.format(weights=present)
    missing = EMBEDDER.format(weights=work / "absent")
    reranker = RERANKER.format(weights=present, locality="local")
    both = HEAD + embedder + reranker + EMBED_JOB + RERANK_JOB
    cases = {
        "job": {"KOS_MODELS_CONFIG": write(work, "a.toml", HEAD + embedder + EMBED_JOB)},
        "env_override": {"KOS_MODELS_CONFIG": write(work, "b.toml", HEAD + embedder + EMBED_JOB),
                         "SEARCH_EMBEDDING_MODEL": str(present), "SEARCH_RERANKER_MODEL": str(present)},
        "local_rerank": {"KOS_MODELS_CONFIG": write(work, "c0.toml", both)},
        "local_rerank_env": {"KOS_MODELS_CONFIG": write(work, "c1.toml", both), "SEARCH_RERANKER_MODEL": str(present)},
        "cloud_rerank": {"KOS_MODELS_CONFIG": write(work, "c2.toml", HEAD + embedder + RERANKER.format(
            weights=present, locality="cloud") + EMBED_JOB + RERANK_JOB)},
        "weights_missing": {"KOS_MODELS_CONFIG": write(work, "c.toml", HEAD + missing + EMBED_JOB)},
        "local_rerank_weights_missing": {"KOS_MODELS_CONFIG": write(work, "c3.toml", HEAD + embedder + RERANKER.format(
            weights=work / "absent", locality="local") + EMBED_JOB + RERANK_JOB)},
        "no_embed_job": {"KOS_MODELS_CONFIG": write(work, "d.toml", HEAD + embedder)},
        "literal_key": {"KOS_MODELS_CONFIG": write(work, "e.toml", HEAD + embedder + EMBED_JOB + LITERAL)},
        "unknown_key_first": {"KOS_MODELS_CONFIG": write(work, "f.toml", "oops = 1\n" + HEAD + LITERAL)},
        "unsafe_file": {"KOS_MODELS_CONFIG": write(work, "g.toml", HEAD + embedder + EMBED_JOB, 0o666)},
        "no_file": {},
        "no_file_invalid_chat_pair": {"MEMORY_OS_TEXT_MODEL": "m", "MEMORY_OS_TEXT_ENDPOINT": "https://x.invalid/v1"},
        "openrouter": {"KOS_MODELS_CONFIG": openrouter(work, "h.toml")},
        "openrouter_owner": {"KOS_MODELS_CONFIG": openrouter(work, "i.toml", layer="owner")},
        "openrouter_owner_synthetic_rule": {"KOS_MODELS_CONFIG": openrouter(work, "i2.toml", layer="owner",
                                                                            rule_layer="synthetic")},
        "openrouter_listed_rule": {"KOS_MODELS_CONFIG": openrouter(work, "j.toml", sources="listed")},
        "openrouter_rule_without_transcripts": {"KOS_MODELS_CONFIG": openrouter(work, "k.toml", material='"text", "queries"')},
        "openrouter_env_override": {"KOS_MODELS_CONFIG": openrouter(work, "l.toml"), "SEARCH_EMBEDDING_MODEL": str(present)},
        "openrouter_top_n": {"KOS_MODELS_CONFIG": openrouter(work, "m.toml",
                                                             rerank_request="[jobs.rerank.request]\ntop_n = 5\n")},
        "openrouter_env_key": {"KOS_MODELS_CONFIG": openrouter(work, "n.toml", key='{ env = "OPENROUTER_API_KEY" }')},
    }
    module = load()

    def shown(answer):
        if hasattr(answer, "value"):
            return {"key": "present"}
        return {**answer, "weights": bool(answer["weights"])} if "weights" in answer else answer

    for name, environ in cases.items():
        for call in ("embed_job", "rerank_job"):
            try:
                answer = getattr(module, call)(environ)
            except Exception as error:   # never expected: the probe says so loudly
                print(json.dumps({"case": name, "call": call, "raised": type(error).__name__}))
                continue
            print(json.dumps({"case": name, "call": call, "answer": shown(answer)}))
    good = cases["openrouter"]
    for call in ("embed_job", "rerank_job"):
        job = getattr(module, call)(good)
        key = module.resolve_key(job, good)
        print(json.dumps({"case": "openrouter", "call": "resolve_key:" + call, "answer": shown(key),
                          "repr": repr(key) if hasattr(key, "value") else None,
                          "str": str(key) if hasattr(key, "value") else None}))
    job = module.embed_job(good)
    broken = {"KOS_MODELS_CONFIG": write(work, "broken.toml", "oops = 1\n" + HEAD)}
    print(json.dumps({"case": "openrouter_made_invalid", "call": "resolve_key", "answer": shown(module.resolve_key(job, broken))}))
    # SPEC-064's sixth amendment, AC-16: the Harness recipient of today's OpenRouter file and of a declared one, through the loader wrapper.
    route_text = (HEAD + '[providers.openrouter]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
                  'base_url = "https://openrouter.ai/api/v1"\nkey = { env = "PROBE_KEY" }\n'
                  '[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
                  ''.join('[jobs.%s]\nuse = ["openrouter:deepseek/deepseek-v4.1-flash"]\n[jobs.%s.request]\n'
                           'provider = { order = ["Wafer", "DeepInfra"], allow_fallbacks = true }\n' % (job, job)
                           for job in ("harness_generate", "harness_review")))
    route_environ = {"KOS_MODELS_CONFIG": write(work, "route.toml", route_text), "PROBE_KEY": "invented-key"}
    for name in ("harness_generate", "harness_review", "read_pages"):
        try:
            answer = module.harness_route(route_environ, name)
        except Exception as error:
            print(json.dumps({"case": "harness_route", "job": name, "raised": type(error).__name__}))
            continue
        print(json.dumps({"case": "harness_route", "job": name, "answer": {k: v for k, v in answer.items() if k != "key"}}))
    tree = ast.parse(MODULE.read_text())
    imported = sorted({(node.module or "").split(".")[0] if isinstance(node, ast.ImportFrom) else alias.name.split(".")[0]
                       for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                       for alias in (getattr(node, "names", None) or [None])
                       if not (isinstance(node, ast.ImportFrom) and node.level)})
    outside = [name for name in imported if name not in sys.stdlib_module_names]
    relative = any(isinstance(node, ast.ImportFrom) and node.level for node in ast.walk(tree))
    foreign = sorted(name for name in sys.modules if name.split(".")[0] == "memory_os")
    print(json.dumps({"imports_outside_standard_library": outside, "relative_imports": relative,
                      "package_modules_loaded": foreign}))
    return 0 if not (outside or relative or foreign) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
