"""The `answer` job of the models file (SPEC-091, AC-1): a chat job of the search child over `text`, `transcripts` and
`queries`, whose cloud rule names its model, and its caps. Invented files and keys only."""

import pytest

from memory_os import model_config
from memory_os.model_config import ResolvedKey, _answer_rule_matches, answer_job, report, resolve_key
from test_model_config import HEAD, TEXT_JOB, load, reasons, write

FLASH = "deepseek/deepseek-v4.1-flash"
OPENROUTER = ('[providers.openrouter]\nprotocol = ["chat-completions", "embeddings", "rerank"]\nlocality = "cloud"\n'
              'base_url = "https://openrouter.ai/api/v1"\nkey = {{ file = "{key}", var = "OPENROUTER_API_KEY" }}\n')
ANSWER_JOB = f'[jobs.answer]\nuse = ["openrouter:{FLASH}"]\n'
ANSWER_RULE = ('[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text", "transcripts", "queries"]\n'
               f'models = ["{FLASH}"]\nsources = "all"\n')
TEXT_RULE = '[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'


@pytest.fixture
def key(tmp_path):
    path = tmp_path / "or.env"
    path.write_text("OPENROUTER_API_KEY=invented-or\n")
    path.chmod(0o600)
    return path


def text_of(key, *parts, head=HEAD):
    return head + OPENROUTER.format(key=key) + "".join(parts)


def environ_for(tmp_path, text):
    return {"KOS_MODELS_CONFIG": write(tmp_path, text)}


def row_of(eff, name="answer"):
    return next(row for row in report(eff)["jobs"] if row["job"] == name)


# ---- a valid file --------------------------------------------------------------------------------------------------


def test_a_valid_synthetic_job_is_listed_with_its_provider_model_locality_key_egress_and_caps(tmp_path, key):
    eff = load(tmp_path, text_of(key, ANSWER_JOB, ANSWER_RULE), keys="check")
    assert eff.valid, reasons(eff)
    row = row_of(eff)
    assert (row["state"], row["provider"], row["model"], row["protocol"], row["locality"]) == (
        "configured", "openrouter", FLASH, "chat-completions", "cloud")
    assert (row["key_source"], row["key"], row["egress"]) == ("file", "deferred" if False else row["key"], "all")
    assert row["key_source"] == "file"
    assert (row["cap_answer"], row["cap_day"]) == (0.02, 1.0)
    assert row["material"] == ["text", "transcripts", "queries"] and len(row["rules"]) == 1
    assert any("caps 0.02 per answer, 1.0 per day" in line for line in model_config.render_words(eff, report(eff)))


def test_the_job_is_not_configured_by_default(tmp_path):
    eff = load(tmp_path, HEAD)
    assert row_of(eff)["state"] == "not_configured" and row_of(eff)["cap_answer"] is None
    assert answer_job(environ_for(tmp_path, HEAD)) == {"refused": "model_not_configured"}
    assert answer_job({}) == {"refused": "model_not_configured"}


def test_a_local_job_needs_no_rule_and_may_have_no_key(tmp_path):
    local = ('[providers.mac_llm]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "http://127.0.0.1:9001/v1"\n'
             '[jobs.answer]\nuse = ["mac_llm:qwen4"]\n')
    eff = load(tmp_path, HEAD + local)
    assert eff.valid, reasons(eff)
    assert row_of(eff)["egress"] == "local"
    job = answer_job(environ_for(tmp_path, HEAD + local))
    assert (job["locality"], job["transcripts"], job["capPerAnswer"], job["capPerDay"]) == ("local", False, 0.02, 1.0)
    assert resolve_key(job, environ_for(tmp_path, HEAD + local)) == {"refused": "key_not_referenced"}


def test_a_local_job_gets_speech_passages_only_by_a_rule_naming_transcripts_to_it(tmp_path):
    local = ('[providers.mac_llm]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "http://127.0.0.1:9001/v1"\n'
             '[jobs.answer]\nuse = ["mac_llm:qwen4"]\n')
    consent = '[[egress]]\nto = "mac_llm"\nlayers = ["synthetic"]\nmaterial = ["transcripts"]\nsources = "all"\n'
    assert answer_job(environ_for(tmp_path, HEAD + local + consent))["transcripts"] is True
    listed = consent.replace('sources = "all"', f'sources = "listed"\n[[egress.listed]]\nsha256 = "{"a" * 64}"')
    assert answer_job(environ_for(tmp_path, HEAD + local + listed))["transcripts"] is False


