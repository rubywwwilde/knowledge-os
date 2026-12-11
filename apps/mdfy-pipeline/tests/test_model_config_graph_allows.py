"""`extract_graph_allows` (SPEC-069 amendment 27): the file's egress rule judged per note source. Invented files and digests only."""

import logging

from memory_os.model_config import extract_graph_allows, extract_graph_job
from test_model_config import HEAD, OPENAI, write

JOB = '[jobs.extract_graph]\nuse = ["openai:gpt-6.1-terra"]\n'
N1, N2 = "1" * 64, "2" * 64


def rule(sources, layers='["synthetic"]', extra=""):
    return f'[[egress]]\nto = "openai"\nlayers = {layers}\nmaterial = ["text"]\nsources = "{sources}"\n{extra}'


def listed(*entries):
    return "".join(f'[[egress.listed]]\nsha256 = "{d}"\n{extra}' for d, extra in entries)


def environ_for(tmp_path, text):
    return {"KOS_MODELS_CONFIG": write(tmp_path, text)}


def ask(tmp_path, text, digest):
    environ = environ_for(tmp_path, text)
    return extract_graph_allows(extract_graph_job(environ), digest, environ, "text")


def test_a_listed_rule_allows_the_listed_source_and_no_other(tmp_path):
    text = HEAD + OPENAI + JOB + rule("listed") + listed((N1, ""))
    assert ask(tmp_path, text, N1) == {"allowed": True, "scope": "listed", "also": {}}
    assert ask(tmp_path, text, N2) == {"allowed": False, "reason": "egress_not_allowed"}


def test_sources_all_allows_every_source(tmp_path):
    text = HEAD + OPENAI + JOB + rule("all")
    assert ask(tmp_path, text, N1) == {"allowed": True, "scope": "all", "also": {}} and ask(tmp_path, text, N2)["scope"] == "all"


def test_the_owners_layer_rule_judges_the_same_way(tmp_path):
    head = HEAD.replace("synthetic", "owner")
    owner = rule("listed", '["owner"]', 'models = ["gpt-6.1-terra"]\nrecorded = "invented"\n') + listed((N1, ""))
    assert ask(tmp_path, head + OPENAI + JOB + owner, N1)["scope"] == "listed"
    assert ask(tmp_path, head + OPENAI + JOB + owner, N2) == {"allowed": False, "reason": "egress_not_allowed"}
    all_ = rule("all", '["owner"]', 'models = ["gpt-6.1-terra"]\nrecorded = "invented"\n')
    assert ask(tmp_path, head + OPENAI + JOB + all_, N2)["scope"] == "all"


def test_a_page_limited_entry_does_not_cover_a_whole_note(tmp_path):
    text = HEAD + OPENAI + JOB + rule("listed") + listed((N1, "pages = [1]\n"))
    assert ask(tmp_path, text, N1) == {"allowed": False, "reason": "egress_not_allowed"}


def test_a_local_provider_needs_no_rule(tmp_path):
    from test_model_config import LOCAL
    text = HEAD + LOCAL + '[jobs.extract_graph]\nuse = ["mac_llm:local-model"]\n'
    assert ask(tmp_path, text, N1) == {"allowed": True, "scope": "all", "also": {}}


def test_the_also_digests_are_judged_in_the_same_load_and_a_page_limit_counts_as_no(tmp_path):
    text = HEAD + OPENAI + JOB + rule("listed") + listed((N1, ""), (N2, "pages = [1]\n"))
    environ = environ_for(tmp_path, text)
    job = extract_graph_job(environ)
    other = "3" * 64
    answer = extract_graph_allows(job, N1, environ, "text", also=[(N1, "text"), (N2, "text"), (other, "text")])
    assert answer == {"allowed": True, "scope": "listed", "also": {N1: True, N2: False, other: False}}
    assert extract_graph_allows(job, other, environ, "text", also={N1: "text"}) == {"allowed": False, "reason": "egress_not_allowed"}
    every = environ_for(tmp_path, HEAD + OPENAI + JOB + rule("all"))
    assert extract_graph_allows(job, N1, every, "text", also={other: "text"}) == {"allowed": True, "scope": "all", "also": {other: True}}


def test_an_invalid_file_gives_its_first_reason_and_a_job_no_longer_configured_is_model_not_configured(tmp_path):
    good = HEAD + OPENAI + JOB + rule("all")
    environ = environ_for(tmp_path, good)
    job = extract_graph_job(environ)
    bad = {"KOS_MODELS_CONFIG": write(tmp_path, "version = 99\n", name="bad.toml")}
    answer = extract_graph_allows(job, N1, bad, "text")
    assert list(answer) == ["refused"] and answer["refused"] != "model_not_configured"
    other = HEAD + OPENAI + '[jobs.extract_graph]\nuse = ["openai:gpt-other"]\n' + rule("all")
    assert extract_graph_allows(job, N1, environ_for(tmp_path, other), "text") == {"refused": "model_not_configured"}
    assert extract_graph_allows(job, N1, {}, "text") == {"refused": "model_not_configured"}


