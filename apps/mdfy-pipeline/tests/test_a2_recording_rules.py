"""SPEC-327 B5, the loader: a rule that names a recording gives the answer job and the local reranker that recording's digest,
for exactly this recipient, model and layer, and nothing else. Invented digests and providers only."""

import pytest

from memory_os.model_config import Policy, answer_job, rerank_job
from test_model_config import HEAD, load, write

ONE, TWO = "a" * 64, "b" * 64
LOCAL = ('[providers.mac_llm]\nprotocol = ["chat-completions", "rerank"]\nlocality = "local"\n'
         'base_url = "http://127.0.0.1:9001/v1"\n'
         '[providers.other_llm]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "http://127.0.0.1:9002/v1"\n'
         '[jobs.answer]\nuse = ["mac_llm:qwen4"]\n[jobs.rerank]\nuse = ["mac_llm:rank1"]\n')


def rule(to="mac_llm", digests=(ONE,), models=None, layers='["synthetic"]', material='["transcripts"]', sources="listed"):
    text = f'[[egress]]\nto = "{to}"\nlayers = {layers}\nmaterial = {material}\nsources = "{sources}"\n'
    if models is not None:
        text += f'models = {models}\n'
    if sources == "listed":
        text += "".join(f'[[egress.listed]]\nsha256 = "{digest}"\n' for digest in digests)
    return text


def environ(tmp_path, *parts):
    return {"KOS_MODELS_CONFIG": write(tmp_path, HEAD + LOCAL + "".join(parts))}


def listed(job):
    return job.get("transcripts_listed")


def test_a_rule_naming_one_recording_opens_only_that_one_for_the_answer_and_the_reranker(tmp_path):
    env = environ(tmp_path, rule())
    answer, rerank = answer_job(env), rerank_job(env)
    assert answer["transcripts"] is False and listed(answer) == [ONE]
    assert rerank["transcripts"] is False and listed(rerank) == [ONE]


def test_two_recordings_are_both_listed_sorted_and_a_second_rule_adds_its_own(tmp_path):
    env = environ(tmp_path, rule(digests=(TWO, ONE)), rule(digests=("c" * 64,)))
    assert listed(answer_job(env)) == [ONE, TWO, "c" * 64]


def test_without_any_rule_nothing_is_listed_and_the_local_reranker_stays_not_run(tmp_path):
    env = environ(tmp_path)
    assert listed(answer_job(env)) == []
    assert listed(rerank_job(env)) == [] and rerank_job(env)["transcripts"] is False


@pytest.mark.parametrize("other", [
    rule(to="other_llm"),                                   # another recipient
    rule(models='["another-model"]'),                       # another model of the same recipient
    rule(layers='["owner"]'),                               # another layer
    rule(material='["text"]'),                              # no word of transcripts
])
def test_a_rule_for_another_recipient_model_layer_or_material_opens_nothing(tmp_path, other):
    env = environ(tmp_path, other)
    for job in (answer_job(env), rerank_job(env)):
        assert "refused" in job or listed(job) == []       # a file that refuses the rule opens nothing either


def test_a_rule_for_this_model_opens_it_and_a_rule_without_models_means_every_model_of_the_recipient(tmp_path):
    assert listed(answer_job(environ(tmp_path, rule(models='["qwen4"]')))) == [ONE]
    assert listed(rerank_job(environ(tmp_path, rule(models='["qwen4"]')))) == []        # the reranker's model is another one
    assert listed(rerank_job(environ(tmp_path, rule(models='["rank1"]')))) == [ONE]
    assert listed(rerank_job(environ(tmp_path, rule()))) == [ONE]


def test_the_listed_digests_are_exactly_those_the_policy_gives_consent_to(tmp_path):
    eff = load(tmp_path, HEAD + LOCAL + rule(digests=(ONE,)))
    policy = Policy(eff)
    assert policy.transcript_consent("mac_llm", "qwen4", ONE) and not policy.transcript_consent("mac_llm", "qwen4", TWO)
    assert not policy.transcript_consent("other_llm", "qwen4", ONE)


def test_a_rule_for_all_keeps_its_flag_and_lists_nothing(tmp_path):
    env = environ(tmp_path, rule(sources="all"))
    answer = answer_job(env)
    assert answer["transcripts"] is True and listed(answer) == []


def test_a_listed_rule_gives_a_cloud_answer_job_nothing(tmp_path):
    cloud = ('[providers.cloudy]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://example.com/v1"\n'
             f'key = {{ env = "INVENTED_KEY" }}\n')
    text = HEAD + cloud + '[jobs.answer]\nuse = ["cloudy:big"]\n' + rule(to="cloudy", material='["text", "transcripts", "queries"]',
                                                                          models='["big"]')
    env = {"KOS_MODELS_CONFIG": write(tmp_path, text), "INVENTED_KEY": "invented"}
    job = answer_job(env)
    assert job.get("refused") or (job["transcripts"] is False and listed(job) == [])