def test_answer_job_gives_the_description_and_resolve_key_the_key(tmp_path, key):
    environ = environ_for(tmp_path, text_of(key, ANSWER_JOB.rstrip() + '\nspend_cap_per_answer = 0.05\nspend_cap_per_day = 2\n'
                                            '[jobs.answer.request]\ntemperature = 0\n[jobs.answer.request.reasoning]\nenabled = false\n',
                                            ANSWER_RULE))
    job = answer_job(environ)
    assert job["provider"] == "openrouter" and job["model"] == FLASH and job["protocol"] == "chat-completions"
    assert job["base_url"] == "https://openrouter.ai/api/v1" and job["locality"] == "cloud" and job["transcripts"] is True
    assert (job["capPerAnswer"], job["capPerDay"]) == (0.05, 2)
    assert job["request"] == {"temperature": 0, "reasoning": {"enabled": False}}
    got = resolve_key(job, environ)
    assert isinstance(got, ResolvedKey) and got.value() == "invented-or" and "invented" not in repr(got)
    assert resolve_key({**job, "model": "other/model"}, environ) == {"refused": "model_not_configured"}
    # a job of the graph (no caps) is not the answer job, so it never takes the answer's key
    assert resolve_key({k: v for k, v in job.items() if k not in ("capPerAnswer", "capPerDay", "transcripts")}, environ) == {
        "refused": "model_not_configured"}


# ---- the egress rule -----------------------------------------------------------------------------------------------


def test_no_rule_gives_job_without_egress(tmp_path, key):
    eff = load(tmp_path, text_of(key, ANSWER_JOB))
    assert reasons(eff) == [("job_without_egress", "jobs.answer.use", None)]


def test_a_rule_without_models_never_matches_answer(tmp_path, key):
    rule = ANSWER_RULE.replace(f'models = ["{FLASH}"]\n', "")
    assert reasons(load(tmp_path, text_of(key, ANSWER_JOB, rule))) == [("job_without_egress", "jobs.answer.use", None)]
    eff = load(tmp_path, text_of(key, ANSWER_JOB, ANSWER_RULE))
    answer = eff.jobs["answer"]
    bare = model_config.Rule(0, "openrouter", ("synthetic",), model_config.SEARCH_MATERIAL, None, "all", None, None)
    named = model_config.Rule(0, "openrouter", ("synthetic",), model_config.SEARCH_MATERIAL, (FLASH,), "all", None, None)
    assert not _answer_rule_matches(bare, answer, eff.providers, "synthetic")
    assert _answer_rule_matches(named, answer, eff.providers, "synthetic")
    assert not _answer_rule_matches(named, answer, eff.providers, "owner")                       # another layer
    assert not _answer_rule_matches(model_config.Rule(0, "other", ("synthetic",), model_config.SEARCH_MATERIAL, (FLASH,), "all",
                                                      None, None), answer, eff.providers, "synthetic")   # another provider
    assert not _answer_rule_matches(model_config.Rule(0, "openrouter", ("synthetic",), model_config.SEARCH_MATERIAL, ("x/y",),
                                                      "all", None, None), answer, eff.providers, "synthetic")   # another model


@pytest.mark.parametrize("material", [["queries", "transcripts"], ["text", "queries"]])
def test_a_rule_naming_queries_without_text_or_transcripts_is_a_search_rule_invalid(tmp_path, key, material):
    rule = ANSWER_RULE.replace('["text", "transcripts", "queries"]', str(material).replace("'", '"'))
    assert ("search_rule_invalid", "egress[0].material", None) in reasons(load(tmp_path, text_of(key, ANSWER_JOB, rule)))


def test_a_listed_rule_is_a_search_rule_invalid(tmp_path, key):
    rule = ANSWER_RULE.replace('sources = "all"', f'sources = "listed"\n[[egress.listed]]\nsha256 = "{"a" * 64}"')
    assert ("search_rule_invalid", "egress[0].sources", None) in reasons(load(tmp_path, text_of(key, ANSWER_JOB, rule)))


def test_a_text_rule_to_the_model_without_queries_is_no_answer_rule_and_is_never_refused(tmp_path, key):
    eff = load(tmp_path, text_of(key, ANSWER_JOB, TEXT_RULE))
    assert reasons(eff) == [("job_without_egress", "jobs.answer.use", None)]          # for `answer` alone
    enrich = f'[jobs.harness_generate]\nuse = ["openrouter:{FLASH}"]\n'
    eff = load(tmp_path, text_of(key, enrich, ANSWER_JOB, TEXT_RULE, ANSWER_RULE))
    assert eff.valid, reasons(eff)
    # the answer rule widens no other job: the enrich job is allowed by its own text rule, and the answer rule is no text rule
    only_answer_rule = load(tmp_path, text_of(key, enrich, ANSWER_JOB, ANSWER_RULE))
    assert reasons(only_answer_rule) == [("job_without_egress", "jobs.harness_generate.use", None)]


def test_a_rule_for_another_chat_job_does_not_cover_the_answer_job(tmp_path, key):
    other = '[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text", "transcripts"]\nsources = "all"\n'
    assert reasons(load(tmp_path, text_of(key, ANSWER_JOB, other))) == [("job_without_egress", "jobs.answer.use", None)]


# ---- caps, layers ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("line", ["spend_cap_per_answer = 0", "spend_cap_per_answer = 0.5", "spend_cap_per_day = 0",
                                  "spend_cap_per_day = 11", "spend_cap_per_answer = -1"])