def test_it_never_raises_and_never_logs(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    environ = environ_for(tmp_path, HEAD + OPENAI + JOB + rule("all"))
    for bad_job in (None, {}, "x", {"provider": "openai"}):
        assert "refused" in extract_graph_allows(bad_job, N1, environ, "text")
    assert "refused" in extract_graph_allows({"provider": "openai", "model": "gpt-6.1-terra"}, None, None, "text")
    assert caplog.records == []


def transcripts_rule(sources, digest=None):
    body = f'[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["transcripts"]\nsources = "{sources}"\n'
    return body + (f'[[egress.listed]]\nsha256 = "{digest}"\n' if digest else "")


def ask_as(tmp_path, text, digest, material, also=()):
    environ = environ_for(tmp_path, text)
    return extract_graph_allows(extract_graph_job(environ), digest, environ, material, also)


def test_a_text_rule_does_not_consent_to_transcripts(tmp_path):
    text = HEAD + OPENAI + JOB + rule("all")
    assert ask_as(tmp_path, text, N1, "transcripts") == {"allowed": False, "reason": "egress_not_allowed"}
    assert ask_as(tmp_path, text, N1, "text")["allowed"] is True


def test_a_transcripts_rule_that_lists_the_digest_allows_it_and_no_other_valid_digest(tmp_path):
    text = HEAD + OPENAI + JOB + rule("all") + transcripts_rule("listed", N1)
    assert ask_as(tmp_path, text, N1, "transcripts") == {"allowed": True, "scope": "listed", "also": {}}
    assert ask_as(tmp_path, text, N2, "transcripts") == {"allowed": False, "reason": "egress_not_allowed"}   # valid form, not listed
    answer = ask_as(tmp_path, text, N1, "transcripts", also={N1: "transcripts", N2: "transcripts", "A" * 64: "text"})
    assert answer["also"][N1] is True and answer["also"][N2] is False and answer["also"]["A" * 64] is False


def test_each_also_digest_is_judged_by_its_own_material(tmp_path):
    text = HEAD + OPENAI + JOB + rule("all") + transcripts_rule("listed", N2)
    answer = ask_as(tmp_path, text, N1, "text", also=[(N1, "text"), (N2, "transcripts"), ("3" * 64, "transcripts"), ("4" * 64, "other")])
    assert answer["also"] == {N1: True, N2: True, "3" * 64: False, "4" * 64: False}
    only = ask_as(tmp_path, text, N1, "text", also={N2: "transcripts"})
    assert only["also"] == {N2: True} and only["scope"] == "all"


def test_a_local_provider_gets_no_free_pass_for_transcripts(tmp_path):
    from test_model_config import LOCAL
    base = HEAD + LOCAL + '[jobs.extract_graph]\nuse = ["mac_llm:local-model"]\n'
    assert ask_as(tmp_path, base, N1, "text")["allowed"] is True                   # text on a local provider needs no rule
    assert ask_as(tmp_path, base, N1, "transcripts") == {"allowed": False, "reason": "egress_not_allowed"}
    consented = base + '[[egress]]\nto = "mac_llm"\nlayers = ["synthetic"]\nmaterial = ["transcripts"]\nsources = "listed"\n' \
        f'[[egress.listed]]\nsha256 = "{N1}"\n'
    answer = ask_as(tmp_path, consented, N1, "transcripts")
    assert answer == {"allowed": True, "scope": "listed", "also": {}}
    assert ask_as(tmp_path, consented, N2, "transcripts") == {"allowed": False, "reason": "egress_not_allowed"}


def test_a_malformed_digest_or_material_is_refused(tmp_path):
    text = HEAD + OPENAI + JOB + rule("all")
    for bad in ("A" * 64, "1" * 63, "sha256:" + N1, "", None, N1 + "0"):
        assert ask_as(tmp_path, text, bad, "text") == {"refused": "field_type_invalid"}, bad
        assert ask_as(tmp_path, text, bad, "transcripts") == {"refused": "field_type_invalid"}
    assert ask_as(tmp_path, text, N1, "pages") == {"refused": "field_type_invalid"}
    assert ask_as(tmp_path, text, N1, None) == {"refused": "field_type_invalid"}


def test_the_customer_layer_still_refuses_a_cloud_provider(tmp_path):
    text = HEAD + OPENAI + JOB + rule("all")
    environ = environ_for(tmp_path, text)
    job = extract_graph_job(environ)
    customer = environ_for(tmp_path, text.replace('layer = "synthetic"', 'layer = "customer"', 1))
    answer = extract_graph_allows(job, N1, customer, "text")
    assert list(answer) == ["refused"]                                              # the file itself refuses, or the second check does