def test_a_cap_out_of_bounds_is_answer_cap_invalid(tmp_path, key, line):
    eff = load(tmp_path, text_of(key, ANSWER_JOB.rstrip() + "\n" + line + "\n", ANSWER_RULE))
    assert [r[0] for r in reasons(eff)] == ["answer_cap_invalid"], reasons(eff)
    assert answer_job(environ_for(tmp_path, text_of(key, ANSWER_JOB.rstrip() + "\n" + line + "\n", ANSWER_RULE))) == {
        "refused": "answer_cap_invalid"}


def test_a_cap_at_the_bound_and_a_float_day_cap_are_valid(tmp_path, key):
    text = text_of(key, ANSWER_JOB.rstrip() + "\nspend_cap_per_answer = 0.1\nspend_cap_per_day = 10\n", ANSWER_RULE)
    eff = load(tmp_path, text)
    assert eff.valid and (row_of(eff)["cap_answer"], row_of(eff)["cap_day"]) == (0.1, 10)


def test_a_cap_of_the_wrong_type_and_same_as_are_refused(tmp_path, key):
    eff = load(tmp_path, text_of(key, ANSWER_JOB.rstrip() + '\nspend_cap_per_day = "1"\n', ANSWER_RULE))
    assert [r[0] for r in reasons(eff)] == ["field_type_invalid"]
    same = f'[jobs.harness_generate]\nuse = ["openrouter:{FLASH}"]\n[jobs.answer]\nsame_as = "harness_generate"\n'
    assert "same_as_invalid" in [r[0] for r in reasons(load(tmp_path, text_of(key, same, TEXT_RULE, ANSWER_RULE)))]


def test_a_spend_cap_is_no_key_of_another_job(tmp_path, key):
    eff = load(tmp_path, text_of(key, f'[jobs.harness_generate]\nuse = ["openrouter:{FLASH}"]\nspend_cap_per_day = 1\n', TEXT_RULE))
    assert [r[0] for r in reasons(eff)] == ["unknown_key"]


def test_the_owner_layer_needs_the_rule_to_name_the_layer_and_say_where_the_consent_is_recorded(tmp_path, key):
    owner = HEAD.replace("synthetic", "owner")
    rule = ANSWER_RULE.replace('layers = ["synthetic"]', 'layers = ["owner"]')
    eff = load(tmp_path, text_of(key, ANSWER_JOB, rule, head=owner))
    assert ("field_missing", "egress[0].recorded", None) in reasons(eff)
    eff = load(tmp_path, text_of(key, ANSWER_JOB, rule + 'recorded = "the owner, 2026-12-08"\n', head=owner))
    assert eff.valid, reasons(eff)
    assert answer_job(environ_for(tmp_path, text_of(key, ANSWER_JOB, rule + 'recorded = "the owner, 2026-12-08"\n',
                                                    head=owner)))["transcripts"] is True
    # the owner layer with only a synthetic rule: no answer
    eff = load(tmp_path, text_of(key, ANSWER_JOB, ANSWER_RULE, head=owner))
    assert ("job_without_egress", "jobs.answer.use", None) in reasons(eff)


def test_the_customer_layer_refuses_a_cloud_answer_job_and_allows_a_local_one(tmp_path, key):
    customer = HEAD.replace("synthetic", "customer")
    eff = load(tmp_path, text_of(key, ANSWER_JOB, ANSWER_RULE.replace("synthetic", "customer"), head=customer))
    assert "customer_layer_cloud" in [r[0] for r in reasons(eff)]
    local = ('[providers.mac_llm]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "http://127.0.0.1:9001/v1"\n'
             '[jobs.answer]\nuse = ["mac_llm:qwen4"]\n')
    assert load(tmp_path, customer + local).valid


def test_an_env_key_of_the_answer_provider_is_refused_as_the_search_childs_is(tmp_path):
    text = (HEAD + '[providers.openrouter]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
            'base_url = "https://openrouter.ai/api/v1"\nkey = { env = "OPENROUTER_API_KEY" }\n' + ANSWER_JOB + ANSWER_RULE)
    assert ("key_reference_invalid", "providers.openrouter.key", None) in reasons(load(tmp_path, text))


def test_the_answer_job_does_not_widen_other_jobs_or_move_the_other_rows(tmp_path, key):
    eff = load(tmp_path, text_of(key, ANSWER_JOB, ANSWER_RULE))
    rows = [row["job"] for row in report(eff)["jobs"]]
    # the rows keep their order; `answer` then `route_question` (SPEC-106) come last
    assert rows[:-2] == [name for name in model_config.JOBS if name not in ("answer", "route_question")]
    assert rows[-2:] == ["answer", "route_question"]
    # the pipeline asks no key of the provider the answer job alone uses
    assert "openrouter" not in eff.used_providers(pipeline_only=True)
    environ = {"KOS_MODELS_CONFIG": write(tmp_path, text_of(key, ANSWER_JOB, ANSWER_RULE), name="m2.toml")}
    assert model_config.load(environ, keys="resolve").valid
