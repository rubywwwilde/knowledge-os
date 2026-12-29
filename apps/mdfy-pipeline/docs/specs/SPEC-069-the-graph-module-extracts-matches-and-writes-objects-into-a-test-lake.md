---
id: SPEC-069
title: The graph module turns an enriched note into objects and links in a test Lake - extraction, a kept draft, matching in layers, and writing with provenance
roadmap: R-07
status: ready
created: 2026-12-02
updated: 2026-12-10
---

Product task `T-315`, days 3–5 of week 50 (product decision `DEC-329`). Decisions it builds on, all the product's: the
extraction step of its own, seeded by the header (`DEC-320`); the draft in our store by the note's content ID, every run
kept (`DEC-321`); matching in layers (`DEC-322`); the Lake as the only truth of objects, written by a module beside the app
(`DEC-323`); the run ID on every write (`DEC-324`); the registry of types (`DEC-326`); the content node and its meeting
(`DEC-327`); every link and every changing value an assertion (`DEC-328`, `DEC-332`); no orchestration framework (`DEC-331`);
the models file (`DEC-318`). A second specification, SPEC-070 (product task `T-316`), is written beside this one and owns
the assertions, their projection, the Lake client, the test-Lake guard and the registry file; this one uses them by name
and does not redefine them ("What this specification takes from SPEC-070").

**Amended on 2026-12-02, after the build's first phase.** The Implementer's questions are settled here; where a line
below and the text further down differ, this paragraph wins and the lines it names were corrected in place.

1. **The key's variable.** `extract_graph_job(environ)`'s answer gains one field, `key_env`: the variable named by the
   provider's `{ env = "NAME" }` reference, or null for a file or Keychain reference. This changes that answer's shape
   (and only that function's). The module calls `extract_graph_job` with `KOS_MODELS_CONFIG` alone, then `resolve_key`
   with `KOS_MODELS_CONFIG` and, when `key_env` is set, that one variable; it calls no other function of
   `model_config.py` and never logs the name. The phase-A call to `load(…)` goes.
2. **A pick of another type.** A candidate label picked for an object item is accepted only when the candidate's
   registry type is the item's type or one of them is the other's ancestor (`work` and `task`); `M-REC` only for an
   item of type `meeting`. Any other pick is **unsure**: a new object of the item's type, with a `possibly_same_as` to
   the picked candidate (and to each rule hit, as for any unsure item).
3. **Two items of one answer naming one new object.** A `new` object item whose normalised or Latin key equals that of
   an earlier `new` item of the same type in the same answer is that object, by rule: one object, the forms merged as
   aliases, every reference to either item resolved to it.
4. **Eligible text and units.** The eligible text is the bytes of the reader's eligible runs of `source`, in order,
   joined with nothing between, decoded as UTF-8: the measurement's definition, so its digest (`eligible_sha256`, the
   SHA-256 hex of those bytes) compares with the measurement's `eligible_text_sha256`. A quote is looked for inside one
   run, never across a run boundary. A `unit` is `fragment:<id>`, the compact reader's fragment holding the quote's
   start; `byte_range` is in the unmarked body. For a speech note the eligible text is its transcript as one run, a
   unit is `segment:<n>`, the transcript row holding the quote's start, and `byte_range` is in the transcript
   (amendment 34) *[amendment 34]*.
5. **The request digest** is the SHA-256 hex of the exact body bytes sent. AC-3's real-run check reads: the stored
   body's SHA-256 equals the logged `request_sha256`, and its message content equals the filled prompt rendered with
   that run's stored blocks.
6. **No owner.** `process` (checking runs included) refuses before the guard and any read when the store has no owner:
   exit 2, reason `owner_missing` (`RUN_FINISHED outcome=refused`). `kos-graph owner` comes first.
7. **Normalisation**: apostrophes are dropped (joining), every other punctuation mark is a word break (`Ак-Тобе` gives
   two words), so shared-word near candidates work.
8. **The recorded meeting in the index**: `idx_objects` has a `meeting_date` column (the resolved day, or null); the
   recorded meeting's row has the ref `meeting:<content ID>`.
9. **A whitespace-collapsed match**: the claim's quote is the note's own text at the byte range; the draft keeps the
   model's quote beside it (`quote_at_range`).
10. **Schema check order**: each check runs over the whole answer in the order the reasons are listed. A date or a
    `due_date` value whose text is not in its own quote is no schema reason: the item is kept in the draft and not
    handed (counted `dates_kept`), so the batch has no avoidable refused claim.
11. **The unsure pair** goes to the picked candidate and to each rule hit.
12. **Injected answers**: `--answer-file` is allowed only with exactly one `--content-id` (else exit 2, misuse); the
    files are that note run's answers to attempts 1, 2; a missing second file is an empty answer (`not_json`).
13. **The request body**, as the measurement's winning runs sent it: the winner's one-line system message ("You extract
    objects and links from one note. Reply with JSON only."), then one user message with the rendered prompt;
    `response_format: {"type": "json_object"}`; `max_tokens` 8192 *[amendment 31]*; and the job's `request` table.
14. **Deadlines**: a `Retry-After` over 30 s is not waited for (the 2 s and 8 s waits apply); ~~the 120 s bound is a
    socket timeout per operation plus a check of the elapsed time between reads, so no call runs past 120 s~~ the bound
    of the whole call, `DEADLINE_SECONDS` (240 s), is held by the caller's wait on a worker thread, whatever the server
    sends; the built code did not hold the earlier text *[amendment 31]* *[amendment 31, reading B-2]*.
15. **Type definitions** for the registry block live in the module (`registry_view`), since the registry format has no
    field for them. `rendering of` is not a registry key and is not shown to the model; a type outside the registry is
    `unknown_type`; `content`, `meeting_recording` and `records` are shown marked "made by code" and an item using one
    is kept `reserved_type`.
16. **`NOTE_READ`** takes `pages`, `state` and `final` from the caller that read the note.
17. **The winner and the bar** (product decision `DEC-333`): the measurement's winner is t1 (`gpt-6.1-terra` with the
    type list). The prompt slot is filled by the fill rule ("The prompt slot", 1) from the measurement's t1 prompt,
    SHA-256 `9cb84a9bb42d118f89adb6f1944a5f666f14a9e8d6d2bb9efe50d7d769915369`; the models file's `extract_graph` job
    names `gpt-6.1-terra`. AC-14's bar is 40 of the 45 measured core objects found, 0 wrong merges and 0 duplicate
    persons (the owner included), scored with the measurement's gold.
18. **`date_kind` as the prompt writes it** (after the real calls): the verbatim t1 prompt asks for `"holds at"`, so the
    schema check takes `starts`, `ends`, `holds_at` or `holds at` and stores SPEC-070's key `holds_at`, keeping the form
    given (`date_kind_as_given`). The model still gives only the kind and the date as written (`DEC-328`).
19. **A date code cannot read.** Before handing a claim, code resolves each of its mentions with SPEC-070's grammar
    against the claim's reference date. A mention the grammar cannot read (`this week`, `до 20-го`) is not handed: the
    claim goes without it, so it holds at its reference date (an undated claim, `DEC-328`, which does not start
    there), and the mention stays in the draft with its quote and kind (`dates_kept`), so a later grammar can hand it
    without extracting again. A `due_date` value that does not resolve to one day makes no claim and stays in the
    draft, counted. So a link the text states is never lost to an unreadable date; the claim-table row on `date`
    items and the `value` row are read with this rule.
20. **Objects whose quote was not found** are never written (step 10), and `export` leaves them out. AC-14's bar is
    counted on what reaches the Lake: found core objects and wrong merges over the exported written objects, scored
    with the measurement's gold; duplicate persons over the Lake's Persons (`list_objects` of `person`), the owner
    included. This is stricter on recall than the measurement, which scored such items too.
21. **Candidates for inflected and many-word names, and repeated unsure forms** (after the acceptance's defect D2 and
    finding F6; within `DEC-322`'s layers, never a merge). It adds to step 7 and step 11; no schema change.
    - **The stem key.** Each word of a normalised key (item 7) is stemmed by one closed suffix list, longest suffix
      first, only while at least 3 letters remain; Cyrillic words only, Latin and digit words unchanged. Russian:
      `ться тся ать ять ить еть ала али ало ила или ыла ыли ами ями ого его ому ему ыми ими ая яя ое ее ую юю ой ей ий ый
      ом ем ам ям ах ях ов ев ал ил ыл ет ит ут ют ат ят а я о е и ы у ю ь й`; Kazakh:
      `лар лер дар дер тар тер ның нің дың дің тың тің дан ден тан тен нан нен ға ге қа ке да де та те ды ді ты ті ны
      ні`. A closed stop list (`и в во на по с со к ко от до за из у о об при для не ни а но the of and to in on for by
      with a an`) is dropped. The **stems** of a name are the remaining stems (digit words kept); `k` is their number.
    - **Stem candidates.** Before the call, a known object (any type) is a candidate when the stems of one seed mention,
      or of one sentence of the eligible text (split at `.`, `!`, `?` and line ends), share `s` of its name's or one
      alias's stems with `s >= min(k, 2)` and `s / k >= 0.6`. Its score is `s / k`, then `s`. It joins the near
      candidates of step 7 under the same bounds: at most 5 per seed mention (a sentence counts as one mention), at most
      60 in all; when they overflow, rule hits first, then the owner and the same-day meeting, then by score, then by
      the object's creation order, so the block is the same for the same note and index.
    - **After the call.** A `new` object item whose stems match, by the same rule, a known object of a compatible type
      (amendment 2) that was **not** in this run's candidate block (cut by the bounds) is **unsure**: a new object with a
      `possibly_same_as` to it. One that was in the block stays **new**, with no pair: the model saw it and said no.
    - **A form that already has a placeholder** (F6). A **placeholder** is an object a draft item created as unsure;
      its form is the normalised key of that item's name. When a mention's rule hits are two or more and one of them is
      a placeholder of the same form whose pairs reach every other hit, the block offers the placeholder with those
      objects (within the bounds), and the policy is: a pick of any of them is enriched (by the model); `new` enriches
      the placeholder (by the rule, layer `placeholder`); a pick outside them enriches the placeholder with a
      `possibly_same_as` to the pick. No further object is made for that form, and no pair already recorded is made
      again. `MATCHES_DECIDED` gains `by_stem` (candidates offered by stems) and `by_placeholder`.
    - **An invented test case** (unit tests and AC-8): note A says "Бекзат обещал отправить отчёт по продажам за квартал
      до пятницы" and its answer makes the task "Отправить отчёт по продажам за квартал"; note B says "Бекзат отправил
      отчёт по продажам за квартал". Stems of the task, after normalisation (`ё` as `е`) and the stop list: `отправ отч продаж
      кварт` (`k = 4`); note B's sentence (`отправил` → `отправ`) shares all 4, so B's candidate block holds the task (score 1.0). With B's answer picking it, the task is enriched
      (Task count unchanged); with `new`, a new task and no pair. Placeholder case (as amendment 23 sets it up): a known
      person "Жанар Ахметова" and a known person Бекзат; note C's answer names "Жанар Ахметова" and picks Бекзат's
      label, a conflict with the rule hit, so it makes placeholder P named "Жанар Ахметова" with pairs to both; note D's
      mention "Жанар Ахметова" with `new` has two rule hits, one of them P, and enriches P: Person count and `idx_pairs`
      unchanged by D.
22. **An alias that belongs to another object is never added** (after the second acceptance pass, defect D4; `DEC-322`:
    a wrong merge costs more than a duplicate). A name form is added as an alias of an object, known or new (the forms
    of a new object's declaration included), only when neither its normalised key nor its Latin key belongs to any
    **other** object of the index, of any type. The owner's forms (its name, its aliases, the first-person pronoun
    recorded with `kos-graph owner`) are reserved: they never become another object's alias. A refused form stays in
    the draft item and is counted `aliases_kept` in `MATCHES_DECIDED` and `NOTE_RUN_FINISHED`; it is never written and
    makes no pair and no object. AC-14's bar is run twice, each time on a fresh stand (recall varied from 40 to 43 over
    four runs), and must be met in both. The overflow order of amendment 21 is as written there: rule hits, then the
    owner, then the same-day meeting, then score, then creation order; code and its comments follow it (finding F11).
23. **The alias guard within one answer, and what is counted** (after the third acceptance pass, findings F12 and
    F13). Amendment 22's check also covers this run: a form is refused when an object handled earlier in the same answer
    (new or enriched, in item order) already took it in this run, so two objects of one answer never share an alias.
    `aliases_kept` counts only forms that would have been written and were refused; a form that is already the object's
    own name or alias is neither written nor counted. Two objects of one type can therefore share a key only through
    their names, as an unsure object does (it is named by the mention, with pairs to the objects it may be), so the
    placeholder rule of amendment 21 is set up that way; the plain two-rule-hit branch without a placeholder is kept and
    is covered by an automated test that seeds the index directly.
24. **The owner's layer** (2026-12-02, after acceptance; product decision 335, the owner's answer
    "Terra (gpt-6.1-terra)" for object extraction in the deployed instance). `layer_not_allowed` now refuses a layer other
    than `synthetic` or `owner`; the customer's layer stays refused by the models file (`customer_layer_cloud`) before
    this step. On the owner's layer the file's egress rule must name `owner`, the model (`models`) and where the
    consent is written (`recorded`), as the models file already requires, so only an instance whose file says so sends
    a note to the model. ~~The allowlist, the host and every other refusal stand.~~ (The allowlist is superseded by amendment 26 rev 2; the host guard and the other refusals stand.) *[amendment 26, rev 2, reading]* AC-4's case "the file's layer `owner`"
    becomes a configured job; `layer_not_allowed` is kept for a layer the module does not know and is covered by an
    automated test. On the owner's layer only `gpt-6.1-terra` is allowed (the model product decision 335 names; `gpt-6-luna` there
    is `model_not_allowed`; replaced by amendment 26, rev 2: the models file's owner rule lists the models) *[amendment 26, rev 2]*. ~~Today the note reader refuses speech notes, so no recording's transcript reaches the
    model through extraction; before speech notes become extractable, the module adds its own transcript-consent check
    (the models file's `transcripts` rule for the job's provider and model).~~ Since amendment 34 the module reads speech
    notes, and a transcript reaches the model only by the models file's `transcripts` rule for the job's provider and
    model, judged by `extract_graph_allows` with `material = "transcripts"` *[amendment 34]*. Notes of the owner's layer never enter
    tests or records (counts only).

25. **Cross-script aliases, and the order of a note without a document date** (2026-12-03, after the meetings
    stand's finding on invented data; the owner's standing rule that a bug is fixed at its root). A model declared
    "Erlan Satpaev" (Latin) an alias of the new person "Ерлан Сатбаев" (Cyrillic), two different people whom the
    header listed apart; later notes matched "Сатпаев" by that alias: one wrong merge. It showed because the note
    where Сатпаев first appears had no identity date and `--all` ran it after every dated note.
    - **Which objects.** The guard covers objects of type `person` and its subtypes only, where the defect was, judged
      by the item's final type for a declared alias and by the picked object's type for a pick *[amendments 25–26, second look]*; a translated name of an
      organization, a product or a work (`Halyk Bank` for `Народный банк`) is legitimate and is judged as before *[amendments 25–26, reading]*.
    - **Script.** A letter is a character of Unicode category L; its script is Cyrillic when its Unicode name begins
      with `CYRILLIC`, Latin when it begins with `LATIN`, other otherwise. A form is Cyrillic when all its letters are
      Cyrillic, Latin when all are Latin, mixed otherwise; a form with no letter (`42`) counts as the same script as any
      form *[amendments 25–26, reading]*. Two forms are in different scripts unless both are Cyrillic or both are Latin.
    - **Variant words.** A form's variant words are the words of its Latin key (step 7) each with: the Kazakh Latin
      letters `ş ç ğ ı` written `sh ch g i` and any other diacritic removed; `q` written `k`, `x` written `ks`, `w`
      written `v`; a word-initial `ie` (from `ye`) written `e`, a word-initial `iu` (from `yu`) written `u`, and `ie`
      after a vowel (`a e i o u`) written `e` (from `ye`, as in `-bayev`; step 7 has already made `y` into `i`) *[amendments 25–26, reading]*; then
      loosened again as step 7 loosens. The same rules apply to both forms compared.
    - **The guard.** A form about to be added to a Person (an alias the model declares on an object item, and the
      item's name when it enriches a known Person by the model's pick) that is in a different script from the Person's
      name **passes** only when, for at least one form of the Person (its name, an alias it already has, or, for a new
      Person, its declared name), each of the form's variant words equals one of that form's variant words or is an
      initial: one letter, or `sh` or `ch`, that begins one *[amendments 25–26, reading]*. No edit distance is allowed: `satpaev` and
      `satbaev` differ by one letter and are two names. A form that does not pass is not added: it stays in the draft
      item under `alias_refused`, a list of `{form, reason}` with reason `script_mismatch`, and is counted only in
      `aliases_script_refused` (`MATCHES_DECIDED`, `NOTE_RUN_FINISHED`), never in `aliases_kept`. The checks on a form
      run in this order: the owner's forms (SPEC-074, step 11), then this guard, then amendment 22's check that the form
      belongs to no other object *[amendments 25–26, reading]*. A same-script alias is judged as before (amendments 22, 23).
    - **A pick that fails it.** When the model picks a known Person for an item whose name is in a different script from
      that Person's name, the item's name is judged by the guard against every form of that Person; when it does not
      pass, the pick is not taken and the item is decided as if its `match` were `new`: exactly one rule hit enriches by
      the rule; otherwise the item is **unsure**, a new object with a `possibly_same_as` to the refused pick and to each
      rule hit (amendment 11; `DEC-322`). This check runs where the model layer takes a pick, after SPEC-074's owner's
      guard and before the rule and placeholder branches *[amendments 25–26, reading]*. **The owner's exemption** is
      narrow: only a pick the owner's guard admits **by name** (the item's name is a first-person word, or matches one
      of the owner's forms by normalised or Latin key or by stem) is exempt from this guard, so a Latin `Me` may pick a
      Cyrillic-named owner. A pick the owner's guard admits through an alias (its rule (b)) is judged by this guard like
      a pick of any other Person: an item `Bolat Nurov` with the alias `Ержан Тестов` does not pass against the owner's
      forms, so its pick is not taken and its name is never added to the owner's aliases *[amendment 25, owner exemption]*.
    - **Kept and refused** (checked against this module's `normalize.py` on 2026-12-03, with the `-bayev` rule): kept —
      `Asel Kenjebaeva`, `Asel Kenzhebaeva` and `Asel Kenzhebayeva` for `Асель Кенжебаева`, `Yerlan Satbaev`,
      `Yerlan Satbayev`, `Satbayev` and `E. Satbaev` for `Ерлан Сатбаев`, `Kenjebayev` for `Кенжебаев`, `Sanjar
      Temirov` for `Санжар Темиров`, `Zhanna` and `Janna` for `Жанна`, `Qasym` for `Қасым`, `Ilyas` for `Ильяс`,
      `Yulia` for `Юлия`, `Xenia` for `Ксения`, `Şynar` for `Шынар`; refused — `Erlan Satpaev` and `Erlan Satpayev`
      for `Ерлан Сатбаев` *[amendments 25–26, reading]*.
    - **Known limits** (not specific to this guard): a bare given name passes (`Erlan` for `Ерлан Сатбаев`, as a
      Cyrillic `Ерлан` passes amendment 22), so in a note set with two people of one given name a later bare `Ерлан` can
      meet the wrong one by the rule; and a same-script alias of another surname (`Ерлан Сатпаев` on `Ерлан Сатбаев`) is
      not guarded here; the order below narrows it, and amendment 22 refuses it once the other person exists *[amendments 25–26, reading]*.
    - **Aliases already stored** are not migrated. `kos-graph index check --data DIR` reads the store only (no lock, no
      Lake) and judges each stored alias of a Person in a different script from its name by the guard, against the
      name and the aliases stored before it (in `idx_keys` row order); it prints one JSON line on stdout, `{run_id,
      store_version, aliases_checked, aliases_failing, failing: [{object_id, lake_id, form}]}` (a store below version 2
      has no index and answers 0 and 0); it logs `INDEX_CHECKED` with `aliases_checked` and `aliases_failing` (counts
      only) and exits 0 *[amendments 25–26, reading]*. Nothing removes them: an alias in the
      Lake is an identity value, and taking one away is the owner's decision.
    - **The order.** `--all` orders the contents by their **day**: the resolved document date, or, without one, the UTC
      date of the weak modification time (step 5); a content with neither comes last. Within one day a content with a
      document date comes before one with only a weak date, then by content ID. A note without a document date thus
      sits among the dated ones by its file's date. A note whose header writes no year is ordered by its weak modified day. SPEC-074's fill and backfill use the same order.
    - **The extractor version rises** (the draft stores what the guard refused, and a decision may change): the single
      run's to `2.3`, the staged run's to `3.3` (SPEC-074).
    - AC-18 checks it.

26. **Models through OpenRouter, the cost of every call, and modest checks** (2026-12-03; product decision `DEC-341`:
    the OpenAI credit is gone and is not topped up; all text work moves to `z-ai/glm-5.3` through OpenRouter, the deployed
    instance included; checks get a budget of $3 a task and $10 a day).
    - **The models file names the models; the module names none** *[amendment 26, rev 2]* (the product session's request of
      2026-12-03: "accept Terra through OpenRouter as well as GLM, by `models.toml`, no model names in code"). The
      graph module keeps no list of models or providers: `ALLOWED_MODELS`, `OWNER_MODELS` and the table of allowed
      pairs go. The job, its provider, `base_url`, model and `request` come only from `extract_graph_job` (`DEC-318`),
      and every refusal it answers is passed through as the note run's reason (`job_without_egress`,
      `customer_layer_cloud`, …). What the models module already judges, checked in `model_config.py` on 2026-12-03:
      a cloud job needs an egress rule whose `to` is its provider, whose `layers` hold the instance's layer, whose
      `material` holds `text`, and whose `models`, when the rule lists them, hold the job's model (else
      `job_without_egress`, at load); a rule for the owner's layer must list `models` and `recorded` (else the file is
      refused); a customer instance refuses every cloud provider (`customer_layer_cloud`). So "this model on this layer"
      is the file's rule: on the owner's layer only the listed models with the recorded consent pass; a rule without
      `models` admits any model of its provider, which is allowed on the synthetic layer only (invented data) and is
      acceptable there. The earlier rules "OpenAI only (`gpt-6.1-terra`, `gpt-6-luna`)" (step 1) and "on the owner's
      layer only `gpt-6.1-terra`" (amendment 24) are replaced by `DEC-341` and `DEC-318`: the models file names the
      model, and its egress rule the layer and, for the owner's layer, the models and the consent. One gap stays with
      the models module: a rule with `sources = "listed"` admits the job at load, and `extract_graph_job` does not say
      which sources a rule allows, so the graph module cannot judge a note against a listed rule; the stands and the
      the deployed instance use `sources = "all"`, and an `egress_sources` field in the job's answer would close it. Until the models module closes it, no instance's
      file may give the graph job a `sources = "listed"` rule *[amendment 26, rev 2, reading]*.
    - **What the module still checks, technically.** `base_url` must be `https` on the default port, with no user,
      query or fragment (else `base_url_not_https`, before any call; so a loopback proxy over `http` is refused; an `https` loopback endpoint that the file accepts passes) *[amendment 26, rev 2, reading]* (a `local` job on loopback is judged by amendment 30's rule instead *[amendment 30]*); the URL is
      `base_url + "/chat/completions"`; the host guard is the host of `base_url`: no proxy, no redirect, no other host.
      `model_not_allowed` and `provider_not_allowed` are no longer the module's own reasons *[amendment 26, rev 2]*. The log
      (`MODEL_CONFIGURED`: `provider`, `model`, `host`) and the draft and run rows record the provider and model from the
      job, as before. The key is the one the models file references for that provider. The job's
      `request` table is merged into the body unchanged, as before; the provider order is the models file's business
      (for `openai/gpt-6.1-terra` the stands pin the provider `openai` only, with `allow_fallbacks = false` *[amendment 26, revised]*; for
      `z-ai/glm-5.3` on 2026-12-03 `wafer`, then `pearl-research`, both with strict structured outputs) *[amendments 25–26, reading]*; the module adds nothing for OpenRouter, so the body, the prompt and the t1 slot's digest
      `0f770346…` stay as they are, and so does `request_sha256`'s recipe. OpenRouter returns `usage` with `cost`
      in every answer (its usage-accounting page, read on 2026-12-03, says no request field is needed and
      `usage: {include: true}` is deprecated and has no effect), so none is added.
    - **The cost of every call.** The answer's `usage.cost` (US dollars, as returned) is kept: in the stored answer body
      as received; in `run_runs.stages_json` as `{"passes": {<pass>: {requests, tokens_in, tokens_out,
      tokens_reasoning, seconds, cost, cost_unknown}}, "total": {the same keys}}`, a single run's one pass named
      `single`, a backfill's `backfill` *[amendments 25–26, reading]*; rows of earlier rounds keep the shape they were written in
      (a staged run's passes as top-level keys), and readers accept both *[amendments 25–26, second look]*; in `MODEL_CALL_ANSWERED` (`cost`, or `-` when the answer gives none, as
      OpenAI's do); in `NOTE_RUN_FINISHED` (`cost`), fill and backfill runs included (a fill run's `cost=-` means it
      made no call) *[amendment 26, revised]*; and in the command's output line
      (`cost_usd`, the sum, with `cost_unknown`, the number of calls without one), `types apply`'s `backfills` included
      (SPEC-074) *[amendments 25–26, reading]*. Tokens are read from `usage.prompt_tokens`, `usage.completion_tokens` and
      `usage.completion_tokens_details.reasoning_tokens`, as before. No store step is added.
    - **No credit at OpenRouter.** An answer of HTTP 402 (OpenRouter's "Your account or API key has insufficient
      credits") is `quota_exhausted`, handled as SPEC-074's Amendment 3 handles OpenAI's 429 `insufficient_quota`: no
      retry, the command starts no further note run, exit 8, `MODEL_QUOTA_EXHAUSTED` with `status` 402 and `code` 402.
      The one exception the page names, a 402 whose `error.metadata.limit_source` is `openrouter_in_flight_budget` with
      a `Retry-After` header, is a passing limit and is waited for and retried as a 429 is (step 8). OpenRouter's 429
      is a rate limit, retried as step 8 says; its 403 (a moderation flag, a guardrail, or an exhausted key or
      workspace budget, which the page does not tell apart by code) is not retried and ends the note run `not_done`
      `provider_refused` (`MODEL_CALL_FAILED reason=provider_refused retry=no`), and the command goes on to the next
      note, except that after two note runs in a row end `provider_refused` it starts no further one (output `stopped:
      "provider_refused"`, `not_started`, exit 7), logging `MODEL_PROVIDER_REFUSED_STOP` once *[amendments 25–26, second look]*; the in-flight 402 is logged `MODEL_CALL_FAILED reason=rate_limited
      retry=yes`; its 502 and 503 are retried as a 5xx is *[amendments 25–26, reading]*.
    - **The export's model** in `run.json` is `run_runs.model` of the exported runs (`none` when all are injected); when
      the runs' models differ, `model` is the list of the distinct models in run order *[amendments 25–26, reading]*.
    - **The prompt and the bar.** The t1 prompt and its digest do not change (until amendment 29, which adds its naming and subject paragraphs and so changes the slot's digest) *[amendment 29]*. The bar measured on Terra (`DEC-333`) is
      rechecked once on the model `DEC-341` names for object extraction, now `openai/gpt-6.1-terra` through OpenRouter
      (its revision of the same day; `z-ai/glm-5.3` stays allowed for its trial) *[amendment 26, revised]* (`DEC-341`: one real run, not three): AC-14 runs one pass; amendment 22's two
      fresh stands are not required while the variation itself is not what is measured. The model is not part of the
      shortcut (step 4), so the recheck runs with `--again` or on a fresh stand.
    - **The cost of a run, estimated** (`DEC-341` asks for an estimate before a run), at the price of the pinned
      provider read from OpenRouter's model page before the run: for `openai/gpt-6.1-terra` through the provider
      `openai`, $1.00 per million input tokens and $5.00 per million output *[amendment 26, revised]*, a single run of about 2.5k tokens in
      and 2.6k out costs about $0.016 a note, so the 17 persona notes about $0.26; a staged run of about 4.2k in and
      3.8k out costs about $0.023 a note, the 17 about $0.39. (For `z-ai/glm-5.3` at $0.07 and $1.40 the same runs cost
      about $0.004 and $0.0056 a note *[amendments 25–26, reading]*.) A session budgets twice its estimate and stops at
      the limit.

27. **The egress rule is honoured per note** (2026-12-03, a data-protection fix at the root, at the product session's
    request). Until now `extract_graph_job` admits the job when any egress rule could match it, a rule with
    `sources = "listed"` included, and the module then sent every note, so a rule that consents only to listed sources
    was ignored.
    - **The function.** `model_config.py` gains one additive public function beside `extract_graph_job`:
      `extract_graph_allows(job, source_digest, environ, also=())`. `job` is what `extract_graph_job` returned;
      `source_digest` is the raw SHA-256 hex of the note's source in lowercase (the content ID without `sha256:`), the
      form a rule's `listed` keys take; `also` is a list of other source digests to judge in the same load *[amendment 27, reading]*. It loads the models file from `environ` as `extract_graph_job` does (keys skipped), checks that the job is
      still configured on that provider and model, and asks the file's run-time policy (`Policy(eff).decide(provider,
      "text", model, source_digest)`, the same judgement Enrich uses per source). It answers `{"allowed": true, "scope":
      "all"|"listed", "also": {digest: true|false}}` when the decision allows the source with no page limit: `scope` is
      `all` when an allowing rule has `sources = "all"`, else `listed`, and `also` judges each digest of `also` the same
      way (allowed with no page limit, or not) *[amendment 27, reading]*; `{"allowed": false, "reason": "egress_not_allowed"}` when no rule
      allows it, or a listed entry allows only some pages (a note is sent whole, so a page-limited consent does not
      cover it); or `{"refused": REASON}` (`model_not_configured`, or the first reason of an invalid file). It never
      raises and never logs. Nothing else in `model_config.py` changes; SPEC-064 records it in a dated note, and the
      models-file session is told before the change and reviews it.
    - **As agreed with the models-file session** *[amendment 27, models-file review]*. The signature is
      `extract_graph_allows(job, source_digest, environ, material, also=())`, `material` required, `"text"` or
      `"transcripts"`:
      - for `"text"` the answer is `Policy.decide(provider, "text", model, digest)` as above: allowed only when
        `decision.allowed and decision.pages is None` (a page-limited consent does not cover a whole note);
      - for `"transcripts"` it is `Policy.transcript_consent(provider, model, digest)`, the check Enrich uses in
        `authorized_speech_role`: a transcript reaches any model, a local one included, only by a rule that names
        `transcripts`; `scope` is `all` when such a rule has `sources = "all"`;
      - each item of `also` is a digest, judged with `material`, or a pair `[digest, material]`, judged by its own
        source's material;
      - `source_digest` must be 64 lowercase hex characters, else `{"refused": "field_type_invalid"}`; an `also` digest
        of another form is judged `false`;
      - a customer-layer instance on a cloud provider is refused `customer_layer_cloud`, the same second check as
        `extract_graph_job`.
      ~~The graph passes `"text"` today, because its reader refuses speech notes (step 3: `skipped
      reader_not_supported`, before any egress call); turning on speech notes is a one-line change in the caller, which
      then passes `"transcripts"` for a speech note's source.~~ The graph passes the note's own material, `"transcripts"`
      for a speech note, and judges each other source by the material it was read as (`run_runs.material`), through
      `also`'s pair form (amendment 34) *[amendment 34]*.
    - **Where it is asked.** In every note run that would send a request (single, staged, backfill), after the
      shortcut (step 4) and before the first request, once per note run, so a file edited during a command changes the
      answer for the later notes, and a file made invalid gives `refused` with its first reason *[amendment 27, reading]*; a checking run with `--answer-file` sends no
      request ~~and skips it, as it skips step 1~~ but asks it all the same and applies the answer (amendment 28, revision 2) *[amendment 28, revision 2, reading]*. The fill makes no call and is unaffected.
    - **When the answer is no.** The note run ends `not_done` with reason `egress_not_allowed`, with no request and no
      Lake write; the command goes on to the next note and ends with exit 7. A `refused` answer ends the note run
      `not_done` with that reason, as step 1's refusals do. The log holds `EGRESS_REFUSED` (job, provider, model,
      reason) in that note run, with no digest beyond the content ID its `NOTE_RUN_STARTED` already carries.
    - **What the request carries when the scope is `listed`** *[amendment 27, reading]*. A request carries, besides the
      note itself, names and aliases of index objects that came from other notes: the candidate block (single and
      staged runs), the matched labels and objects listed in the links pass, and the backfill's `known` block. When
      the note's allowance has `scope: listed`, every such block shows only **allowed forms**: a form of `idx_keys`
      is allowed when the source of the run that added it (`run_runs.source_content_id` of that `run`) is one the same
      job may receive, judged in the same call through `also` (the sources of the forms the block would show), and a
      form whose run is not a note run (no `run_runs` row: the owner's, recorded by `owner` under the command's run)
      is allowed *[amendment 27, second look]*. An object whose name form came from a source that
      is not allowed is left out entirely, with its label; an allowed object shows only its allowed aliases. The seeds,
      the recorded meeting and the eligible text come from the note itself and are shown as before. SPEC-074's inbox
      blocks are filtered the same way *[amendment 27, second look]*: `pending` shows an entry only when its origin is `pack` or `owner`, or it has
      a proposal (`inbox_proposals`, by its content ID) from an allowed source, and then with the name and definition
      of such a proposal, or the pack's or the owner's; `do_not_propose` shows only a rejected entry's forms whose
      `inbox_forms` run is allowed or is not a note run, and an entry with no form left is dropped (code's suppression by
      keys still applies after the call, so a withheld line costs only a hint). The registry views (the roots, subtree
      and link-class blocks, the backfill's `new_types`) show applied types, whose names and definitions the owner's
      apply approved: they count as allowed. With `scope: all` nothing is filtered. Code's matching after the call (rule hits by key, amendment 21's stems, the placeholder
      rule) still uses the whole index, since it sends nothing: an object left out of the block can still be enriched
      by the rule. The log counts what was withheld: `BLOCKS_FILTERED` (`forms_withheld`, `objects_withheld`) in that
      note run, only when the scope is `listed`.
    - AC-19 checks it.

28. **A model's merge into a known object needs its quote** *[amendment 28]* (2026-12-03, after product task `T-322`'s
    measurement on invented data; the owner's choice "a merge guard and a repeat"; `DEC-322`: a wrong merge costs
    more than a duplicate). In the persona's chat note with an AI assistant, a cheap model returned the product item
    "Grok" with the quote `**Grok:** У MacBook Air M1 нет вентилятора` and `match` the label of the known product
    "Grok-бот дайджеста рынка". Step 11 took the pick (`enriched`, layer `model`) and the item's name became that
    product's alias: two objects of the gold became one. The quote holds no form of the known product.
    - **The rule.** A model's pick of a known object is taken only when the item's quote names that object: one of
      its forms **stands in the quote**. Otherwise the pick ~~is refused~~ goes to the second look (revision 2, at the
      end of this item) and is refused unless the second look restores it *[amendment 28, revision 2]*. The same test runs for every type, every
      language and every script; the quote test names no word, no type and no language (the exemptions below rest
      on rules the module already has; see "Why it widens").
    - **What is judged.** A pick the model layer would take as a merge: an object item whose `match` is the label of
      a known object (an object in the index before this run, the owner included), in a single, a staged and a
      backfill run (SPEC-074), at the point where step 11 takes the pick: no rule hit points to another known
      object (a hit on an object this run made does not count here). Not judged:
      - (a) **the rule layer's own evidence**: the item's name has the normalised or the Latin key (step 7) of one of
        the picked object's ~~forms~~ strong forms (a form a second-look merge stored is a hint and gives no such
        evidence: revision 4, at the end of this item) *[amendment 28, revision 4]*. So a rule hit by equal key, a pick
        that a rule hit backs, and amendment 21's placeholder path (its pick inside the group is a rule hit; a pick
        outside it already makes only a pair, as before) are never judged;
      - (b) **the owner by name**: a pick of the owner that the owner's guard (SPEC-074, step 11) admits by name (a
        first-person word, or one of the owner's ~~forms~~ strong forms *[amendment 28, revision 4]* by key or by stem), the exemption amendment 25 uses; the quote
        then holds "я" or "мне", not the name. A pick the owner's guard admits only through an alias (its rule (b))
        is judged against the owner's forms, the recorded pronoun included;
      - (c) **`M-REC`**: the note's own recorded meeting, in a backfill too, is made from this note, not merged into
        another's object;
      - (d) **objects this run made** (the overlay of amendment 3): no label names them;
      - (e) **the inbox fill** (SPEC-074): it takes rule hits only and makes no pick. Since revision 4 only strong hits
        enrich there; a hit through a hint form alone makes a new object with a pair *[amendment 28, revision 4]*.
      A pick of another type (amendment 2) and a pick that a rule hit on another known object contradicts are
      decided as before: they make no merge and are not counted here.
    - **The forms.** The picked object's name and aliases in the index when the item is decided, that is every
      `idx_keys` row of the object at the time of the decision ~~:~~ that is not a hint row (`Known.strong_forms()`;
      revision 4) *[amendment 28, revision 4]*: forms stored by earlier runs, and the owner's recorded
      pronoun. Never a form this answer proposes: aliases are planned only
      after every decision (amendments 22, 23). The whole index counts, not only the forms the block showed under
      amendment 27's `listed` scope, since nothing is sent.
    - **The quote** is the note's own text at the item's byte range (`quote_at_range` when the draft keeps it, else
      `quote`). An item whose quote is not found is never decided (step 10).
    - **Stands in the quote.** The form and the quote are normalised as step 7 normalises (NFC, case folded, `ё` as
      `е`, apostrophes dropped, any other punctuation a word break, spaces collapsed; item 7 of the first amendments)
      and split into words. A form stands in the quote when its words, in order, match consecutive words of the
      quote. A form word matches a quote word when they are equal or, by the **ending tolerance** `MERGE_ENDING`
      (one named constant, set to 2): the form word holds no digit (Unicode category `Nd`), the quote word begins with the form word less
      its last `MERGE_ENDING` characters (never fewer than 3 kept; a word of 3 characters or fewer is kept whole),
      and the quote word is at most `MERGE_ENDING` characters longer than the form word. With `MERGE_ENDING = 0`
      the same code is the literal reading: the words must be equal. A form with no word never stands; an empty key
      is no key (exemption (a) never holds on an empty key); a quote with no word holds no form. *[amendment 28,
      reading B-1]*
    - **Why it widens "literally", and by how much.** The request read literally (the constant at 0) refuses correct
      merges of persons whose name the quote inflects: the known "Алия" in "Веду вместе с Алией Нурлановой", "Арман"
      against the stored alias "Арману", "Кайрат" against "Кайрату". Each would become a second Person, a duplicate
      person, and break the bar (`DEC-333`). Counted by the Architect over the recorded drafts of three invented
      stands, with no model call (every model merge into an object that existed before the item's run; Terra staged,
      round 3 / Terra single, round 3 / Flash staged without reasoning): model merges 126 / 94 / 83; exempt as the
      owner by name 16 / 13 / 11; exempt by the name's key (a) 88 / 60 / 53; judged by the quote 22 / 21 / 19. Refused
      with the constant at 0: 19 / 18 / 17, Persons among them 2 / 2 / 3. Refused at 2: 9 / 12 / 11, **no Person**;
      they are tasks (6 / 11 / 7) and meetings (2 / 1 / 2) whose names paraphrase the text, one concept, and, on
      Flash, two products: "Grok" (the defect) and "бот курса в Telegram" for the known "Grok-бот курса". The
      widenings of the request's reading, stated for the owner *[amendment 28, reading N-1]*:
      1. the ending tolerance `MERGE_ENDING`, with a second fixed bound beside it: a word of 3 characters or fewer is
         kept whole, and at least 3 are kept;
      2. the quote is compared after step 7's normalisation (case folded, punctuation a word break), which is looser
         than step 10's quote finder (whitespace only);
      3. exemption (a) skips the quote test for an item whose name already has a key of a known form (88 / 60 / 53
         of the merges above). It rests on step 7's fixed transliteration table for Russian and Kazakh letters;
         exemption (b) rests on the owner's guard, with its closed first-person list and amendment 21's suffix list.
         Both were in the module before this amendment; it adds no list.
      The quote test itself is uniform: no list, no branch by type or language. It allows only for endings: in a
      script written without spaces every judged pick would be refused. The product session puts the widenings to
      the owner.
    - **A pick that fails**, and that the second look does not restore (revision 2) *[amendment 28, revision 2]*. The
      pick is not taken; no merge into a known object follows from it:
      - no rule hit → **unsure**: a new object of the item's type with one `possibly_same_as` to the refused pick;
      - the only rule hit is an object this run made (an earlier item of the same answer) → **enriched** by the rule
        into that object, with a `possibly_same_as` to the refused pick unless an earlier item of the answer already
        made that pair;
      - two or more rule hits (objects this run made) → **unsure**, with a pair to the refused pick and to each
        rule hit, as a conflicting pick is (step 11, amendment 11).
      No alias is added to the refused object; the item's name and aliases belong to the new object and are judged
      by amendments 22, 23 and 25 as a new object's are. No pair is made twice.
    - **The order of the checks** on a pick: the owner's guard (SPEC-074, step 11), then amendment 25's script guard,
      then the placeholder path (amendment 21, unchanged), then the type check (amendment 2) and `M-REC`, then this
      guard where step 11 would take the pick. A pick an earlier check refused is not judged here: the owner's guard
      counts its own in `owner_guard`; a pick amendment 25 refuses is counted in no field, as before. Since revision 4, such an item that is then a shape-2 pair (its only hit an object reached through hint forms alone) also counts in `merges_unquoted` and `merges_hint_only` *[amendment 28, revision 4, reading]*. A pick of the
      owner that this guard refuses is decided with layer `none`, never `owner_guard`, and counts only in
      `merges_unquoted`. *[amendment 28, reading N-3]*
    - **In a staged run** the subtype a pick gave before matching (SPEC-074, `by match`) stays when this guard refuses
      the pick: the new object takes that subtype, and the pair keeps it findable. *[amendment 28, reading N-8]*
    - **In a backfill** (SPEC-074) "objects this run made" are the IDs this backfill run made new, not the objects of
      the index it loaded at its start. A backfill run writes no `MATCHES_DECIDED` line and gains none; its
      `merges_unquoted` goes into its `NOTE_RUN_FINISHED` line and its run row. *[amendment 28, reading N-4]*
    - **Kept and counted.** The draft item keeps the model's `match`, its `pairs`, and `merge_refused: {object_id,
      reason: "merge_unquoted"}` (or reason `alias_hint`, revision 4 *[amendment 28, revision 4]*) (the draft's version is unchanged; the field is additive), the last only when the pick
      is finally not taken; an item whose merge the second look restored keeps `second_look` instead *[amendment 28,
      revision 2]*. Each ~~refused pick~~ pick the predicate refuses (and, since revision 4, each ~~hint-only rule hit~~ shape-2 item of revision 4: an item whose hits, every row counted, are one object reached through hint forms alone; an item with two hits, one of them a hint, is not one *[amendment 28, revision 4]* *[amendment 28, revision 4, reading]*) counts once in `merges_unquoted`, whether or not the
      second look restores it *[amendment 28, revision 2]*, in `MATCHES_DECIDED` and `NOTE_RUN_FINISHED` (single, staged and backfill runs; a
      fill run's is 0 ~~)~~, until revision 4: a fill's counts its hint-only rule hits) *[amendment 28, revision 4]*; never in `aliases_kept` or `aliases_script_refused`. No log line holds a form or a quote.
    - **One predicate.** A new module `kos_graph/extraction/mergeguard.py` holds `MERGE_ENDING = 2` and two pure
      functions with no store and no log: `stands(form, quote, ending=MERGE_ENDING) -> bool` and
      `refuses(item_name, quote, forms, ending=MERGE_ENDING) -> bool` (true when the name has no key of the forms and
      no form stands in the quote). Amendment 29 adds `grounded(name, text)` and `refuses`'s argument `text`: exemption (a)
      then also needs the name's words in the note *[amendment 29]*. Step 11's policy and SPEC-074's backfill policy both call it; the caller decides
      the exemptions (b)–(e). AC-20's counterfactual runs this predicate itself.
    - **Known limits.**
      - A person known only by a full name and written by a first name or a surname alone, with no stored form of
        that word (known "Арман Есенов", quote "Арман: …"; AC-18's "Сатпаев" for "Ерлан Сатпаев"), is refused by
        code and goes to the second look *[amendment 28, revision 2]*; when that does not restore it: a new
        Person with a pair, which the scorer counts as a duplicate person. It has the Grok case's shape (one word of
        a longer name), and no rule without a type or a list tells them apart. On the three stands every such merge
        passed through a first-name form stored earlier. AC-20's real half watches it.
      - A task or a meeting that a later note words differently goes to the second look *[amendment 28, revision 2]*;
        when that does not restore it, it becomes a new object with a pair, and that note's
        state, dates and links go to the new object. This is the guard's cost; the pair keeps the two findable.
      - A Latin spelling outside step 7's loosening ("Yerlan Satbayev" for a person stored only as "Ерлан Сатбаев")
        is not exempt by key, and the quote holds no Cyrillic form: it goes to the second look, and when that does not
        restore it, a new Person with a pair *[amendment 28, revision 2]*. AC-15's spelling (one
        consonant, within the loosening) is exempt by key.
      - The tolerance lets some different short names through ("Марат" stands in "Мария": `мар` kept, and the
        word no longer). Such a pick is taken as it was before the guard; the guard only narrows.
      - An accepted merge adds the item's name and aliases as before; the guard judges the merge, not the forms it
        adds (amendments 22, 23 and 25 judge forms). Aliases that earlier wrong merges stored are not migrated.
    - **The extractor version rises** (a decision may change and the draft keeps what the guard refused): the
      single run's to `2.4`, the staged run's to `3.4`, and fill and backfill drafts take `3.4` (revision 2 keeps
      these numbers) *[amendment 28, revision 2]*; revision 4 raises them to `2.5` and `3.5` *[amendment 28, revision 4]*. SPEC-074's
      mentions of `3.3` are read as `3.4`; its writer is told.
    - AC-20 checks it. Read by a Verifier on 2026-12-03: one blocking point (B-1, an empty form) fixed; notes N-1 to
      N-9 taken in.
    - **Revision 2: a second look by the model** *[amendment 28, revision 2]* (2026-12-03, the owner's choice "a second
      look by the model", relayed by the product session). It builds on revision 1 as built: the predicate
      (`mergeguard.stands`, `refuses`, `MERGE_ENDING`), the exemptions (a)–(e) and the order of the checks stay as
      above. Code still takes a merge at once when a ~~form~~ strong form *[amendment 28, revision 4]* of the known object stands in the item's quote or the item's
      name has a key of one; the owner accepted the ending tolerance and exemption (a) as uniform rules. Every other
      pick the predicate refuses is not refused outright: it goes to one short request per note run, which shows the
      found item and the known object and asks whether they are the same. A "same" with a quote that code finds in the
      note restores the merge; anything else keeps revision 1's outcome. No word list, no branch by type or by language;
      the request goes to the job's own model.
      - **Two rounds of step 11.** Decisions are made in answer order, and a later item depends on earlier ones (the
        overlay of amendment 3), so a restored merge changes what follows. Step 11 therefore decides the answer's items
        twice over the same index:
        1. **Round 1** is revision 1's decision, unchanged. It only finds the **refused picks**: each item whose pick
           the merge guard refused, with the known object it picked. It leaves no trace: nothing is counted, logged or
           stored, and a backfill's `MemIndex` is left as round 1 found it (round 1 runs on a copy, or its additions
           are undone).
        2. When round 1 refused no pick, nothing more happens: no request, no event, and round 1's decisions are the
           run's.
        3. Otherwise the second look asks once (below), and **round 2** decides again with the **confirmed picks**:
           the (item, known object) pairs answered "same" with a quote found. Round 2 is revision 1's decision with one
           change at the guard: a pick the predicate refuses and that is confirmed is not refused, and goes on through
           step 11's branches after the guard as a pick the guard let pass. Round 2's decisions are the run's.
        A pick that round 2 refuses and the request did not ask about (an earlier restoration changed what the owner's
        guard saw) keeps revision 1's outcome; nothing is asked twice. An asked pick that round 2 no longer judges
        keeps its answer in the draft with `outcome: unused` and reason `not_judged` *[amendment 28, revision 2, reading]*.
      - **Where it runs.** In single, staged and backfill runs (`process`, and `types apply`'s backfill): after step
        10's quotes (in a staged run after the range check of links) and round 1, before the owner's forms are
        stripped (`strip_owner_aliases`), aliases are planned (amendments 22, 23, 25) and step 12 stores. The inbox
        fill makes no pick and has no second look. One request at most per note run, with at most
        `SECOND_LOOK_MAX_PAIRS = 20` pairs: refused picks past the 20th, in answer order, are not asked and keep
        revision 1's outcome. The recorded stands had at most a few refused picks per note; the bound keeps one
        pathological answer from making one large request. A note run whose refused picks are all unaskable (past the
        bound, or not shown) sends no request; they are `not_asked` *[amendment 28, revision 2, reading]*.
      - **The request.** One chat completion of the `extract_graph` job with the run's step-1 setup: the models file's
        job and key, the `https` host guard, `request_body` as for every pass (the job's `request` table merged,
        `response_format` `json_object`), the same transport (no proxy, no redirect, ~~120 s~~ the deadline and the cap
        of amendment 31 *[amendment 31]*, and that transport's own retries of the one call, a timeout not among them
        *[amendment 31]*). The system line is "You check whether objects found in one note are objects already
        known. Reply with JSON only." (The system line and the prompt text below are replaced by amendment 29, revision 3;
        the placeholders, the `PAIRS` blocks and the checks of the answer stay as here *[amendment 29, revision 3]*.) The prompt is a new slot `SECOND_LOOK_PROMPT` in `prompt.py`, with
        `SYSTEM_LINES["second_look"]`; its two placeholders are named `PAIRS` and `NOTE`, written in double curly braces as
        the other slots' are (`prompt.py`); below they stand as `<PAIRS>` and `<NOTE>`:

        ```text
        You check whether objects found in one note are objects already known. Reply with one JSON object and nothing else.

        # Pairs

        Each pair shows an object found in the note, with the passage of the note it was found in, and a known object under its label, with its names and up to two passages where it was named before.

        <PAIRS>

        # What to return

        {"pairs": [ ... ]} with one entry for every pair: {"id": "P1", "same": true, "quote": "..."} or {"id": "P1", "same": false}.

        - Give "same": true only when the note text shows that the found object and the known object are one and the same individual: not two of one kind, and not two with similar names. Then "quote" is one short passage copied letter for letter from the note text below that shows it (no more than 25 words, no changes, no "…").
        - The passages of the known object come from other notes. They help you recognise it; never quote them.
        - When the note does not show it, or you are unsure, give "same": false.

        # The note text

        <NOTE>
        ```

        `NOTE` is the note's eligible text, the text the extraction saw. `PAIRS` holds one block per asked
        pair, numbered `P1`, `P2`, … in answer order, the blocks parted by an empty line:

        ```text
        P1
        found: <item's type key> | <item's name> | aliases: <the item's aliases joined by "; ", or (none)>
        found in: <the note's text at the item's range: `quote_at_range`, else `quote`>
        known: <label> | <known object's type key> | <name> | aliases: <aliases joined by "; ", or (none)>
        known from: <passage 1>
        known from: <passage 2>
        ```

        The known object is named by the label the item picked: the run's candidate-block label (`K-0000` for the
        owner), or in a backfill the label of its `known` block. No Lake ID and no object ID is shown. Its name and
        aliases are its `idx_keys` forms at the decision, as the candidate block shows them (under `listed`, only the
        allowed ones, below). With no passage the line is `known from: (no passage)`, and the pair is still asked.
        The rendered `PAIRS` text is stored in `draft_stage_blocks` (stage `second_look`, block `pairs`), so a
        checking run shows what would have been sent; the note's text is already stored with the run.
      - **The known object's passages.** At most two, from the drafts: `draft_items` rows of kind `object` whose
        `object_id` is the known object, with `quote_found = 1`, a `quote` of 1 to `MAX_QUOTE` (400) characters, in a
        draft of status `complete` whose source (`draft_drafts.source_content_id`) is **another content** than this note
        run's (an earlier run of the same content, as with `--again`, gives none) and is allowed by the egress rule
        (below), and **decided by code** *[amendment 28, revision 2, reading]*: `decision` `new` or `unsure`; or `enriched` with layer `rule` or
        `placeholder`; or `enriched` with layer `model` in a draft whose `extractor_version` is ~~`2.4`~~ `2.5` or later (single) or
        ~~`3.4`~~ `3.5` or later (staged, fill, backfill) *[amendment 28, revision 4]*, that is, a pick the merge guard let pass; a version is compared by its dotted parts as numbers, within its own major part (a `2.x` draft passes at ~~`2.4`~~ `2.5` or later, a `3.x` draft at ~~`3.4`~~ `3.5` or later) *[amendment 28, revision 2, second reading]* *[amendment 28, revision 4]*. Never an item of layer
        `second_look`, and never a `model` pick decided before the guard existed (the Flash stand's "Grok" merge is one).
        ~~So a wrong "same" never feeds a later second look.~~ So the passage a "same" rested on is never shown again as the known object's own *[amendment 28, revision 3]*. ~~or an earlier wrong merge~~ Known limit *[amendment 28, revision 2, second reading]*: an alias that a wrong merge stored before the guard (as "Grok" on the Flash stand) still gives rule hits, and items enriched by `rule` through it pass this gate, so their passages are shown; a fresh stand has none. Since revision 3 the same holds for an alias that a second-look merge stored, ~~on a fresh stand too~~ *[amendment 28, revision 3]*, but since revision 4 only in drafts written on a stand that ran revision 3: a hint form gives no rule hit, so no later `rule` item comes through one *[amendment 28, revision 4]*. They are ordered by `draft_id`, then `item_id`. The first
        is shown; then the last whose source differs from the first's; if there is none, the last whose text differs
        from the first's. The text is `draft_items.quote` as stored. Drafts, not assertions: a draft item holds the
        passage an object was found by, for every decision and for objects not yet in the Lake, and is read from our
        store with no Lake call. The owner's forms recorded by `owner`, the recorded meeting `M-REC` (exempt anyway)
        and objects with no found quote have no passage.
      - **The answer.** A JSON object with `pairs`, a list. An entry is an object with `id` (an asked pair's ID),
        `same` (a boolean) and, when `same` is true, `quote` (a string); other keys are ignored. Not JSON, not an
        object, or no `pairs` list: the whole answer is invalid. An entry with an unknown `id` is ignored; an `id`
        given twice, or an entry with no boolean `same`, makes that pair's answer invalid. A "same" quote longer than
        `MAX_QUOTE` (400 characters, the schema check's own limit for an item's quote) is `quote_too_long`; the prompt's
        25 words are, as for the extraction's items, asked of the model and not counted by code *[amendment 28, revision 2, reading]*.
      - **The "same" quote is checked against the current note's eligible text** by step 10's finder (exact, then
        whitespace collapsed; never the front matter); a found quote gets its unit and byte range like any item's.
        The item's claims come from this note, so the evidence that this note's item is that object has to be in this
        note. The known object's passages are shown only to recognise it: they were already checked in their own
        notes, quoting one back proves nothing about this item, and checking against other notes would mean reading
        their text in this run. A quote that lies within the item's own passage is accepted: the owner's rule asks the
        model to judge and code to check that the quote is real (see the known limits below).
      - **Egress.** The request carries the note's eligible text and the item's passage (this note's, allowed by the
        note run's own allowance), the known object's names (from the index) and its passages (from other notes).
        - **Every run asks, an injected one included** *[amendment 28, revision 2, reading]*. A checking run with `--answer-file` or
          `--answer-dir` asks `extract_graph_allows` exactly as a real run does, at the same place (after the shortcut,
          before the blocks), with the same `also`. It sends nothing, but it applies the answer: `scope` and `also`
          filter the candidate block, the inbox blocks, the backfill's `known` block and the passages as in a real run,
          and a refusal ends the note run `not_done` `egress_not_allowed` (or the models module's refusal) with
          `EGRESS_REFUSED`. So the quote cases of AC-20 are tested on the path they will run on.
        - **No silent pass.** An injected run whose models file is missing, invalid or names no `extract_graph` job
          is refused like a real one: each note run ends `not_done` with step 1's reason (`model_not_configured`, or the
          file's first reason), recorded on every note run as step 1's refusals are. A test fixture's consent is
          declared in the one place consent lives, the stand's models file: an `extract_graph` job and a `text` egress
          rule for its layer (`synthetic`), with `sources = "all"` or listing the invented notes. Every allowed answer,
          real or injected, is logged `EGRESS_DECIDED` (`scope`, counts of `also` allowed and refused, `injected`).
          Refusing was chosen over a second way to declare test consent (a flag or a test-only default): a second
          source of consent could drift from the models file or be left on, which is the silent skip in other words;
          and every stand already has a models file (amendment 26).
        - **What this changes for earlier criteria.** Every injected criterion (SPEC-069's and SPEC-074's runs with
          `--answer-file` or `--answer-dir`) runs with `KOS_MODELS_CONFIG` naming such a stand file; with `sources =
          "all"` nothing is filtered and every outcome stays as written. Without the file their note runs would end
          `not_done` `model_not_configured`. AC-18 (iii) is a real run (no answer file) on a file without the job and
          keeps `model_not_configured`. AC-19 drives the real request code with a scripted transport and is unchanged.
          SPEC-074 AC-18 (`quota_at:3`) keeps its counts: its injected runs have no second-look answer, so they send no
          second-look request (below). The module's own tests that drive `process` with answer files give a fixture
          models file.
        - Names follow amendment 27 as the candidate block does: under `listed`, only allowed forms
          (`Allowance.known`). The picked object had a label, so its name is allowed. If it is left out anyway, the
          pair is not asked and keeps revision 1's outcome.
        - A passage (always of another content, above) *[amendment 28, revision 2, reading]* is shown only when its source is judged allowed in the `also` of the note
          run's one `extract_graph_allows` call (amendment 27), in either scope: the run keeps that answer's `also`
          when the scope is `all` too. No second call is made and `model_config.py` does not change.
        - An object whose passages are all withheld is shown by its allowed name and aliases with `(no passage)`, and
          asked: the name and aliases were already in this run's candidate block, so the request shows nothing new of
          other notes.
        - Transcripts: ~~the reader refuses speech notes (step 3), so today no passage comes from a transcript. When
          speech notes are turned on (amendment 27's one-line change),~~ since amendment 34 *[amendment 34]* a passage whose source is a speech note is judged
          with `material = "transcripts"` through `also`'s pair form `[digest, "transcripts"]`, which
          `extract_graph_allows` already accepts, so it is shown only under `transcript_consent`.
        - `SECOND_LOOK_ASKED` counts the withheld passages (`passages_withheld`: rows that pass every other rule of
          the selection and whose source is not allowed) *[amendment 28, revision 2, reading]*; a row is counted once in a
          note run, however many pairs show its object *[amendment 28, acceptance D1]*.
      - **Outcomes per pair** (the draft's `second_look.outcome` and `reason`):
        - `same: true` and the quote is found: **confirmed**. In round 2 the pick goes on past the guard. When no rule
          hit contradicts it, the item is `enriched` into the known object with the new layer **`second_look`**
          (outcome `merged`). When a rule hit on an object this run made contradicts it (an earlier item of the same
          name was made new), the item is `unsure`, with a pair to the pick and to each hit, as a conflicting pick is
          (step 11, amendment 11; outcome `conflict`). A `conflict` is not the guard's refusal: the item keeps no
          `merge_refused`, and its pairs are a conflicting pick's. `merge_refused` is kept exactly when the outcome is
          `refused` or `not_asked` (code's refusal stands) *[amendment 28, revision 2, reading]*.
        - Otherwise revision 1's outcome ("A pick that fails") holds (outcome `refused`), with reason `not_same`,
          `no_quote` (`same: true` with no quote, an empty one or not a string), `quote_too_long`, `quote_not_found`,
          `not_answered` (no entry for the pair), `answer_invalid` (the whole answer, or the pair's entry),
          `call_failed`, or `no_answer` (a checking run with no second-look answer and no live pass: no request is made)
          *[amendment 28, revision 2, reading]*.
        - A refused pick not asked keeps revision 1's outcome (outcome `not_asked`, reason `over_bound`, `not_shown`
          or `not_in_round_one`).
        - The overlay. In G2's shape (two items "Grok", both picking the known product), each item is its own pair and
          is judged on its own. Both refused: revision 1's outcome (the first is a new "Grok" with a pair, the second is
          enriched by rule into it with no second pair). The first confirmed and the second not: the first merges into
          the known product, and the second, finding no object this run made, is a new "Grok" with one pair. The first
          refused and the second confirmed: the second is a `conflict`.
        - The owner. A pick of the owner admitted only through an alias (rule (b)) and refused by code is asked like any
          other. Restored, it is `enriched` with layer `second_look`, not `owner_guard`; the owner's guard and
          `strip_owner_aliases` stand.
        - In a staged run, a merged item's object is the known one, so the subtype taken "by match" (N-8) is the
          known object's.
      - **Layer `second_look`~~, and no alias~~.** A merge the second look restored is an `enriched` decision with layer
        `second_look` (the export's `merged_by`), so it is never counted as code's or as the extraction's own pick. ~~It
        adds no alias to the known object: its `alias_forms` is empty, and the item's name and aliases stay in the draft
        item only (in neither `aliases_kept` nor `aliases_script_refused`). Code found no form of the object in the
        quote. A form stored on the model's word alone would make every later mention of it exempt by key (a), and no
        guard and no second look would see it again, so one wrong "same" would spread. The cost: a later note that
        names the object the same way is asked again.~~ Its forms are planned exactly as a direct `enriched` merge's
        are (revision 3, at the end of this item) *[amendment 28, revision 3]*.
      - **No retry.** An answer that fails the check is not asked again: its pairs are `answer_invalid`. A failed call
        (`model_unavailable` after the transport's own retries of that call, or a 403 `provider_refused`) makes every
        pair `call_failed`. The note run goes on and ends as usual. Such a 403 does not count toward amendment 26's
        stop after two in a row, since the note run does not end `provider_refused`. A quota answer (429 with a
        quota code, or a 402) is handled as for any call: the note run ends `not_done` `quota_exhausted`, its calls
        kept and nothing written, the command starts no further note run, `MODEL_QUOTA_EXHAUSTED`, exit 8. The fault
        `quota_at:` counts the second look's request like any other, a given injected answer's included; a run with
        no second-look answer and no live pass makes no request (`no_answer`) and does not move the counter *[amendment 28, revision 2, reading]*.
      - **Counts.** `MATCHES_DECIDED` (single and staged) and `NOTE_RUN_FINISHED` (every run, the backfill's
        included; a fill's are 0) carry the following; `run_runs` has no column for them, so "the run row" means, as
        for revision 1's `merges_unquoted`, the run's counts as the build keeps them with `NOTE_RUN_FINISHED` *[amendment 28, revision 2, reading]*:
        - `merges_unquoted`: the picks the predicate refused in round 2 (code's verdict), restored or not; since revision
          4 also the hint-only rule hits *[amendment 28, revision 4]*;
        - `merges_hint_only`: the items of cause `alias_hint`, restored or not, a part of `merges_unquoted` (revision 4)
          *[amendment 28, revision 4]*;
        - `second_look_asked`: the pairs put to the second look, as rendered in the `pairs` block (an injected answer's
          and `no_answer` ones included) *[amendment 28, revision 2, reading]*;
        - `second_look_same`: asked pairs answered "same" with the quote found (outcomes `merged` and `conflict`, and
          an `unused` pair so answered);
        - `second_look_refused`: asked pairs not confirmed;
        - `MATCHES_DECIDED` also carries `by_second_look`, the items enriched with layer `second_look`.

        `second_look_asked = second_look_same + second_look_refused`. The request's tokens and cost are a pass named
        `second_look` in `stages_json` (`requests`, tokens, `seconds`, `cost`, `cost_unknown`, plus `pairs` and
        `same`), in a single run beside `single`; its call counts in the run's `calls`, tokens and `cost`, and in the
        command's `cost_usd`. The call is kept in `draft_calls` with `stage = second_look`, its attempt numbered
        after the run's last.
      - **Log** (no text, no name, no label). `SECOND_LOOK_ASKED` before the call, then the call's own events
        (`MODEL_CALL_SENT` / `MODEL_CALL_ANSWERED` / `MODEL_CALL_FAILED` with `stage=second_look`, or
        `ANSWER_INJECTED stage=second_look`), then `SECOND_LOOK_DECIDED`. `MODEL_CALL_ANSWERED` and `MODEL_CALL_FAILED`
        gain `stage`, as `MODEL_CALL_SENT` has it (`ModelSource` writes it) *[amendment 28, revision 2, reading]*. A note run with no refused pick writes
        neither. `EXTRACTOR_CONFIGURED` gains `live_pass` (`second_look` or `-`).
      - **The draft.** Each asked or refused item keeps `second_look: {pair, object_id, same, quote, quote_found, unit,
        byte_range, inside_item_quote, outcome, reason}`:
        - `pair` is the pair's ID, or null when not asked;
        - `object_id` is the known object asked about;
        - `same` is `true`, `false`, or null with no valid answer;
        - `quote` is as answered, when given;
        - `inside_item_quote` is decided by text, not by occurrence *[amendment 28, revision 2, reading]*: true when the "same" quote, with each
          run of whitespace made one space and its ends trimmed (step 10's second comparison), is a substring of the
          item's own passage (`quote_at_range`, else `quote`) treated the same way; false otherwise; null when no quote
          was found.
        The draft keeps the second-look prompt's digest: `prompt_digests.second_look` in a staged or backfill draft, the
        additive `second_look_digest` in a single run's. It is not part of `prompt_digest`, the shortcut's key, so a
        later change of that prompt raises the extractor version. The draft's version is unchanged; the fields are
        additive.
      - **The checking interface.**
        - `process --answer-file second_look:FILE` gives the second look's answer, in a staged and in a single run (in
          a single run it is the one prefix allowed beside the bare path). The backfill's
          `types apply --answer-dir DIR` reads `<content hex>.second_look.json` from the same folder.
        - A run of injected answers with no second-look answer ~~that asks gets an empty one: every pair is
          `answer_invalid`~~ makes no second-look request: the pairs are rendered and stored, and every pair is
          `no_answer` *[amendment 28, revision 2, reading]*, which is revision 1's outcome. So every injected criterion written for revision 1 keeps its
          outcome, and the pairs count in `second_look_asked` and `second_look_refused`.
        - `process --live-pass second_look` is checking only: the extraction passes' answers come from `--answer-file`,
          and the second look calls the model live. It requires `KOS_GRAPH_CHECKING=1` (else `checking_off`, exit 2),
          at least one `--answer-file` (else `live_pass_without_answers`, exit 2) and no `second_look:` answer file
          (else `live_pass_and_answer`, exit 2). When several apply, the first in this order is given: `checking_off`,
          `live_pass_without_answers`, `live_pass_and_answer`, then the existing answer-file misuses in their order
          *[amendment 28, revision 2, reading]*.
        - With `--live-pass`, step 1 configures the job as in a real run, and a refusal is recorded on every note run as
          step 1's are. The egress rule is asked per note as in every run (above). The run row keeps `injected = 1` and names the job's model in `model`;
          `draft_calls` tells injected calls from live ones. `types apply` has no live pass.
      - **Versions.** Revision 1 is not released, so `2.4` and `3.4` stand for revisions 1 and 2 together. Runs of
        revision 1 alone exist only on the build's scratch stands, which are not kept.
      - **Requests and estimates** *[amendment 28, revision 2, reading]*. A note run that holds refused picks makes,
        plus its extraction requests, **at most one `second_look` request**. That request is counted and logged apart
        from the extraction passes: its own pass in `stages_json`, its own system line, `stage=second_look` on its
        events. It is within the run's budget: `DEC-339` already allows one to three short calls a note for the stages.
        So the request clauses of accepted criteria read with "plus at most one `second_look` request":
        - SPEC-069 AC-14's "the calls are one a note (two where a retry is counted)";
        - SPEC-074 AC-14's "at most 2 requests (roots and links) plus one schema retry per pass", and its clause that
          the single runs' requests carry amendment 13's system line, which holds for the extraction request (the
          second look has its own line).

        The estimates add the second look. On Terra it costs about $0.005 a call, one per note with a refused pick, as
        the round-3 stands recorded:
        - SPEC-069 AC-14: about $0.06 (12 of 17 notes), so about $0.32 for the single pass.
        - SPEC-074 AC-13: the staged pass and pass 3 each about $0.04 (8 notes); the single pass about $0.06; the
          backfill about $0.005 (one refused pick recorded; at most one call a backfill note). The round comes to
          about $0.52 without the two optional runs and about $1.27 with them, budgeted at twice that within `DEC-341`'s
          $3 a task.
        - The backfill's `estimate()` (SPEC-074 `types preview`) gains `second_look: {calls_max, tokens_in,
          tokens_out, cost}`:
          - `calls_max`: one per note, an upper bound;
          - `tokens_in`: per note, its eligible characters divided by 3, plus 1,000 for the prompt and the pairs;
          - `tokens_out`: per note, the mean output tokens of this store's last 20 second-look answers, else 600,
            then named an upper bound;
          - `cost`: only when both prices are given.

          The existing fields keep their meaning (the extraction's), and `--max-calls` still compares the extraction's
          `calls`, so SPEC-074's accepted clauses on it stand; the second look's upper bound is shown beside it.
      - **Pending the owner's word** *[amendment 28, revision 2, reading]*. Three choices and the narrowings below are
        the Architect's. Each default holds and is built until the owner answers through the product session:
        1. **A "same" may quote the item's own passage** (default: accepted, as the owner's words say). The other
           choice: the quote must reach outside the item's own passage (`inside_item_quote` false). That is uniform,
           with no list, but it ends restorations whose only evidence is the item's passage. The measurement reports
           `inside_item_quote` for the decision.
        2. ~~**A second-look merge adds no alias** (default: none, for the reason in "Layer `second_look`, and no
           alias"). The other choice: add the item's forms as for any merge. Later notes then merge by rule with no
           question, at the risk that one wrong "same" spreads unseen.~~ **A second-look merge records its forms as a
           direct merge does.** Decided by the product session's direction of 2026-12-03 on root-level grounds, ~~with
           the owner's confirmation pending: the session does not hold the owner's word on it.~~ and by the owner on
           2026-12-04 with a narrowing: the forms are stored, but each is a hint that never lets code merge (revision 4)
           *[amendment 28, revision 4]*. The trade-off and the
           way back are in revision 3, at the end of this item *[amendment 28, revision 3]*.
        3. **The request shows the whole note** (default). The other choice: only each item's passage and its unit
           (the reader's fragment that holds it), which is fewer tokens. Then the model can quote only from what it is
           shown, which is mostly the item's own passage. So nearly every "same" would be `inside_item_quote`, and
           point 1 would decide nearly everything: under its default the model's judgement alone would restore merges;
           under its other choice almost none would be restored. Restorations like AC-20 (ii-b)'s, whose quote lies
           elsewhere in the note, would end.

        The narrowings of the owner's words ("every other merge goes to the second look; 'same' with a found quote
        merges"), each a default pending the same word:
        - at most 20 pairs a request (`over_bound`);
        - a pick not shown under `listed` is not asked (`not_shown`);
        - a pick round 2 newly refuses is not asked (`not_in_round_one`);
        - a confirmed pick that a rule hit on an object of this run contradicts is a `conflict`, not a merge;
        - a "same" quote over 400 characters is refused (`quote_too_long`);
        - passages come only from code-decided items of other contents;
        - a note run with no askable pick sends no request.
      - **Known limits of revision 2.**
        - The quote check proves only that the quoted passage is in the note. A "same" that quotes the item's own
          passage (`inside_item_quote`) adds nothing code had not seen; the model's judgement alone decides it.
        - Each restored merge costs one request per note that needs one. The note's text is sent once more in it.
        - A pick the second look cannot settle (a failed call, a bad answer, over 20 pairs) stays a pair, as in
          revision 1.
      - AC-20 checks it. Read by a Verifier on 2026-12-03: two blocking points (B-1 egress in injected runs, B-2 request counts) closed as the product session directed; N-1 to N-14 taken in; at the second reading ready, its notes N-15 to N-20 taken in by the orchestrator.
    - **Revision 3: a second-look merge records its forms as a direct merge does** *[amendment 28, revision 3]*
      (2026-12-03, the product session's direction on root-level grounds: "a confirmed second-look merge records the
      alias exactly as a direct merge would, with its quote as evidence, so history does not depend on which path merged
      first"; the owner's confirmation is pending, below). The evidence is in the Flash runs of the verification
      (`verify-flash-x3.md`, section 3, side finding). In one run a direct model merge of the person "Ильяс" into the
      known "Ильяс Галиев" stored the alias "Ильяс", so a later note's pick of him by that name passed by key (exemption
      (a)). In the two other runs the same earlier merge came through the second look and stored no alias, so the later
      pick was held by code and went to the second look: in one run it was lost to a "not same", in the other the same
      model answered "same" for the identical pair and merged it *[amendment 28, revision 3, reading]*. Whether a person was duplicated depended on the path that merged him first, not on the notes.
      - **The rule.** An item `enriched` with layer `second_look` plans its forms exactly as an item `enriched` with
        layer `model` does, through `matching.alias_plan`, after `strip_owner_aliases`:
        - the forms are its name as written and its aliases; a form the object already has is skipped;
        - amendments 22 and 23: a form whose normalised or Latin key belongs to another object, or that an earlier
          item of this run claimed, is not added (`aliases_kept`);
        - amendment 25, for a Person: a form in another script that fails the script guard is not added
          (`alias_refused`, `aliases_script_refused`);
        - the owner's forms: as below.
        The forms it adds are its `alias_forms`. They are stored and handed off as a direct merge's are: `idx_keys` at
        once for an object with no Lake ID yet, otherwise step 13's `{lake_id, aliases}` declaration. They are counted
        as a direct merge's are. The layer stays `second_look` (`by_second_look`, the export's `merged_by`): only the
        forms change.
      - **The evidence of such a form** is that of a direct merge's form, no more and no less:
        - in our store, the form's `idx_keys` row names the note run that added it; that run's draft item holds the
          name, its `quote`, `unit` and `byte_range`. A second-look item also keeps its `second_look` record, with the
          "same" quote, its unit and range;
        - in the Lake an alias is an identity value written directly (`DEC-332`), with no assertion and no quote of its
          own, whichever path merged. The item's passage reaches the Lake as the object's `mentioned_in` assertion of
          that note run (for the types that take it, step 13). That assertion names the content, the note content ID,
          the epoch and the unit, and carries a quote (AC-11). It is one per object per run and carries the first
          written item's passage, so when a rule-hit item of the same object comes first, the second-look item's own
          passage is not the one quoted; none is written for the recorded meeting or for types that do not take it, and
          on a rerun the entry may keep an earlier run's assertion. The draft item is then the only record of the
          second-look item's passage *[amendment 28, revision 3, reading]*. Nothing new is written to the Lake; the "same"
          quote stays in the draft.
      - **The owner.** A second-look merge into the owner (a pick admitted only through an alias, the owner's guard's
        rule (b)) plans its forms as a direct merge into the owner admitted the same way:
        - `strip_owner_aliases` is unchanged: an item not matched to the owner keeps no owner form, so no owner form goes
          to another object;
        - the item's forms that are already the owner's are not added again;
        - the others are judged by amendment 25's guard as any Person's are (the owner's exemption covers only a pick
          admitted by name, and such a pick never reaches the second look) and by amendment 22.
        So a role the second look confirms as the owner ("Руководитель проекта") becomes one of the owner's forms.
      - **In a backfill** nothing changes. An enriched object that existed before the apply gains no form (SPEC-074,
        `aliases_not_added`), whether the pick was taken at once or restored by the second look; revision 2 already
        treated both alike there.
      - **The trade-off, plainly.** ~~One wrong "same" now spreads. The alias it stores makes every later mention by that
        form exempt by key (a): the merge guard does not judge it, and the second look never sees it. A later item of
        that name with no pick at all is enriched by the rule layer. A form added to the owner becomes one of his forms:
        the owner's guard then admits it by name, which also exempts it from the merge guard and the script guard, and
        the form is reserved from every other object.~~ Superseded by revision 4: the form is stored but is a hint. It
        exempts nothing, gives no rule hit and admits nothing to the owner by name; every later mention by it goes to the
        second look. It is still reserved from every other object *[amendment 28, revision 4]*. An alias in the Lake is an identity value: no code removes it, and
        taking one away is the owner's decision.
        - What bounds it: a "same" needs a quote that code finds in the note; amendment 22 never adds a form another
          object holds; amendment 25 refuses a Person's form in another script; and each such form leads, through its
          `idx_keys` run, to a draft item of layer `second_look`.
        - What it buys: ~~a first-name or a reworded mention merges the same way whichever path merged the object
          first, and later notes that name the object that way are not asked again.~~ the stored forms are the same
          whichever path merged the object first; since revision 4 a later mention by a second look's form is asked again,
          so the later decision still depends on the path (AC-20 (ii-c)) *[amendment 28, revision 4]*.
        - Revision 2 chose the other way on `DEC-322`'s weight (a wrong merge costs more than a duplicate). The
          direction weighs a history that depends on the path higher.
      - **The passage gate stays.** An item of layer `second_look` is still never shown as a known object's passage.
        Its passage is tied to the object by the model's word alone; shown as "known from", one "same" would become
        the recognition for the next. The gate no longer gives revision 2's claim that a wrong "same" never feeds a
        later second look. Items enriched later through the alias it stored (by the rule, or by a model pick exempt by
        key) are decided by code, pass the gate, and their passages are shown. This is the known limit revision 2
        named for aliases stored before the guard, now also for aliases a second-look merge stored. Since revision 4 no
        such item is made: a hint form gives no rule hit and no exemption, so the limit holds only for drafts written on
        a stand that ran revision 3 *[amendment 28, revision 4]*. Excluding them
        would mean tracing each rule hit to the run that stored its form; it is not done, since the gate only shapes
        what the model is shown and writes nothing. One path dependence stays *[amendment 28, revision 3, reading]*: the stored forms no longer
        depend on the path, but what a later second look is shown still does. A merge taken directly becomes a shown
        passage, while the same merge restored by the second look (layer `second_look`) never does, so later answers
        can differ. Letting a confirmed item's passage through, now that its forms are recorded, would remove it at the
        cost of one "same" becoming the evidence for the next; that choice is left to the product session.
      - **Versions.** Revisions 1 and 2 are not released, so `2.4` and `3.4` stand for revisions 1 to 3 together. The
        prompts and their digests are unchanged. Runs of revision 2 alone exist only on the build's and the
        measurement's stands (the Flash runs of `verify-flash-x3.md` among them). They are not migrated and accept
        nothing of revision 3: AC-20 (vii) and (viii) run again on fresh stands with revision 3 built. Revision 4 raises
        the versions to `2.5` and `3.5` *[amendment 28, revision 4]*.
      - **~~Pending the owner's word.~~ Decided by the owner on 2026-12-04 (revision 4)** *[amendment 28, revision 4]*. Revision 2's point 2 is decided by the product session's direction of
        2026-12-03 on root-level grounds, not by the owner: the session does not hold his word on it. Revision 3 is
        built on it. The product session puts it to the owner with the trade-off above. His other choice, back to
        revision 2's "no alias", is a change of `extraction/run.py` and of AC-20's cases below only. The concrete
        consequence for the owner *[amendment 28, revision 3, reading]*: once a role such as "Руководитель проекта" is his form, every later note's
        "Руководитель проекта" goes into him by key, even when it means someone else (a client's project lead), and its
        tasks and claims land on him past the merge guard and the script guard. A middle option exists: record a
        second-look merge's forms except into the owner. It is an exception by object, like the owner's guard itself,
        not a branch by type or language. Points 1 and 3
        and the narrowings stand as revision 2 left them. The owner answered on 2026-12-04 with neither choice nor the
        middle option: the forms are stored, every form a second look stored is a hint for every object, the owner
        included, and the quote rule is unchanged (revision 4) *[amendment 28, revision 4]*.
      - AC-20 checks it: (ii-b), (ii-c), (iv-b), (v-b) and (vi-b), and the automated tests. Read by a Verifier on
        2026-12-03: ready, no blocking point; notes N-21 to N-24 taken in by the orchestrator, N-25 (a decision record
        for the reversal of revision 2's weighting) passed to the product session.
    - **Revision 4: a form the second look stored is a hint** *[amendment 28, revision 4]* (2026-12-04, the owner's
      decision "An alias as a hint", relayed by the product session; translated: "a name confirmed by the second look is
      stored, but any later match by that alias never merges by code alone: it always goes to the second look again, with
      its quote"; `DEC-322`'s weighting stands, a wrong merge costs more than a duplicate). The evidence is revision 3's
      replays (`acceptance-AC-20-rev3.md`): second-look merges stored generic forms as aliases ("Созвон", "поставлю",
      "срок уточнить"), and revision 3's (iv-b) stores the role "Руководитель проекта" as the owner's form. Through
      exemption (a), or by standing in a later quote, each such form then let later items merge by code alone. The
      decision settles revision 3's open points: no exception for the owner, the quote rule unchanged, no record of a
      reversal. Revision 3's "The rule" stands: a second-look merge still plans and stores its forms as a direct merge
      does. What changes is what code may do with such a form afterwards.
      - **Hint rows: provenance from what is already recorded.** No column, no table and no store step is added. A row of
        `idx_keys` is a **hint row** when all three hold:
        1. its `form_kind` is `alias`;
        2. its `run` names a `draft_drafts` row of status `complete`;
        3. in that draft (`draft_json`'s `items`), the object items whose `object_id` is the row's object and whose
           `alias_forms` holds a form with the row's `norm_key` are at least one, and every one has layer `second_look`.

        Every other row is **strong**: a name row; the owner's recorded forms (their run is no note run); a new object's
        aliases (its item is `new` or `unsure`); a form that a `model`, `rule` or `placeholder` merge planned; a row whose
        run has no complete draft. `extraction/index.py` gains `hint_rows(store) -> frozenset` (the `rowid`s of the hint
        rows). It reads, in one query, the alias rows whose run's complete draft has a `draft_items` row with layer
        `second_look` and the row's `object_id`, then parses each such draft's `draft_json` once. Nothing else reads
        provenance.
        - Why no new column: `idx_keys.run` already names the run, and the run's draft already keeps each item's layer
          (`draft_items.layer`) and its `alias_forms`. `egress.py` already traces a form to its run this way. A column
          needs a store step, after which an older build refuses the store, and filling the column for existing rows
          needs this same derivation. Derived, it also holds on a stand that ran revision 3: its second-look forms read
          as hint rows with no migration.
        - What it costs: one query a note run, and two things become part of the index's contract: the draft's
          `alias_forms` and `draft_items.layer`. A stored draft is rewritten only to fill its Lake IDs
          (`run._fill_lake_ids`), which keeps both.
      - **Per key, any non-hint origin wins.** An object's key (normalised or Latin, step 7) is **strong** when at least
        one strong row of that object has it. A mention reaches an object **hint-only** when it meets that object's keys
        and every row it meets is a hint row; it is a **strong hit** when it meets at least one strong row. So:
        - a hint form whose key is also the key of the object's name, of a form a direct merge stored, or of the owner's
          recorded forms keeps its strength (a hint row "Ильяс" on an object named "Ilyas" meets the name's Latin key);
        - in one run, a form that a `second_look` item and an item of another layer into the same object both planned is
          strong (the row's run holds both);
        - across runs, a form is **backed**: an item `enriched` into the object with a layer other than `second_look`
          plans a form whose key the object holds only in hint rows as a form to add, not as "a form the object already
          has". `matching.alias_plan` and the batch's alias filter (`batch.build`) skip a form for such an item only when
          the object has a strong row of its key (`ObjectIndex.has_strong_form`). `ObjectIndex.add_alias(object_id,
          form, run, hint=False)` then adds a second row of that key, which is strong. ~~The Lake keeps one value per
          alias: SPEC-070's entry finds it there, writes nothing and logs no `ALIAS_ADDED`. The form counts in the run's
          `aliases` (declared), as any declared form does.~~ The form is not declared to the Lake, which holds that key
          already: in `batch.build` the Lake declaration (`lake_aliases`) keeps today's filter, no form whose normalised
          key the object holds in any row (`has_form`), so a backed form written in another spelling or case ("бекзат"
          backing "Бекзат", "Ёрлан" backing "Ерлан") never becomes a second Lake value, since the entry compares exact
          strings. Only the index write (`alias_adds`, recorded by `complete_handoff`; or `_store_step` for an object with
          no Lake ID yet) uses `has_strong_form` for an item of another layer than `second_look`, with `hint=False`. A
          backed form is not counted in `aliases` and logs no `ALIAS_ADDED` *[amendment 28, revision 4, reading]*. An item of layer `second_look`
          (`hint=True`) still skips a form the object has in any row.

        **One alias per key** *[amendment 28, revision 4, reading]*. Since backing writes a second row of a key, every reader that lists an object's
        aliases lists each normalised key once:
        - `ObjectIndex._known` lists each alias once, by its normalised key, in the form of its first row by `rowid`;
          a key that is also the name's is not listed (as before). `Known.hints` holds the listed aliases ~~whose key has
          no strong row of the object~~ neither of whose keys (normalised, Latin) has a strong row of the object *[amendment 28, revision 4, second reading, N-12]*;
        - `egress.Allowance.known` keeps an alias once when any row of its key comes from an allowed run, in the form of
          the first allowed row by `rowid`, and counts `forms_withheld` per key (a key whose every row is withheld);
        - `index_check.check` judges and counts each alias key of a Person once, in the form of its first row;
        - `MemIndex` keeps one form per normalised key, strong when any of its rows is strong.
        So the candidate block, the second look's `known:` line, the `listed` filter, `BLOCKS_FILTERED` and
        `INDEX_CHECKED` show and count a backed alias once, and the block and both prompts stay as they were. Before
        revision 4 no object held two rows of one key (`add_alias` refused it), so on any earlier store these readers
        give what they gave.

        `ObjectIndex.read_hints()` reads the hint rows once per note run, before step 11's round 1, so a form that an
        earlier note run of the same command stored counts; rows that this note run adds later are not read until the
        next. In a backfill (`types apply`) the backfill's `MemIndex` is built once per command and takes the flags
        then; the `ObjectIndex` whose `owner()` the backfill's owner's guard reads calls `read_hints()` once per backfill
        note run. Both read the same rows: no note run of `types apply` writes a hint row (a fill has no second look, and
        a backfill's `enriched` items add no form), so the two never differ *[amendment 28, revision 4, reading]*. `Known` gains `hints` (its aliases whose key is hint-only) and `strong_forms()` (its name and other
        aliases). `ObjectIndex` gains `strong_hits(type_key, mention)` and `hint_hits(type_key, mention)` (the objects a
        mention reaches hint-only); `rule_hits` keeps its meaning (any row). `MemIndex` (fill, backfill and the preview)
        keeps the same flag on each form it loads, reads it when it is built, and gains the same three methods; the
        forms it adds itself (new objects' aliases) are strong.
      - **Where a hint form counts.** In one line: a hint form never lets code merge, take a pick or exempt one; it still
        counts wherever it only shows an object, holds a merge back or reserves a key.
        - **It does not count** (strong forms and strong hits only):
          - the merge guard: `mergeguard.refuses` gets `Known.strong_forms()` (revision 1's "The forms"), so neither
            exemption (a) nor a form standing in the quote rests on a hint form. `mergeguard.py` is unchanged;
          - the owner's guard: admission by name (SPEC-074 step 11 (a): a first-person word, or an owner form by key or
            by stem) and through an alias (its rule (b)) read the owner's strong forms. So do exemption (b) of the merge
            guard, `_merge_judged`, and the owner's exemption from the script guard in `alias_plan`. `OwnerGuard` keeps
            the strong forms for `meets` and `is_alias_form`, and every form for `is_owner_form`; *[amendment 28, revision 4, reading]* `meets` tests the
            first-person list, the strong forms' keys and the stems of the strong forms directly, and never calls
            `is_owner_form`, which reads every form and is used only by `strip_owner_aliases`;
          - the rule layer of step 11 (`matching.decide`): enrichment by one rule hit (*[amendment 28, revision 4, reading]* an item is enriched by the
            rule only when its hits, every row counted and the overlay's included, are exactly one object and that hit
            is strong or an object this run made; one strong hit and one hint hit on another object make it `unsure`
            with both pairs, as two hits did in revision 3), and amendment 21's placeholder
            path, which finds its group among strong hits only (`placeholder_of(name, strong hits)`). A pick whose only
            hit is a hint is a pick outside the group: a pair, as before;
          - the fill's and the backfill's policy (`fillpolicy.decide` on a `MemIndex`): the same rules;
          - a recorded meeting's party resolved to a Person by one rule hit (`batch._party_person`): strong hits only. A
            party reached only through a hint form is unresolved (`parties_unresolved`).
        - **It still counts**, unchanged:
          - the candidate block (`build_candidates`: the rule-hit rank, `in_text`, near and stem candidates) and the
            second look's `known:` line show every form, so the block and both prompts are unchanged;
          - a hit on another object that contradicts a pick, and two or more hits that make an item `unsure` (step 11,
            amendment 11): a hint hit still holds a merge back, as before. `_merge_judged` and `decide` count it among
            the hits that do;
          - amendments 22 and 23 (`form_taken`, `taken`): a hint form is still never given to another object;
          - `strip_owner_aliases`: an owner's hint form is still never another object's alias;
          - amendment 25's script guard, on a pick and on forms, and a staged run's subtype by one rule hit
            (`stages._code_subtype`): they refuse or choose a type, never merge, and the merge guard follows them;
          - the overlay (objects this run made) holds only their names, and a backfill adds no form to an object that
            existed before it: neither ever holds a hint form.
      - **What a hint-only match does.** It goes to the second look as a pair, with the item's quote. The pair shares the
        note run's one `second_look` request and the bound of 20 pairs (`SECOND_LOOK_MAX_PAIRS`) with the refused picks, in
        answer order. Its cause is recorded as `alias_hint`; a refused pick of revision 2 has the cause `merge_unquoted`.
        There are two shapes:
        1. **A pick refused only because a hint form does not count.** The model picked a known object. The predicate over
           its strong forms refuses the pick; over all its forms it would let the pick pass. The pick is a refused pick, as
           in revision 2, with the cause `alias_hint`. A pick that the predicate refuses over all forms has the cause
           `merge_unquoted`.
        2. **A hint-only rule hit with no pick taken.** The item has no taken pick: its `match` is `new`, or the owner's
           guard or the script guard refused its pick. Its hits, the overlay's included, are exactly one known object,
           and the item's name reaches it only through hint forms. Revision 3 enriched such an item by the rule. Now it
           is a pair (the item, that object) with the cause `alias_hint`. `matching.decide` lists it in round 1's
           `refusals`, as it lists a refused pick. When shape 1 already listed the same pair (a pick refused, whose only
           hit is the same hint), it is listed once.

        The pair is shown under the label the run's candidate block gives the object asked about (in a backfill, the
        label of its `known` block). For shape 1 that is the item's `match`, as before. `secondlook.look` takes the
        block's labels for this. An object with no label there is not asked (`not_shown`).

        Round 2 decides each pair as revision 2 decides a confirmed pick. A "same" with a quote that code finds in this
        note gives `enriched` with layer `second_look` (outcome `merged`). Its forms are planned as revision 3 says; a form
        the object holds in any row is skipped. Anything else is revision 1's outcome for a refused pick: a new object of
        the item's type with one `possibly_same_as` to the object asked about (or, when the only other hit is an object
        this run made, `enriched` by the rule into it with that pair), and `merge_refused` kept. *[amendment 28, revision 4, reading]* When the item's pick
        was refused by amendment 25's script guard, the new object also keeps revision 1's pair to that refused pick:
        its `pairs` are the refused pick, then the object asked about (`[refused pick, *hits]`, as `decide` orders them).
        When the owner's guard refused it, the rewrite to `owner_guard` gives the pair to the owner, as before. A restored
        shape-2 item is `enriched` with layer `second_look` and keeps no pair; it is never an enrichment by the rule, so
        it backs nothing. Every reason of
        revision 2 that is not a confirmation is such a refusal:
        - `not_same`, `no_quote`, `quote_too_long`, `quote_not_found`, `not_answered`, `answer_invalid`;
        - `call_failed` (a refused or failed call);
        - `no_answer` (a checking run with no second-look answer and no live pass: no request is made);
        - `over_bound` (past the 20th pair), `not_shown`, `not_in_round_one`.

        It is refused and never merged. A quota answer ends the note run `not_done` `quota_exhausted`, as revision 2
        says, with nothing written.
        - **The owner.** There is no exception for the owner: a form that a second look stored into the owner is a hint
          like any other. The owner's name, his recorded pronoun, first-person words and any form of his with code
          evidence still admit a pick by name. An item named by an owner hint form ("Руководитель проекта"):
          - picking `K-0000`, it is not admitted by name; when it is not admitted through an alias either, the owner's
            guard refuses the pick, and the item is shape 2 (its only hit is the owner, through a hint form). It is asked.
            When the answer restores it, it is `enriched` with layer `second_look` and counts in no `owner_guard`.
            Otherwise the owner's guard decides it as before (`unsure`, layer `owner_guard`, a pair to the owner). The
            rewrite to `owner_guard` keeps `merge_refused` and its cause, so it counts in `owner_guard`,
            `merges_unquoted` and `merges_hint_only`;
          - admitted through an alias (an owner strong form among its aliases), it is judged by the merge guard over the
            owner's strong forms: shape 1;
          - with `match: new`, it is shape 2.
        - **The fill** makes no pick and has no second look. Its shape 2 is refused at once: a new object with the pair,
          `merge_refused` `{object_id, reason: "alias_hint"}`, and no `second_look` field.
      - **Kept and counted.**
        - The draft: `merge_refused.reason` is `merge_unquoted` or `alias_hint`. The `second_look` record of each asked or
          refused item gains `cause` (`merge_unquoted` or `alias_hint`). The draft's version is unchanged; the fields are
          additive. `matching.Decision` gains `cause`.
        - `merges_unquoted` counts once each the picks the predicate refused (over strong forms, either cause) and the
          shape-2 items, restored or not. A fill's counts its shape-2 items.
        - `merges_hint_only`, new, counts the items of cause `alias_hint` of both shapes, restored or not; it is a part of
          `merges_unquoted`. It is in `MATCHES_DECIDED` (single and staged), in `NOTE_RUN_FINISHED` (every run, fill and
          backfill included), and in the run's counts (`matching.counts`, `fillpolicy.Outcome`).
        - `second_look_asked`, `second_look_same`, `second_look_refused` and `by_second_look` keep their meaning, hint
          pairs included. `secondlook.finish`'s counts are unchanged.
      - **Log** (no form, no name, no label in any line).
        - New: `HINT_FORMS_READ` (importance 6, `run`): `forms` (the hint rows read) and `objects` (objects with at least
          one hint-only key). It is logged once per note run where step 11 or the backfill's policy reads the index, and
          once per command where the fill's `MemIndex` is built (with `run=-`). *[amendment 28, revision 4, reading]* In a backfill note run it counts
          the rows its `ObjectIndex.read_hints()` read; the command's `MemIndex` holds the same rows.
        - `SECOND_LOOK_ASKED` gains `hint_pairs` (the asked pairs of cause `alias_hint`).
        - `MATCHES_DECIDED` and `NOTE_RUN_FINISHED` gain `merges_hint_only`.
        - `SECOND_LOOK_DECIDED` is unchanged.
      - **The passage gate.** An item of layer `second_look` is still never shown. A `model` pick is shown only from a
        draft of `2.5` or later (single) or `3.5` or later (staged, fill, backfill): a `2.4` or `3.4` pick may have passed
        the guard through a form that revision 4 treats as a hint (`secondlook.VERSION_FLOOR` becomes `{2: (2, 5), 3:
        (3, 5)}`). With revision 4 a hint form gives no rule hit, so no later `rule` item comes through one. On a stand
        that ran revision 3, such `rule` items remain in its drafts and pass the gate; no version tells them apart, and
        such stands are not kept. Revision 3's path dependence of what is shown stays.
      - **Versions.** Decisions change and the draft gains fields, so the extractor version rises. The single run's
        becomes `2.5`, the staged run's `3.5`, and fill and backfill drafts take `3.5`. A note whose latest done run is
        `2.4` or `3.4` is therefore extracted again and never shortcut (step 4). SPEC-074's mentions of `3.4` are read as
        `3.5`; its writer is told. The prompts, their digests, the candidate block and the draft's version are unchanged.
      - **The trade-off, plainly.** A wrong "same" no longer spreads: its form makes no later merge by code, and every
        later mention by it is asked again. The cost is revision 2's. Each such mention takes a pair in that note's
        request. A "not same", a failed call or a full request leaves a duplicate, a person's included, and the bar
        (`DEC-333`) counts it. Revision 3's "one history, whichever path merged" now holds only for forms with code
        evidence. A first name stored by a direct merge is strong; the same name stored by a second look is a hint until
        ~~code backs it~~ a merge that code took lists it *[amendment 28, revision 4, reading]* (AC-20 (ii-c), (ii-e)).
      - **Known limits of revision 4.**
        - The candidate block and the second look's `known:` line show hint forms among the object's aliases, unmarked.
          So the model, asked about "Созвон" again, sees "Созвон" among the known meeting's names, and the form it once
          confirmed helps it confirm again. Code still requires a quote found in this note. Marking or hiding the forms
          would change the block or the pairs; that is left to the product session.
        - In the Lake an alias is an identity value with no provenance (`DEC-332`): `get_object` shows a hint form like
          any alias, and an agent reading the Lake cannot tell them apart. The hint lives only in our store. An index
          rebuilt from the Lake would lose it; no code rebuilds one today.
        - A hint form still holds merges back and reserves its key. An item named by a generic hint form ("Созвон") that
          picks another meeting is `unsure` with pairs, as in revision 3, and a new object can never take that form as
          an alias.
        - One later merge by code backs a hint form for good. *[amendment 28, revision 4, reading]* Code checks that merge's link to the object (a strong
          key of the name, a strong form in the quote, the owner admitted by a strong form, or a strong placeholder
          group), not the form itself: the form is the item's name as written or the model's alias. That is the strength every direct merge's form has had
          since revision 1.
        - *[amendment 28, revision 4, reading]* A stopped fill is taken up again with its earlier decisions as they were (`fill.earlier_items`, with no
          version check). A fill stopped under revision 3 and taken up under revision 4 keeps a rule enrichment made
          through a second-look form. Such fills exist only on stands that ran revision 3, which are not kept.
        - *[amendment 28, revision 4, reading]* The owner's own `owner --alias` (`commands.owner`) writes with `hint=False`: a form he records himself
          whose key he holds only in hint rows gets a strong row and counts in `owner_aliases_added`. His recorded word
          is code-free evidence of his own forms, as his name is.
      - **What must keep working.** Revisions 1 to 3 as amended here, and the single, staged, fill and backfill runs.
        Every injected criterion written for revisions 1 to 3 keeps its outcome when no form that a second look stored
        is used by a later note of the case; of AC-20's cases only (ii-c) uses one, and it is revised below.
      - AC-20 checks it: (ii-c) as revised, (ii-d), (ii-e), (ii-f), (iv-c) and (iv-d), the hint rows of (ii-b), (iv-b) and
        (v-b), the replays (vii) and the real half (viii), and the automated tests. The Architect's notes are
        `architect-notes-rev4.md` beside the measurement's other notes.

29. **Names from the note's own words, the note's subject, kept commitments, and a looping answer** *[amendment 29]*
    (2026-12-04; the owner's word, relayed by the product session, translated: "Pull up the projects and measure again";
    the session's direction: find why Flash misses gold objects, fix by a general rule only, keep Terra's bar, then
    three Flash runs must reach the bar of `DEC-333`). The evidence is the orchestrator's diagnosis on the recorded
    answers (`diagnosis-flash-misses.md` beside the measurement's other notes), checked by the Architect against the
    drafts and the stores (`architect-notes-a29.md`). Of the six gold objects Flash misses (39 of 45), three are missed
    by Terra too: the two deals are extracted under the bare common noun the text uses ("Раунд", "сделка"), which no
    gold form is and which no scorer should match, and the home cluster the journal is about, named in its title and
    first heading, is never extracted. Flash alone drops two commitments (one already kept, one kept only as the thing
    it concerns) and, in one of three runs, a meeting named in passing. Beside them: in two Flash runs the Project
    "сделка" of one Qadam note was `enriched` by `model` into the Project "сделка" of the Nomad Pay memo, two deals of
    two organizations in one object, which the scorer cannot see because neither name is a gold form; and one Flash
    answer (homelab-journal, run w3) looped, repeating its 11 tasks with shorter and shorter names, 50 objects where
    the other two runs gave 16 and 14. No scorer fault causes a miss (the notes, "The scorer"). This amendment makes four
    changes: three to what the model is asked, one to code.
    - **1. Names from the note's own words** (the prompts `PROMPT` and `ROOTS_PROMPT`). Today both say "`name` as
      written in the note". A thing the passage names only by a common word then gets that word as its name, so two
      deals of two notes are both "сделка": their keys are equal (exemption (a) of amendment 28), and the bare form
      also stands in any passage that says "сделку", so the guard lets a model pick of the other deal pass either way;
      the hidden merge above is that path. The rule becomes: the name the note gives the
      object, in its own words; when the passage names it only by a common word, the name is built from the note's
      words that tell which one, title and headings included; no word the note does not hold. A common word alone is
      neither the name nor an alias, and an alias never names another object.
      - **Why no bare common word as an alias** (the diagnosis proposed keeping it). An alias is a strong form
        (revision 4) once a merge stores it. A one-word form "сделка" on the Nomad Pay deal stands, by the ending
        tolerance, in any later quote holding "сделку", so a later note's pick of that deal from another deal's
        passage would pass the merge guard with no second look, and a later item named "сделка" would be one rule hit
        on it. The composed name is longer and stands only in a passage that holds all its words.
    - **2. The note's subject is an object** (the same two prompts). When the note's title (the `Title` hint of the
      header, which in the notes is also the first heading of the eligible text, for example `# Домашний AI-кластер —
      журнал`) names a thing the note is about, that thing is one object of the note, given once, named as the title
      names it without the words that only say what kind of note it is, and quoted from the heading or another passage
      of the note text. A title that names only the kind of note or a date gives nothing. What counts as the subject is
      therefore one thing per note at most, and only the thing the title names: a journal, a memo or a chat with a
      title gives its subject once, however often the text names it, and a note without a title or heading is asked
      nothing new. The quote stays a passage of the eligible text (step 10): the `Title` hint is not note text, so an
      object named only in the header and nowhere in the text has no quote found and is not written.
    - **3. A commitment is a task, even when kept** (the registry's definitions). The definitions are the module's
      (`registry_view.DEFINITIONS`, amendment 15; SPEC-074's "Definitions"), shown to both the single and the roots
      pass, so one change reaches both and no prompt rule is added. Task's definition today ("One action that
      somebody promised or was asked to do, usually with an owner and perhaps a due date.") says nothing of an action
      already done and nothing of the thing it concerns; Meeting's says nothing of a gathering named in passing. They
      become, exactly:
      - `task`: `One action that somebody promised, offered, was asked or agreed to do, usually with an owner and
        perhaps a due date. It is a task whether still open or already done, when the note says it was promised,
        offered, asked or agreed; an action only reported as done is not a task. It is an object of its own beside any
        thing it concerns.` *[amendment 29, reading]* (the reading: a journal reports many actions done; the second sentence
        repeats the first's limit, so an action is a task only when the note makes it a commitment, open or kept)
      - `meeting`: `A dated gathering of people, past or planned, also one the note names only in passing: a meeting,
        a call, a lesson or class session, a dinner.`

      `stage_blocks.STAGED_DEFINITIONS` (Work's staged line) is unchanged; Project's definition already names "a deal, a
      round of investment or a build", and the misses on Projects are of naming and subject, not of type.
    - **The new prompt text.** In `PROMPT` the line
      `` - `object`: {"id","kind":"object","type","name","aliases":[...],"match","quote"}. `name` as written in the note. ``
      becomes
      `` - `object`: {"id","kind":"object","type","name","aliases":[...],"match","quote"}. `name` and `aliases` as below. ``
      and, between the last item kind (`value`) and the paragraph "If the note records a meeting …", two paragraphs are
      added, each followed by an empty line:

      ```text
      Names. `name` is the name the note gives the object, in the note's own words, the fullest one when it gives several. When the passage names the object only by a common word that would fit any object of its kind, build the name from the words of the note that tell which one, its title and headings included: a note titled "Acme — memo" that speaks of "the deal" gives the name "Acme deal". A word may be put in its dictionary form; add no word the note does not hold. `aliases` are other names of this same object that the note writes: never the name of another object, and never a common word alone.

      The note's subject. When the note's title (the `Title` hint above, usually also the note's first heading) names a thing the note is about, that thing is an object of this note: give it once, named as the title names it without the words that only say what kind of note this is, and quote the heading or another passage of the note text that names it. When that thing is the meeting this note records (M-REC below), its item is that meeting's, with `"match": "M-REC"`, not a second object. A note titled "Acme website — journal" gives the object "Acme website". A title that names only the kind of note or a date gives no object.
      ```

      The sentence on the recorded meeting is added by the reading *[amendment 29, reading]*: when `doc_type` is `meeting_notes`
      the title's subject is the meeting the note records, which the paragraph on `M-REC` makes a label, never a new
      object.

      In `ROOTS_PROMPT` the same `object` line changes the same way, and the same two paragraphs are added between the
      `type_proposal` item and the line "Links, dates and values are asked for in a later step; do not give them now.".
      Nothing else of either prompt changes. `SUBTYPES_PROMPT`, `LINKS_PROMPT`, `BACKFILL_PROMPT` and
      `SECOND_LOOK_PROMPT` do not change (the backfill's naming: open point in the notes). The examples are English and
      name an invented organization; no word list is added. The slot keeps "The prompt slot"'s rule 4: no name of the
      persona, no machine name or path.
    - **What a name built from the note's words does to the quote, the aliases and the guard.**
      - The quote is unchanged: one passage of the eligible text, found by step 10's finder (`quotes.py`, unchanged)
        and stored with its unit and byte range. Only the name may join words from several places of the note.
      - The aliases are planned as today (amendments 22, 23, 25, revision 4): a composed name is a form like any other.
        An enriched item's composed name becomes an alias of the known object; a new object's is its name.
      - `mergeguard.stands(form, quote)` does not change and cannot start passing on a composed name: its two arguments
        are a form **of the known object** (its stored strong forms) and the item's **quote** (the note's text at the
        item's range). The item's name is never an argument. A composed name reaches the guard only in two places:
        - **Exemption (a)** (`has_key_of(item_name, forms)`): the item's name has a key of one of the known object's
          strong forms, and the quote test is skipped. Here a name the note does not hold would weaken the guard: a
          model that copies a known object's name from the candidate block (for example the Nomad Pay deal's name for
          the Qadam deal) would be exempt on that name alone. The rule below closes it.
        - **Later, as a stored form.** Once a merge or a new object stores a composed name, a later pick is judged by
          whether that form stands in the later quote. A composed form has more words than the bare noun, and every
          one must match consecutive words of the quote, so it stands in fewer passages, never in more.
      - **The rule: exemption (a) needs a name whose words are in the note.** `mergeguard.py` gains
        `grounded(name, text, ending=MERGE_ENDING) -> bool`: true when the name has at least one word and each word of
        the name, normalised and split as `stands` splits them, matches some word of `text` by `stands`'s word rule
        (equal, or the ending tolerance), in any order and at any place. It uses no Latin key: a name written in
        another script than the note is not grounded, though exemption (a) used to accept it by the Latin key *[amendment 29, reading]*. `refuses(item_name, quote, forms,
        ending=MERGE_ENDING, text=None)` gains `text`: when it is given, exemption (a) holds only when the name has a
        key of the forms **and** `grounded(item_name, text)`; otherwise the quote test decides, as for any judged pick.
        With `text=None` the function is revision 1's (amendment 28's counterfactual reading stays reproducible). Step
        11 (both rounds, `_refusal_cause` over strong forms and over all forms alike) and the backfill's policy pass the
        note's eligible text. A pick that loses exemption (a) this way and that the quote test refuses is a refused pick
        like any other (cause `merge_unquoted`, or `alias_hint` as revision 4 says) and goes to the second look.
        Exemption (b) (the owner by name), (c)–(e) and the order of the checks are unchanged. The rule names no word,
        type or language; it is `stands`'s word rule applied to the note.
      - **A name in a table (29 December 2026).** A name is looked for in the note's text as written and, beside it, in a reading
        where the tags of a table, `<br>`, references, escapes and the signs `< > | = ~` stand apart from the words. In that
        reading a name is in the note when one cell holds every word of it, or when the cells of one row (`<tr>`) that hold words of
        the name and no other word hold every word of it together (a table written with pipes is found in the text as written); a quote names an object only when one cell holds the name. A
        fill reads the stored text and, beside it, its items' own passages. Neither the stored keys nor the note's text that a
        model reads are made from this reading.
      - **The rule layer reads the same evidence.** Exemption (a) exists because an equal key is the rule layer's own
        evidence (amendment 28): an item whose pick the guard refuses, and whose name has a rule hit on that same
        object, is enriched by the rule all the same (step 11's branch "exactly one strong rule hit"). So grounding
        exemption (a) alone would change nothing. For an item whose name is not grounded in the note, **every rule hit
        on a known object counts as hint-only** (revision 4): it never enriches by the rule, never makes a placeholder
        group, and admits no pick. A rule hit on the owner whose name the owner's guard admits (`guard.meets`, the test of
        exemption (b)) is not withdrawn: the owner is never made a pair by grounding *[amendment 29, reading]*. Revision 4's two shapes then apply unchanged: a pick the predicate refuses is shape 1;
        an item with no pick taken whose only hit is such an object is shape 2, a pair put to the second look and
        restored only on a "same" with a quote found in the note. Its cause is the new `name_ungrounded` (a shape-1 pick
        keeps `merge_unquoted` or `alias_hint`, and its pair is listed once, as revision 4 says). A hit on an object this
        run made (the overlay) is from the same note and is unchanged. Contradicting hits still hold a merge back, as a
        hint hit does. ~~The fill reads no note text and is unchanged;~~ The backfill reads the note and applies the
        rule. The fill applies it too: `fillpolicy.decide` gains `text`, and the fill passes the `eligible_text` block
        stored with the draft's run (`draft_blocks`, the block the backfill already reads), so an ungrounded name among
        a proposed type's instances is neither exempt by key nor merged by rule; a pick so refused, or a rule hit so
        withdrawn, ends as the fill ends its hint-only rule hits (revision 4: `unsure`, a new object with
        `possibly_same_as`, no second look). A run with no stored block passes `text=None` (revision 1's reading) *[amendment 29, reading]*.
      - **What it costs**, counted by the Architect on the recorded stores (stand-ra4, stand-rc4, stand-w1 to w3), no
        model call: of 88 / 72 / 72 / 64 / 62 model merges exempt by key, 3 / 1 / 1 / 4 / 0 have a name with a word not
        in the note (mostly tasks a later note words differently, such as "поставить ИБП для mb-2"); each now goes to the
        quote test and, when that fails, to the second look. No Person among them. No `rule` merge across notes has an
        ungrounded name (the only `rule` merges on these stores are w3's loop, within one answer).
      - **Counted.** `key_ungrounded`: the items whose name has a key of a known object's strong forms (a pick exempt by
        key, or a rule hit) but is not grounded, in `MATCHES_DECIDED` and `NOTE_RUN_FINISHED` (single, staged, backfill
        ~~; a fill's is 0~~, fill *[amendment 29, reading]*). Shape-2 items of cause `name_ungrounded` also count in `merges_unquoted`, as revision 4's
        shape-2 items do, and not in `merges_hint_only`. The draft's `merge_refused.reason` and the `second_look` record's
        `cause` may be `name_ungrounded`; `SECOND_LOOK_ASKED hint_pairs` counts cause `alias_hint` only. No form, name or
        quote is logged.
      - **Known limit.** A name whose words are all in the note can still be built wrongly (the right words, another
        individual): grounding proves the words are the note's, not that the name is right. ~~A word of 3 letters or fewer
        must be equal, any longer one is matched with the ending tolerance~~ A word of 3 letters or fewer is kept whole
        and the note's word may be up to 2 letters longer ("мой" grounds in "мойка"); a longer word keeps all but its
        last 2 letters (never fewer than 3); a word holding a digit must be equal *[amendment 29, reading]*; so common short words
        ground easily. And a
        bare common noun the model still gives as a name ("сделка") is in the note, so it is grounded and exempt by key
        as before: against the hidden merge this rule adds nothing, and change 1 rests on the prompt. AC-21 checks the
        deals from the drafts for that reason.
      - **Known limits found by the reading** *[amendment 29, reading]*.
        - A fill of an owner-accepted subtype under Person (for example a proposed "Student") whose instance copies a
          fuller name than its note writes is not grounded: it becomes a new Person with a `possibly_same_as` pair instead
          of the rule merge it used to make. AC-21's runs apply no fill, and the pair keeps the duplicate visible to the
          owner *[amendment 29, second reading, N-16]*.
        - A name in another script than its note (no Latin key) is not grounded: a pick it used to exempt goes to the
          quote test and, refused, to the second look.
        - The word rule does not reach a dictionary form whose stem changes, common in verbs ("отправлю" for
          "отправить", "напишу" for "написать"): a task so named is not grounded; its merge goes to the second look,
          and a refused one is a duplicate task, which AC-21 reports among duplicates of all kinds.
        - The `Title` seed is the guide's identity row and may hold words the eligible text does not (on the persona
          corpus every `Title` seed equals the first heading). A name built from such words is not grounded, by design,
          and a subject named only there has no quote and is not written. A title naming a person over a body that
          writes the given name only ("Переписка: Марат Оспанов" over "Марат") makes a subject Person whose full name
          is not grounded, so a pick of the known person goes to the second look; when the second look does not
          answer "same", or the pair is past the cap, the person is duplicated and the bar fails, visibly (AC-21's
          report, item 3). The persona's telegram and chat notes carry no `Title` seed.
        - The pairs a second look may ask are capped (20 a request, taken in answer order); more tasks and the new
          cause share the cap with persons, so a person late in a long answer can fall past it (`over_bound`).
          AC-21 reports the largest `pairs` plus `not_asked` per note; a Person past the cap is the first thing to
          change.
    - **4. A looping answer** (code, model-agnostic). Repetition under greedy decoding is a known failure of any model
      at temperature 0; w3's homelab-journal answer is one. Its shape, read from the draft: the 11 tasks o7–o17, then
      the same tasks with shorter names (o18 "перенести Hermes" after o10 "перенести Hermes с mb-3 на mb-1"), then one
      word (o29 "перенести", o40 "перенесли"), each quote cut from the first's. Three persons named in one sentence share
      one quote too, and so do a task and the product it concerns ("поставить ИБП для mb-2" and "ИБП"), so the quote
      alone cannot decide.
      - **A repeat.** An object item B of an answer is a **repeat** of an earlier object item A of the same answer when
        all hold:
        1. both have a found quote (step 10), neither is of a reserved type, and neither has `match` `M-REC`;
        2. they have the same final type (in a staged run, after the subtypes pass);
        3. they have the same `match` as given (both `new`, or the same label);
        4. B's byte range lies within A's (A's start ≤ B's start and B's end ≤ A's end, in the unmarked body);
        5. B's name stands in A's name: `mergeguard.stands(B's name, A's name)`, with `MERGE_ENDING`.

        A is the first such earlier item in answer order. When A is itself a repeat, B is a repeat of A's kept item.
        The **kept item** is the first, fullest item of the run of repeats: the earliest, whose name holds the others'.
      - **Only in a looping answer.** The rule acts only when the answer holds at least `REPEAT_MIN = 3` repeats (one
        named constant). With fewer, no item is a repeat and nothing changes. One or two such pairs can be a real
        compound name (a product "Grok-бот курса" whose passage also names the product "Grok", quoted inside it); a
        loop repeats many.
      - **What a repeat does.** It makes no object and adds no form: its name and aliases stay in its draft item only.
        It is not decided by step 11 (no pick, no pair, no merge guard, no second look, no owner's guard) and is not
        written (no `mentioned_in` of its own). Its draft item gets `decision` `repeat`, `repeat_of` (the kept item's
        stored ID) and, after step 11, `object_id` (the kept item's object). Every `link`, `value` or `date` item that
        names it resolves as if it named the kept item (`batch.endpoint`); a link whose two ends then resolve to one
        object makes no claim and stays in the draft (counted `links_self`, in `BATCH_BUILT` *[amendment 29, reading]*). A repeat's draft row is never a second
        look's passage: its `decision` is none of those the passage selection takes.
      - **Where it runs.** Once per answer, in single, staged and backfill runs, after step 10 (in a staged run after
        the range check of links) and before step 11's round 1, so both rounds see the same repeats. A staged run's
        links pass still lists every roots object, repeats included; their links resolve as above. The inbox fill
        makes no answer: it skips a stored item whose `decision` is `repeat`. The schema check and its limits
        (`too_many_items`) are unchanged.
      - **What is kept, recorded and shown.** Kept: the kept items, decided as before. Recorded: `repeats` (the items
        made repeats) in `MATCHES_DECIDED` and `NOTE_RUN_FINISHED` (a fill's is 0) and in the run's counts; a new event
        `ANSWER_REPEATS` (importance 6, `run`, `stage` `single`, `roots` or `backfill`, `items` (object items of the
        answer), `repeats`, `kept` (kept items that have at least one repeat)), logged only when the rule acts, with no
        name, form or quote. The stored draft shows each repeat with `decision`, `repeat_of` and `object_id` (additive;
        the draft's version is unchanged). `export` writes a repeat item with `resolved_to` its kept item's and
        `merged_by: "repeat"`, so a collapse the gold calls wrong is a wrong merge in the scorer's count, not a hidden
        loss.
      - **Counted on the recorded answers** by the Architect, no model call, over the 17 scored exports of this
        measurement's folder (`acceptance/score/{ra3,rc3,rfl}`, `acceptance-rev3/score/{ra3r,rc3r,rflr,rflr-attempt1}`,
        `acceptance-rev4/score/{ra4,rc4,rfl4}`, `acceptance-flash/{f1,f2,f3,t1}`, `acceptance-flash-w/{w1,w2,w3}`),
        conditions 1–5 without the threshold: 29 repeats, all in w3's homelab-journal; 0 in every other answer. With
        the quote containment alone (conditions 1–4) the count is 150, 114 of them outside the loop, among them two
        persons in one sentence ("Кайрат Бейсенов", "Лейла Хасанова") and two products in one line ("Telegram",
        "Google Docs"), which is why condition 5 stands. On w3's answer the rule keeps 21 of 50 object items: the
        person, the 5 products, the 11 first tasks, o19 (quoted from another passage) and three items that reword
        rather than shorten ("подумать отдельно", "прогнать на старых домашках", "обещал").
      - **Known limits.** A loop that rewords instead of shortening, or whose repeat quotes another passage (w3's o19
        "перенести агента проверки домашних заданий", quoted from a later line than o9's), is not caught. In an answer
        that holds at least three repeats, a real compound name of the shape above is collapsed with the rest; the
        export shows it to the scorer. A loop is not refused or truncated: the answer's later items (in w3 all its
        links) are kept.
    - **Versions and digests.** The single prompt's digest (the slot's, now `0f770346…`) and the roots prompt's change,
      so `staged_digest()` changes; the subtypes, links, backfill and second-look digests do not. The definitions
      change the registry block's text but not the registry version, and decisions change (the guard's text, the
      repeats), so the extractor version rises: the single run's to `2.6`, the staged run's to `3.6`; fill and backfill
      drafts take `3.6`. A note whose latest done run is `2.5` or `3.5` is extracted again (step 4). The second look's
      passage gate keeps its floor (`2.5`, `3.5`): a `2.6` or `3.6` pick passed the guard too. On a kept store a `2.5`
      or `3.5` pick that was exempt by a key its note does not hold (3 / 1 / 1 / 4 / 0 on the recorded stores) can
      still be shown to a later second look as evidence; AC-21's fresh stands have none, and a kept store is
      re-extracted by step 4 before its drafts are read again *[amendment 29, reading]*. The new digests are
      recorded in the task's work log and checked by the Verifier against this text. SPEC-074's mentions of `3.5` are
      read as `3.6`, and ~~its AC-14's slot digest `0f770346…`~~ the slot digest `0f770346…` wherever it names it (three
      places at this writing, AC-14 among them) *[amendment 29, reading]* as the new one; its writer is told. **A change of the
      module's definitions raises the extractor version as a prompt change does**: an automated test pins the SHA-256
      of the rendered registry block of the base registry for the single run and for the roots pass beside the two
      versions, so neither can change without the other.
    - **The recorded answers after this change.** A replay injects old answers: it exercises the code (the repeats,
      the grounded exemption) but says nothing of the new prompts or definitions. So Terra's bar is checked by a live
      run, not by replay: AC-21. ~~Two staged runs and one single run~~ **One live staged Terra run**, the path the bar
      is held on (the product session's direction of 2026-12-04: a modest check; every new answer is recorded, so later
      checks replay it). The single run's prompt change is checked by injected cases and automated tests only (the
      rendered request equals this text, AC-21 (i-b)); a live single run is not part of this acceptance *[amendment 29]*.
    - **Cost** *[amendment 29]* (low by about 2.3 times; revision 2's "Cost" below replaces this paragraph *[amendment 29, revision 2]*), estimated at about $0.005 a Terra call (the diagnosis's figure, 34–35 calls a staged
      run of 17 notes) and the Flash spend recorded on Wafer (about $0.018 a run, `verify-rev4-and-wafer.md`): one
      Terra staged run about $0.17 plus about $0.015 of second look, about $0.19; Flash three runs about $0.06. About
      $0.25 in all without retries, ~~budgeted at twice that, $0.50,~~ within `DEC-341`'s $3 a task. At amendment 26's
      list-price estimate ($0.39 a staged Terra run) the ceiling would be about $0.45. ~~the Verifier reads the pinned
      providers' prices before the runs, states the estimate, and stops at $0.90.~~ **One stop** *[amendment 29, reading]*: before
      the runs the Verifier states the estimate E from the pinned providers' prices, the retries AC-21 allows (three
      attempts a run) included at their worst, and starts no further call once the spend reaches 2E or $0.90,
      whichever is lower. A run stopped this way is not measured, and the criterion stays open.
    - **The scorer** (`xt.py`, the measurement's own code, read only). It matches an item by
      its name and aliases, normalised (`norm`, `base_form`), against the gold's forms (the gold name, its form
      without parentheses and before " — ", its aliases) and the blind hand matches; any form of any type finds a gold
      object. No fault of it causes the six misses: a bare "сделка" matches no gold form, rightly. Three observations,
      none changed here:
      1. A merge of two objects whose names match no gold form is invisible to it (the hidden "сделка" merge). A hand
         match scoped to one note ("сделка" in the Nomad Pay memo is `nomad_deal`) would show it; that is a change of
         `xt.py` and `manual-matches.toml`, the measurement's owner's. AC-21 checks such merges from the drafts.
      2. It scores the aliases the model declared, including forms amendments 22 and 25 refused to store, while
         amendment 20 counts the bar on what reaches the Lake. A declared alias naming another gold object counts as a
         wrong merge that never happened. Where the fix belongs (this module's `export`, or the scorer) is the product
         session's to choose; AC-21 reports any such case apart.
      3. Its forms are exact, so a reworded name ("прислала разбор домашних заданий") is not matched. New forms go
         through the measurement's blind hand-match pass, not through this acceptance: the gold and the hand matches
         are not changed while AC-21 runs.
    - **What must keep working.** Amendments 1 to 28 as amended, the single, staged, fill and backfill runs, and every
      injected criterion: an injected answer holds fewer than three repeats (else its case says so), and a pick
      exempt by key in an injected case has a name whose words are in its note, so outcomes stay as written; the
      Implementer reports any that does not, with its cause. The persona's bar of AC-14, SPEC-074's AC-13 and AC-20
      (viii) is measured again by AC-21's live runs; their earlier results stand as records of the earlier prompts.
    - AC-21 checks it. The Architect's notes are `architect-notes-a29.md` beside the measurement's other notes.
    - **Revision 2: a known form that does not tell an individual apart merges nothing by code** *[amendment 29, revision 2]*
      (2026-12-04; the product session's direction after AC-21 (viii), translated: "a merge resting only on weak
      evidence goes to the second look instead of merging by code". The product session also restated the owner's
      standing rule: no word lists, no stop-lists of generic nouns, no per-language branches, and a structural rule
      preferred.) ~~This revision is a draft until one reading by a Verifier.~~ Read by a Verifier on 2026-12-04
      (`review-amendment-29-rev2.md`): not ready, with two blocking points. B-1 (the sharing test reached persons with
      different first names) and B-2 (the digests compared in AC-21 (i-b)) are resolved as the reading wrote them; the
      notes are taken in or answered in the Architect's notes. The reading set the revision `ready` once both are fixed
      as written, with no further reading *[amendment 29, revision 2, reading]*. The Architect's notes are
      `architect-notes-a29-rev2.md` beside the measurement's other notes.
      - **The evidence.** Three live Flash runs on amendment 29 (a29f1–a29f3, `measurement-flash-a29-x3.md`,
        `acceptance-flash-a29/analysis2.txt`) score 41 / 42 / 42 of 45. The scorer counts 0 wrong merges and 0
        duplicate persons in each. AC-21 (viii)'s second check finds two merges that the scorer cannot see:
        - **a29f1.** The Product "AI-агенты для розничных сетей" (claude-qadam-dd, qadam-memo) has the stored aliases
          "агент" and "агенты", declared with it as a new object. It takes, by `model`, the item "прототип своего
          агента" of telegram/arman ("Хочу вживую показать прототип своего агента, пока он сырой").
        - **a29f2.** A Product named only "агент" (gpt-teaching-format: "люди собирают своих агентов на своих задачах")
          takes, by `model`, three more items: "агент остатков" (sozvon-sanzhar: "в основном под агента остатков и
          прогноз закупок"), "агент" (telegram/arman: "прототип своего агента") and "первый агент" (telegram/aliya:
          "Демо первого агента запишу к 15-му"). These are four different agents in one object.

        In each case the model picked the known object, and the merge guard let the pick pass. The reason is that a
        one-word form of the object ("агент" or "агенты") stands in the quote by the ending tolerance, or the item's
        name has its key and is grounded, because the word is in the note. Amendment 29's naming rule did not stop
        Flash from naming a product "агент" or declaring "агент" as an alias. Grounding cannot help: a bare word that is
        in the note is grounded (amendment 29's known limit). ~~The same shape also joins a29f2's Work "домашка" across
        three notes, a doubtful candidate in the report.~~ a29f2's Work "домашка", joined across three notes, stays a
        doubtful candidate: the rule does not send it, because "домашка" and "домашек" differ by more than `shares_word`
        allows, so AC-21 (xii) judges it by (viii)'s default rule *[amendment 29, revision 2, reading]*.
      - **Terms.**
        - A form's **words** are the words `stands` splits: normalised, then split on spaces. "AI-агенты" is two words,
          "Qwen3" is one.
        - A pick's **evidence** is the set of the known object K's strong forms (revision 4) on which the guard lets
          the pick pass. That is:
          - each strong form whose key the item's name has, when the name is grounded (exemption (a) as amendment 29
            sets it);
          - and each strong form that stands in the item's quote.
        - A strong form F of K is **weak for an item of type T** when both of these hold:
          1. F has exactly one word.
          2. ~~F stands in a stored form (name or alias, strong or hint) of at least one other known object, by
             `mergeguard.stands(F, form)` with `MERGE_ENDING`.~~ F's one word matches, by `mergeguard.shares_word`, a
             word of a stored form (name or alias, strong or hint) of at least one other known object *[amendment 29, revision 2, reading]*. That other
             object must be of a type compatible with T, the item's type *[amendment 29, revision 2, reading]*: `registry.compatible`, which means the
             same type, an ancestor or a descendant. Siblings and other branches do not count. When the caller holds
             no registry, only the same type counts.

          `shares_word(f, w, ending=MERGE_ENDING) -> bool` *[amendment 29, revision 2, reading]*: two words match when they are equal, or when `f` holds
          no digit, one of the two begins with the whole of the other, the shorter has at least `MIN_KEPT` (3)
          characters, and the longer is at most `ending` characters longer. Unlike `stands`, it cuts no letter from the
          end of `f`. So "агент" matches "агента" and "агенты", and "qwen" matches "qwen3". "марат" does not match
          "мария", and "ербол" does not match "ербулан". `stands`, `refuses` and `evidence` keep the ending tolerance as
          before; `shares_word` is used only for condition 2. The reason: with `stands`, a five-letter word keeps only
          three letters, so "Марат" would stand in "Мария" and "Марина", "Айдар" in "Айдана", "Ербол" in "Ербулан". A
          first name would then become weak whenever any person with a name starting with the same three letters is
          known.

          "Known" means the index as step 11 reads it for this note run: the objects of earlier runs, the owner
          included. The objects this run made (the overlay) are not counted.
      - **The rule.** It names no word, no type and no language: the store itself shows that a one-word form does not
        tell an individual apart, because the form already fits another object of the same kind.
        - **A weak pick.** The guard's predicate lets the pick pass over K's strong forms (no `merge_unquoted` and no
          `alias_hint`), and every form of its evidence is weak. The pick is refused as a shape-1 pick of revision 4,
          with the new cause `form_weak`, and goes to the second look. It is restored only on a "same" with a quote
          found in the note.
        - **A weak rule hit.** A strong rule hit on K (an equal normalised or Latin key) is weak when every strong form
          of K whose key the item's name has is weak. It counts as hint-only, as revision 4 sets it out:
          - it never enriches by the rule;
          - it makes no placeholder group;
          - it admits no pick.

          An item with no pick taken whose only hit is such an object is shape 2 of revision 4, with cause `form_weak`.
          A rule hit on the owner that the owner's guard admits by name (`guard.meets`) is not withdrawn, as for
          grounding.
        - **What still merges by code.** A pick with at least one form of its evidence that is not weak still merges
          by code. Examples are a form of two or more words that stands in the quote, or a one-word form that fits no
          other known object of a compatible type: a person's first name among the persons ("Марат"), or "ChatGPT"
          among the organisations.
        - **The exemptions are unchanged.** These stay as they are:
          - (b), the owner by name;
          - `M-REC`;
          - an object this run made (the overlay);
          - a repeat, which is never decided;
          - the fill's own new objects.
      - **Where it sits in the order of checks.** The checks below run for each object item in step 11 (both rounds),
        in the backfill's policy and in the fill's policy (`fillpolicy.decide`), in this order:
        1. The rule hits are read and split into strong and hint-only (revision 4).
        2. Grounding withdraws the strong hits of an ungrounded name (amendment 29).
        3. **The weak test withdraws weak strong hits (new).**
        4. `M-REC` is checked.
        5. The owner's guard is applied.
        6. The script guard is applied (amendment 25).
        7. The placeholder is checked. It uses strong hits only, so a hit withdrawn in step 2 or 3 makes no group.
        8. The type check, and `M-REC` on an item that is not a meeting.
        9. The merge guard. `_refusal_cause` runs as amendment 29 sets it: the grounded exemption (a), then the quote
           test over strong forms, then over all forms. It gives `merge_unquoted` or `alias_hint`. **Only when it gives
           neither does the weak test of the pick's evidence run, and it may give `form_weak` (new).**
        10. The rule-hit branch and shape 2. The shape-2 cause is `name_ungrounded` when grounding withdrew the hit,
            else `form_weak` when the weak test withdrew it, else `alias_hint`. A shape-1 pick keeps its own cause.

        An item that is both ungrounded and weak takes `name_ungrounded`, because grounding runs first. The fill ends
        a weak pick or a weak hit as it ends its hint-only rule hits (revision 4): `unsure`, a new object with
        `possibly_same_as`, and no second look.
      - **In code.**
        - `mergeguard.py` gains three pure functions:
          - `one_word(form) -> bool`;
          - `shares_word(f, w, ending=MERGE_ENDING) -> bool`, as defined under "Terms" *[amendment 29, revision 2, reading]*;
          - `evidence(item_name, quote, forms, ending=MERGE_ENDING, text=None) -> list`, the forms on which a pick
            passes. `refuses(...)` is unchanged and equals `not evidence(...)`; a test pins this.
        - `ObjectIndex` (`index.py`) and `MemIndex` (`inbox/memindex.py`) gain ~~`shares(form, object_id, type_key,
          registry) -> bool`~~ `shares(form, object_id, item_type, registry) -> bool` *[amendment 29, revision 2, reading]*. It tells whether a known
          object other than `object_id`, of a type compatible with `item_type` (the item's type, not the known
          object's), has a stored form with a word that matches the one-word `form` by `shares_word` *[amendment 29, revision 2, reading]*.
          - **How it is read** *[amendment 29, revision 2, reading]*: once per note run, from `idx_keys`, as `read_hints` is, into a map sorted by word,
            from each normalised word of a stored form to its object IDs and types. A lookup is the exact word plus
            two prefix ranges: the words that begin with `form`, and the prefixes of `form` that are at least
            `MIN_KEPT` letters long. So a pick costs a few lookups whatever the store's size, and no `stands` runs
            over every form.
          - No table or column is added.
        - `matching.decide` and `fillpolicy.decide` make the withdrawal and give the cause. `Decision.cause` may be
          `form_weak`, and `matching.counts` gains `form_weak`.
      - **Counted and logged.** No form, name or quote is logged, and no new event is added.
        - `form_weak` counts the items whose pick or strong rule hit the weak test refused, whether or not the second
          look restores it. It appears in `MATCHES_DECIDED` and `NOTE_RUN_FINISHED` for single, staged, backfill and
          fill runs.
        - These items also count in `merges_unquoted`, as revision 4's shape-2 items and `name_ungrounded` do. They do
          not count in `merges_hint_only`.
        - `SECOND_LOOK_ASKED` gains `weak_pairs`, the asked pairs of cause `form_weak`. `hint_pairs` keeps
          `alias_hint` only.
        - The draft's `merge_refused.reason` and the `second_look` record's `cause` may be `form_weak`.
      - **Alternatives weighed** (counts in the table below; reasons in the notes).
        - **(a) The number of words alone**, so that every one-word form is weak. It catches the four agents. But it
          sends 17–30 merges a run to the second look, 9–13 of them Persons (first names), together with brands
          ("ChatGPT", "Telegram", "Claude"). Each such Person becomes a duplicate person whenever the second look
          answers "not same", fails, or is cut by the cap. `DEC-333`'s bar of 0 duplicate persons would then rest on
          every second-look call. Rejected.
        - **(b) Document frequency** of the form's word over the store's eligible texts. It does not separate the
          cases: on a29f2 "агент" is in 13 of 17 notes, but "домашка" is in 6, "Telegram" in 5, and a person's first
          name in up to 5. A threshold is a number fitted to one corpus size. It grows with the store and depends on
          the order the notes are processed in. Rejected.
        - **(c) Letter case.** It works only in cased scripts. A common word that starts a sentence is capitalised,
          and the store holds "Созвон" and "Раунд". Rejected.
        - **The product's first suggestion:** a single token that is neither the object's full name nor an alias
          stored by a direct, quoted merge. It misses a29f2 entirely, because the object's own name is the bare word
          "агент". It also sends 6–10 Persons a run, the first names declared as aliases by new objects. Rejected.
        - **The product's second suggestion:** weigh a form by how many different known objects it already matches.
          Taken as condition 2, limited to one-word forms and to compatible types:
          - Counting objects of any type instead sends 9–19 merges a run and 7–10 Persons, because a first name stands
            in a task's name, as in "написать Марату".
          - Counting forms of any length instead adds two tasks on a29f2 (measured with the first draft's `stands`
            test), with no gain on the hidden merges.
          - Using `stands` for the sharing instead of `shares_word` reaches persons with different first names
            ("Марат" and "Мария") *[amendment 29, revision 2, reading]*.
        - **Chosen: (d), a combination** of (a) and the product's second suggestion.
      - **Measured on the recorded stores.** Read-only, with no model call, using the built `mergeguard`, `hint_rows`
        and `registry.compatible`. The rows counted are the cross-note merges by code: items `enriched` by `model` or
        `rule` into an object of an earlier run, the owner apart. Forms are the `idx_keys` rows of runs started before
        the item's run. The text is the run's `eligible_text` block. The counts are counterfactual: in a replay, a pick
        no longer merged changes what later notes see.

        | Store | Merges by code | Sent to the second look | Of them Persons | By type | Largest pairs in a note, before → after | Notes newly asking |
        |---|---|---|---|---|---|---|
        | stand-a29f1 (Flash) | 58 | 2 | 0 | product 1 (arman's "прототип своего агента"), meeting 1 ("созвон") | 4 → 4 | 1 |
        | stand-a29f2 (Flash) | 65 | 3 | 0 | product 3 (the three agent items) | 4 → 5 | 2 |
        | stand-a29f3 (Flash) | 53 | 0 | 0 | – | 3 → 3 | 0 |
        | stand-ra4 (Terra) | 77 | 3 | 0 | project 2 ("поток"), product 1 ("Qwen") | 5 → 5 | 1 |
        | stand-rc4 (Terra) | 67 | 2 | 0 | project 1 ("поток"), product 1 ("Qwen") | 5 → 5 | 0 |
        | stand-w1 (Flash) | 65 | 2 | 0 | meeting 2 ("созвон") | 3 → 4 | 0 |
        | stand-w2 (Flash) | 55 | 4 | 0 | meeting 2 ("созвон"), product 2 ("Telegram") | 2 → 3 | 2 |
        | stand-w3 (Flash) | 55 | 1 | 0 | meeting 1 ("созвон") | 3 → 3 | 0 |

        The table is measured with `shares_word` *[amendment 29, revision 2, reading]*. The first draft, with `stands` in condition 2, sent 5 on a29f2
        (the two "домашка" items as well) and 4 on ra4 ("проверка" as well), and the reading reproduced those figures.
        Every cross-note merge on the eight stores is of layer `model`: no cross-note `rule` merge exists, so the weak
        rule hit is shown only by AC-21 (x-b) and the tests *[amendment 29, revision 2, reading]*.

        Under (a), word count alone, the same stores would send 23 / 25 / 17 / 30 / 27 / 26 / 21 / 26 merges to the
        second look, Persons 11 / 11 / 11 / 13 / 11 / 10 / 9 / 12, and the largest note would reach 7 / 6 / 4 / 6 / 6 /
        5 / 5 / 5 pairs. Counting stored hint forms in condition 2 changes no figure.
      - **The pair cap and one request a note.** Both are unchanged: 20 pairs a request, one request a note, pairs in
        answer order. The rule adds at most one or two pairs to a note, and the largest note reaches 5 of 20. It adds a
        second-look request in at most 2 notes of a run (a29f2, w2) and in 0 or 1 elsewhere *[amendment 29, revision 2, reading]*. No Person is among the
        added pairs on any of the eight stores. A Person is sent only when another known person of a compatible type
        has a name word that equals the first name or extends it by at most 2 letters; only then does the bar of 0
        duplicate persons rest on the second look through this rule *[amendment 29, revision 2, reading]*.
      - **Terra's bar.** On ra4 and rc4 the rule sends ~~4~~ 3 *[amendment 29, revision 2, reading]* and 2 merges, none of them a Person. A pick sent to the second
        look either stays merged on a "same", or becomes a new object with a `possibly_same_as`. The scorer finds a
        gold object by any item, so "found" cannot fall. A wrong merge can only disappear. Duplicate persons are
        untouched. What can rise is duplicates of other kinds (at most 3 and 2 *[amendment 29, revision 2, reading]*), which are outside the bar.
      - **Known limits.**
        - **The first of a kind.** A one-word form that no other known object of a compatible type holds yet still
          merges by code. If the first two notes to name agents both give a Product "агент", the second merges into
          the first. The prompt's naming rule stays the first defence, and AC-21 keeps its second check.
          *[amendment 33]* ~~Closed by amendment 33: a one-word form anchored in no fuller form of its object is weak.~~
          Closed by amendment 33 for a known object whose strong forms hold the word in no fuller name; a common word
          stored beside a fuller name of its object still merges by code *[amendment 33, reading B-2]*.
        - **Order.** Whether a form is shared depends on what is known when the note runs. A replay in another order
          can differ.
        - **Right merges also go to the second look.** A right merge whose one-word form also fits another object (a
          brand inside a longer product name: "Telegram", "Qwen") goes to the second look. That is a cost. When the
          second look refuses, it leaves a duplicate that is not a Person.
        - **Two persons with the same first name.** A one-word pick of either goes to the second look. This is
          intended, and the pair counts toward the cap.
        - **Longer generic forms.** A generic form of two or more words ("первый агент", "созвон 3 ноября") is never
          weak.
        - **The bar still rests on the prompt and on (viii)** *[amendment 29, revision 2, reading]*. This rule does not lift AC-21's second check. On the
          recorded runs the agents are caught only because earlier objects already held the word ("агент, который
          разбирает заявки…", "агент для сверки счетов поставщиков", "лицензия платёжного агента"). A run in another
          order, or a corpus without such objects, depends on the prompt's naming rule alone. A live run with a
          first-of-a-kind merge fails (viii) by its default rule, and (xii) does not excuse it. The next lever is the
          prompt, which needs a paid check.
        - **Names one or two letters apart** *[amendment 29, revision 2, reading]*. A name that extends another by at most 2 letters still counts as
          shared: "Ербол" and "Ерболат", "Алия" and "Али", and the inflected forms of one name. A one-word pick of
          such a person goes to the second look.
        - **The fill makes a duplicate Person without asking** *[amendment 29, revision 2, reading]*. In the fill (`fillpolicy.decide`), a weak Person
          pick or hit ends `unsure`: a new Person with `possibly_same_as`, every time, with no second look. With two
          known people of the same first name, a third note of the inbox naming that first name always gives a third
          Person.
        - **Script** *[amendment 29, revision 2, reading]*. `shares` compares normalised words, while rule hits also match by the Latin key. A form stored
          in another script ("Yerbol Zhumabaev" against "Ербол") does not make a form weak.
      - **The second look is unchanged.** It shows the known object's passages and asks. A "same" with a quote found
        restores the pick. The forms that a second-look merge stores are hint rows (revision 4), so a later pick through
        them is asked again. (Its request's wording is changed by revision 3 below *[amendment 29, revision 3]*.)
      - **Versions.** The change is code only. These do not change:
        - the prompts and their digests (the slot's and `staged_digest()`);
        - the definitions and the rendered registry blocks;
        - the draft's version;
        - `secondlook.VERSION_FLOOR` and `SECOND_LOOK_MAX_PAIRS`.

        Decisions change, so the extractor version rises: the single run's from `2.6` to `2.7`, the staged run's from
        `3.6` to `3.7`, and fill and backfill drafts take `3.7`. Amendment 29 is not accepted, but live `3.6` drafts
        exist (a29f1–a29f3, a29t, a29t2), so the version rises as revision 4 did. A note whose latest done run is
        `2.6` or `3.6` is extracted again (step 4). The second look's passage gate keeps its floor (`2.5`, `3.5`). A
        `3.6` pick that rested on a weak form can be shown as evidence only on a kept store, and step 4 re-extracts such
        a store first.

        The pin test of amendment 29 (the rendered registry block's SHA-256 beside the versions) changes in its
        versions only. SPEC-074's mentions of `3.6` are read as `3.7`, and its writer is told.
      - **The recorded answers replay under it.** The prompts are unchanged, so the recorded answers of a29f1–a29f3,
        and of the Terra run on stand-a29t2 once it is recorded, are valid answers to this revision's prompts. A replay
        with the second look live (AC-20 (vii) 2's method) checks the rule end to end: AC-21 (xii).
      - **Cost** *[amendment 29, revision 2]*. This replaces amendment 29's cost line, which was low by about 2.3
        times.
        - **Measured rates.**
          - Terra: $0.0523 for the two notes metered on stand-a29t, about $0.026 a note. A staged run of 17 notes is
            about $0.44, plus about $0.015 of second look, so about $0.46.
          - Flash on Wafer: $0.0565 for a29f1–a29f3, about $0.019 a run.
        - **Amendment 29's live checks.** Three Flash runs (spent), one Terra run of about $0.46, and the stopped a29t
          run (about $0.06 spent): about $0.58 with no retry.
        - **This revision's checks.** Each replay pays only its live second look: about $0.003 for each Flash replay
          and about $0.02 for the Terra replay, so about $0.03. Enrich for the invented notes of (x) costs about $0.10
          (seven notes, about $0.005 a request). The counterfactual (xi) makes no call.
        - **Budget.** ~~$1.10~~ $1.20 *[amendment 29, revision 2, reading]* for AC-21 with this revision, which allows one rebuilt Terra run and its
          replay. Spent and planned: three Flash runs $0.0565, a29t2 about $0.46, a29t about $0.06, replays about $0.03,
          and (x)'s Enrich about $0.10, about $0.71 in all. One rebuilt Terra run (about $0.46) and its replay (about
          $0.02) bring it to about $1.19.
        - **One stop.** Before each live run or replay, the Verifier states its estimate E from the pinned providers'
          prices and the rates above. No further call starts once that run's metered spend reaches 2E, or once
          AC-21's total spend reaches $1.50, whichever comes first. Both are within `DEC-341`'s $3 a task and $10 a
          day. A run stopped this way is not measured, and the criterion stays open.
      - **What must keep working.** Amendments 1 to 29 as amended, and every injected criterion. An injected case
        whose pick or rule hit rests only on one-word forms shared by another object of a compatible type changes its
        outcome. The Implementer lists each such case with its cause, and none is taken as expected unless AC-21 (x)
        names it.
      - AC-21 checks it: (i-b) restated, (x) injected, (xi) recorded stores, (xii) replays, and the automated tests.
    - **Revision 3: the second look asks for one individual, not one name** *[amendment 29, revision 3]* (2026-12-04; the
      owner's word, relayed by the product session, translated: "a stricter wording" of the second look's request:
      "same" only when the quote shows that the two names refer to one individual, not merely the same kind or a shared
      generic word; when unsure, "not same"; no word lists; the "агент" merge of x2 must go apart and no correct merge may
      be lost; one model end to end, so it also fits the customer's local setup). ~~This revision is a draft until one
      reading by a Verifier.~~ Read by a Verifier on 2026-12-04 (`review-amendment-29-rev3.md`): not ready, with three
      blocking points, B-1 (the "I" of chat notes), B-2 (names discounted beyond the owner's word) and B-3 (D1 expected
      either way), resolved as the reading wrote them; notes N-1 to N-9 taken in. The reading set the revision ready once
      the three are fixed as written and the new digest is recorded, with no further reading *[amendment 29, revision 3,
      reading]*. The Architect's notes are `architect-notes-a29-rev3.md` beside the measurement's other notes.
      - **The evidence.** On the replay x2 of revision 2 (a29f2's recorded answers, the second look live on Flash at Wafer,
        temperature 0, reasoning off), the second look answered "same", with its quote found, for the Product "агент" of
        telegram/arman ("Хочу вживую показать прототип своего агента, пока он сырой") and the known Product "агент" of
        gpt-teaching-format ("люди собирают своих агентов на своих задачах"): one person's own prototype and agents in
        general, two individuals. Revision 2 had sent the pair correctly (cause `form_weak`); the model's verdict merged it.
        Earlier Flash runs answered "same" to 32 of 32 pairs. The request already says "not two of one kind, and not two
        with similar names"; Flash answers with reasoning off, and the verdict is the first thing it writes after the
        pair's `id`, so it is given before the model has said what either side refers to.
      - **The pairs on the four replays.** The Architect listed every pair answered "same" on stand-x1, stand-x2,
        stand-x3 and stand-xt from the drafts' `second_look` records and the `draft_calls` request and answer bodies (46
        answers) and judged each against the notes:
        - **The correct merges**, 21 distinct pairs (C1–C21), 44 answers: each is one individual. They are the set no
          wording may lose. Listed in the notes, section 1, with both passages; in short (found note: found item → known
          object, the replays that asked it):
          - C1 telegram/leila: Meeting "созвон с Кайратом 30-го" → "финальный созвон с Кайратом" (nomad-pay-memo); x1 x2 x3 xt.
          - C2 docs/qadam-term-sheet-outline: Meeting "созвон 3 ноября" → the meeting of 3 November (sozvon-sanzhar); x1 xt.
          - C3 docs/qadam-term-sheet-outline: Task "Прислать когорты удержания за 3 месяца" → the same task (sozvon-sanzhar); x1 x2 x3 xt.
          - C4 docs/qadam-term-sheet-outline: Task "Уточнить срок подготовки полного драфта term sheet" → the same task (sozvon-sanzhar); x1 x2 x3 xt.
          - C5 docs/qadam-term-sheet-outline: Task "Прислать полный драфт term sheet от своего юриста" (x3) or "подготовить полный драфт term sheet" (xt) → "Подготовить полный драфт term sheet" (sozvon-sanzhar).
          - C6 chats/claude-qadam-dd: Task "Подготовить драфт term sheet" → "Подготовить полный драфт term sheet"; x1 x3 xt.
          - C7 chats/claude-qadam-dd: Meeting "встреча с Санжаром в Алматы 10-го" → the meeting of 10 November; x1 x2 x3.
          - C8 chats/claude-qadam-dd: Task "Проверить окупаемость затрат на привлечение клиента" → the same task (qadam-memo); x3.
          - C9 chats/grok-homelab: Project "Домашний кластер" → "Домашний AI-кластер" (homelab-journal); x1 x2.
          - C10 chats/grok-homelab: Task "поставить ИБП для mb-2" → the same task (homelab-journal); x1 x2 x3 xt.
          - C11 chats/grok-homelab: Task "двигать бота курса только после потока" → the same task; x1.
          - C12 chats/grok-homelab: Task "обдумать, что делать с ботом дайджеста" → the same task; x1.
          - C13 chats/grok-homelab: Task "настроить алерт в Telegram" → the same task; x2.
          - C14 chats/grok-homelab: Person "Ильяс" → "Ильяс Галиев" (homelab-journal); xt.
          - C15 telegram/ilyas: Task "поставить ИБП для mb-2" → the same task; x1 x2 x3 xt.
          - C16 telegram/ilyas: Person "Ильяс" → "Ильяс Галиев"; xt.
          - C17 telegram/aliya: Task "подготовить материалы к первому занятию" (x1) or "отдать Алие материалы к первому занятию" (x2) → "отдать Алие материалы к занятию 1" (potok-4-plan).
          - C18 telegram/aliya: Meeting "второе занятие 19 ноября" → "занятие 19-го" (telegram/arman); x2.
          - C19 telegram/aliya: Task "записать демо первого агента" → "записать демо первого агента для занятия 2" (potok-4-plan); x2.
          - C20 telegram/marat: Project "Qadam" → "Раунд Qadam AI" (qadam-memo): the deal, by the owner's word of 2026-12-04 (`gold-deviation-qadam.md`); xt.
          - C21 telegram/marat: Task "подготовить драфт term sheet" → "подготовить полный драфт term sheet"; xt.
        - **The wrong merge**, W1: the "агент" pair above (x2).
        - **One doubtful merge**, D1: telegram/aliya's Work "ведение чата потока" ("Напишешь студентам в чат потока?") →
          the assistant's duty of that name in gpt-assistant-hiring. The note does not show that the one-off request and
          the standing duty are one piece of work. ~~Either answer passes the set; a "same" is judged by AC-21 (viii)'s
          default rule.~~ D1 is expected "not same", as the owner's "when unsure, not same" asks. A "same" on it is
          judged by (xiii)'s clause 6, where by (viii)'s default rule it is a wrong merge unless the Verifier quotes, from
          both notes, passages that name one piece of work *[amendment 29, revision 3, reading B-3]*.
        - **The refusals that must stay**: R2 telegram/arman's Product "прототип своего агента" → "AI-агенты для
          розничных сетей" (x1), R3 sozvon-sanzhar's "агент остатков" → "агент" (x2), R4 telegram/aliya's "первый агент"
          → "агент" (x2), each answered "not same" today.
      - **The rule.** The second look decides one individual, not one name. The request says so in terms of what tells
        an individual apart (a proper name, an owner, a date, a place, the people taking part, the same event or
        commitment), never by a word of any language. ~~Equal names and a shared kind are named as no evidence.~~ A
        shared kind, and an equal or similar name that is a common word for a kind of thing, are named as no evidence;
        a proper name of a person, organization or place names one individual, and a shorter form of it (a first name
        for a full name) names the same one when what the note says of it agrees with the known object's passages. This
        is the owner's word read as written: he discounted the same kind and a shared generic word, not names as such
        *[amendment 29, revision 3, reading B-2]*. A kind in
        general against a particular one is never the same. When the note does not show which individual is meant, or the
        model is unsure, the answer is "not same", and the request says why: a wrong "same" joins two individuals, while
        a wrong "not same" only leaves a pair (`possibly_same_as`) for the owner. The request also says ~~that every note is
        the owner's, so that the first person of any note is one person~~ whose "I" a passage holds: the notes are one
        owner's, his own writing and his conversations with other people; where a line or message names who wrote it,
        "I" in it is that writer, elsewhere the owner *[amendment 29, revision 3, reading B-1]* (C9's only tie is the
        owner's own cluster; C15, C17 and C18 are lines written by Ильяс and Алия).
      - **The answer asks for two more keys, before the verdict.** Each entry is asked, in this order, for `id`,
        `found_is` (in a few words, which individual the note means by the found object, or that it means a kind in
        general), `known_is` (the same for the known object, from its names and passages), `same`, and `quote` when
        `same` is true. Why the shape changes: with reasoning off, the only place a model can look at what each side
        refers to before it answers is its own output; asked first, the verdict follows the names, as on W1. The keys
        need no second model, no reasoning switch and no models-file change, so the same request serves a local model.
        **The checks of the answer are unchanged**: code reads `id`, `same` and `quote` as amendment 28, revision 2 sets
        out, and ignores the other keys ("other keys are ignored"). `found_is` and `known_is` are asked of the model and
        not checked by code, as the quote's 25 words are: an entry without them, or with them out of order, is judged as
        before, and every injected answer and test keeps its outcome. They are not stored in the draft and not logged;
        a live call keeps them in `draft_calls.answer_body` with the rest of the answer, where the Verifier reads them.
        The quote rule is unchanged: one passage of this note, letter for letter, at most 25 words asked and
        `MAX_QUOTE` (400) characters checked, found by step 10's finder.
      - **The request.** One model end to end: the request still goes to the `extract_graph` job's own model with the
        run's step-1 setup, as amendment 28, revision 2 sets out; no job, provider, models-file key or switch is added.
        `SYSTEM_LINES["second_look"]` becomes:

        ```text
        You decide whether objects found in one note are individuals already known. A shared common word or kind is not enough. Reply with JSON only.
        ```

        (The reading's B-2: the first draft's "Equal names are not enough" discounted every name; the line now
        discounts what the owner discounted *[amendment 29, revision 3, reading B-2]*.)

        `SECOND_LOOK_PROMPT` becomes the text below. Its two placeholders keep their names and their double curly braces
        (`PAIRS` and `NOTE`, shown here as `<PAIRS>` and `<NOTE>`), and the `PAIRS` blocks are unchanged:

        ```text
        You decide whether objects found in one note are individuals already known. Reply with one JSON object and nothing else.

        # Pairs

        Each pair shows an object found in the note, with the passage of the note it was found in, and a known object under its label, with its names and up to two passages where it was named before. The notes are one owner's: his own writing, and his conversations with other people. Where a line or message names who wrote it, "I" in it is that writer; elsewhere "I" is the owner.

        <PAIRS>

        # How to judge a pair

        The found object and the known object are the same only when the note shows that both refer to one individual: one particular person, organization, thing, project, task, meeting or piece of work, the very one the known object's passages are about.

        - Equal or similar names are not evidence when the name is a common word for a kind of thing: such a name fits many individuals and does not say which one is meant. A proper name of a person, organization or place is different: it names one individual. A shorter form of it, such as a first name for a full name, names the same one when what the note says of it agrees with the known object's passages.
        - Being of one kind is not evidence. Two meetings, two tasks or two products of the same sort are two individuals unless the note ties the found one to the known one.
        - What ties them is what tells an individual apart: a proper name, an owner, a date, a place, the people taking part, or the same event or commitment, shown by the note and agreeing with the known object's passages.
        - When one side means a kind in general and the other a particular one, they are not the same. When the note does not show which individual the found object is, they are not the same.
        - A wrong true joins two different individuals for good; a wrong false only leaves the pair for the owner to review. So when you are unsure, answer false.

        Two invented examples. A known product "notebook", named before in "students bring their own notebooks", and a found product "notebook" in "Teva lent me the notebook with her drafts" are not the same: the first is notebooks in general, the second is Teva's own. A known task "send the signed lease", named before in "Orrin promised to send the signed lease by 12 May", and a found task "send the lease" in "Orrin: the lease goes out to you before the 12th" are the same: the same person, the same document and the same date.

        # What to return

        {"pairs": [ ... ]} with one entry for every pair, its keys in this order: {"id": "P1", "found_is": "...", "known_is": "...", "same": true, "quote": "..."} or {"id": "P1", "found_is": "...", "known_is": "...", "same": false}.

        - "found_is": in a few words, which individual the note means by the found object, or that it means a kind in general.
        - "known_is": the same for the known object, from its names and passages.
        - "same": true only when these two are one individual by the rules above. Then "quote" is one short passage copied letter for letter from the note text below that shows it (no more than 25 words, no changes, no "…").
        - The passages of the known object come from other notes. They help you recognise it; never quote them.

        # The note text

        <NOTE>
        ```

        The text holds no word list, no example in the notes' language and no branch by type or language. The two
        examples use invented English names, one each way, and neither repeats a test note's wording. The reading
        changed three places of the first draft: the sentence on "I" in "# Pairs" (B-1), the first bullet (B-2) and the
        system line (B-2) *[amendment 29, revision 3, reading]*. The "notebook" example has W1's shape (a kind in
        general against one person's own); it is invented and in English, and the correct set, asked 88 times in
        (xiii), guards against the over-refusal it could cause (reading N-8).
      - **Versions.** The second-look prompt's digest (`prompt.stage_digest("second_look")`, `e927ffa8…` before this
        revision) changes to **`42e3012047c210b2…`** (`42e3012047c210b2268c201be239c6618ec0549f4570d47cba1cb55d8f76cbb5`):
        the SHA-256 of the text above with `<PAIRS>` and `<NOTE>` written as `prompt.py` writes them (the name in double
        curly braces), each line as shown without the block's indent, ending in one line feed after the `NOTE`
        placeholder, as `prompt.py` holds its slots (the same
        method gives `e927ffa8…` for revision 2's text) *[amendment 29, revision 3, reading]*. The Implementer records the
        built digest in the task's work log; ~~the Verifier checks that it is the SHA-256 of this text with the
        placeholders as written in `prompt.py`~~ it must equal this one, and a test pins it. As amendment 28, revision 2 says ("The
        draft"), that digest is not part of `prompt_digest`, the shortcut's key, so the extractor version rises: the
        single run's from `2.7` to `2.8`, the staged run's from `3.7` to `3.8`, and fill and backfill drafts take `3.8`
        (the fill makes no second look, but shares the staged version). A note whose latest done run is `2.7` or `3.7`
        is extracted again (step 4). These do not change:
        - the single slot and the roots, subtypes, links and backfill prompts, and their digests (`prompt.digest()`,
          `staged_digest()`);
        - the definitions and the rendered registry blocks (amendment 29's pin test changes in its versions only);
        - the draft's version, `secondlook.VERSION_FLOOR` (`2.5`, `3.5`) and `SECOND_LOOK_MAX_PAIRS` (20);
        - the answer's checks, the outcomes and their reasons, the counts and the log events.

        SPEC-074's mentions of `3.7` are read as `3.8`, and its writer is told.
      - **The recorded answers replay under it.** The extraction prompts do not change, so the recorded extraction
        answers of a29f1, a29f2, a29f3 and a29t2 are valid answers to this revision's prompts. A replay injects them with
        `--answer-file` and asks only the second look live (`--live-pass second_look`): AC-21 (xiii).
      - **Cost** *[amendment 29, revision 3]*. The two keys add about 50 output tokens a pair and the text ~~about 350~~
        about 550 input tokens a request (measured on the text above: 597 words against revision 2's 188, 3,227
        characters against 1,000) *[amendment 29, revision 3, reading N-7]*. From the replays of revision 2 (Flash about $0.05 per million input tokens and $0.48 per
        million output tokens, derived from x1 and x3; x2 $0.000705; xt $0.0116 on Terra): a Flash replay costs about
        $0.0007 today and about ~~$0.0012~~ $0.0013 with this revision; a Terra replay about $0.012 today and about $0.02 with it. A
        staged live run's second look rises by the same amounts, under 1% of the run. The Verifier states E from the
        built text's measured token count, not from these words *[amendment 29, revision 3, reading N-7]*.
        - **This revision's checks.** ~~Five Flash replays (x1, x3, x2 three times) about $0.006~~ Seven Flash replays
          (x1, x3, x2 five times) about $0.009 *[amendment 29, revision 3, reading N-3]* and one Terra replay about
          $0.02: about $0.03, with no Enrich and no extraction call.
        - **One stop.** Before each replay the Verifier states its estimate E from the pinned providers' prices and the
          rates above, and starts no further call once that replay's metered spend reaches 2E, or once (xiii)'s total
          reaches $0.10. Both are within `DEC-341`'s $3 a task and $10 a day. A replay stopped this way is not measured,
          and the criterion stays open.
      - **Known limits.**
        - **The verdict is still the model's.** The keys make the model say what each side is before it answers; code
          does not check that `found_is` and `known_is` agree with `same`. A model can still answer "same" against its
          own descriptions. The quote check is unchanged: it proves only that the quote is in the note.
        - **Not deterministic.** Flash at temperature 0 varies between calls; one replay shows one draw. (xiii) asks W1
          ~~three~~ five times *[amendment 29, revision 3, reading N-3]* and the correct set at least once each, so a change of verdict on a later call is not excluded.
        - **Right merges whose tie is context.** C8 and C12 tie the found item to the known task by the same due
          diligence or the same bot, not by a name in their passage. A strict reading can answer them "not same", which
          leaves a pair and, for a Task, a duplicate that is not a Person. (xiii) fails if it does. Two more
          *[amendment 29, revision 3, reading N-6]*: C16's found passage ("Ильяс: Даурен, ИБП для mb-2 заказал.") holds
          no tie to the known person's passage, only the note's context does, and a "not same" there is a duplicate
          person against `DEC-333`'s bar; and on C20 the model, asked for `found_is`, may describe the found "Qadam" as
          the company against the known round and refuse the pair.
        - **Flash is asked no Person pair in (xiii)** *[amendment 29, revision 3, reading N-1]*. C14 and C16 come only on
          xt, which runs on Terra. On the Flash replays "0 duplicate persons" does not test Flash's verdict on a person.
          The next live Flash run of (viii) is the first measure of it.
        - **Code merges are untouched.** A merge that code takes (layers `model` and `rule`, with evidence that is not
          weak) is never asked. On x2 the Work "домашка" joins three notes by `model` (revision 2's doubtful candidate)
          and stays joined: no wording of the second look can part it, so AC-21 (viii)'s second check cannot be clean
          on x2 through this revision. That merge is reported apart in (xiii) and stays under (xii) 3 and the product
          session's call. **Open item** *[amendment 29, revision 3, reading N-5]*: (xii) 3 on x2 stays failed, so AC-21
          cannot be closed through revision 3 alone. What releases it is the product session's call on that merge (a
          further rule for code merges, or the merge judged acceptable), and the owner's word if the call changes
          `DEC-333`'s bar or (viii)'s default rule. *[amendment 33]* Amendment 33 is that further rule; AC-25 (iv)
          clauses 2 and 7 judge x2's "домашка".
        - **The language of the keys.** `found_is` and `known_is` may come in any language; nothing reads them but the
          Verifier.
      - **What must keep working.** Amendments 1 to 29 as amended, revision 2 included, and every injected criterion
        with its outcome: injected second-look answers hold no `found_is` or `known_is` and are judged as before. The
        tests that render the second-look request or compare its system line take the new text.
      - AC-21 checks it: (xiii) replays, and the automated tests.
    - **Revision 4: a proper name of a product, service or organisation names one individual in every note**
      *[amendment 29, revision 4]* (2026-12-04; the owner's word, relayed by the product session and recorded in its
      `DEC-343`, "The owner's word on brand duplicates", translated: "Fix now"; scope as relayed: a proper name of a
      product, service or organisation names one individual, and a different conversation, session, account or use of
      it is not a different individual; a new prompt digest, one reading, then seven Flash replays, at most $0.05).
      ~~This revision is a draft until one reading by a Verifier.~~ Read by a Verifier on 2026-12-04
      (`review-a29-rev4.md`): not ready, B-1 and B-2 fixed as the reading wrote them; ready with no further reading
      *[amendment 29, revision 4, reading]*. The Architect's notes are `architect-notes-a29-rev4.md`
      beside the measurement's other notes.
      - **The evidence.** AC-25 (iv) failed clause 5 on all seven Flash replays: revision 3's request refused ChatGPT,
        Claude and Telegram in every replay (Hermes merged), each refusal a duplicate product. The two keys show why:
        ChatGPT `found_is` "the AI assistant ChatGPT in this conversation" against `known_is` "… in another
        conversation"; Claude "the AI assistant Claude in general" against the same words (a named product taken for a
        kind); Telegram "the course bot in Telegram" against "a product in Telegram" (the found object read as a thing
        inside the platform). Clause 4 failed on x3: C5 refused with a user message byte-identical to y3's, where it
        merged (Flash's variance at temperature 0), and C8 refused in a request grown by the Claude pair. Everything
        else held: "домашка" both refused, the four "Алия" pairs merged, W1 and R2–R4 refused, 41 to 42 of 45, 0 wrong
        merges, 0 duplicate persons.
      - **The rule.** A proper name of a product, service, organisation, platform or tool names that one individual
        across the notes. A different conversation, chat, session, account, version of use or occasion of using it does
        not make it a different individual, and speaking of it in general does not make it a kind. The object judged is
        the one its name names, not something else the passage speaks of. What must still be refused, unchanged from
        revision 3: a common word or a kind ("агент", "домашка"; W1, R2–R4 and both "домашка" pairs of amendment 33);
        a kind in general against a particular one; and a thing that bears the name or lives on it (a deal with the
        organisation, a bot on the platform, a project named after it), ~~where the note's words tell the two apart~~
        which is a different individual from the one the name names unless the note shows that the found object is
        that very thing *[amendment 29, revision 4, reading]*. The
        "I" rule, "one individual only" and "when unsure, false" are unchanged.
      - **The text.** `SYSTEM_LINES["second_look"]` is unchanged. `SECOND_LOOK_PROMPT` changes in two places only;
        every other line of revision 3's text stays byte for byte:
        1. In "# How to judge a pair", a new bullet is inserted right after the first bullet (the one ending "…agrees
           with the known object's passages."):

           ```text
           - A proper name of a product, service, organization, platform or tool also names one individual, the same in every note. A note that speaks of it in general still means that one individual, not a kind, and a different conversation, chat, session, account or use of it is not a different individual. Judge the object its name names, not something else the passage speaks of. A thing that only bears the name or lives on it, such as a deal with the organization, a bot on the platform or a project named after it, is a different individual from the one the name names, unless the note shows that the found object is that very thing.
           ```

           (The reading changed the first sentence (B-1: "in general" no longer read as a kind's mark) and the third
           (B-2: the thing bearing the name is apart unless the note shows the found object is it) *[amendment 29, revision 4, reading]*.)

        2. The examples' paragraph: its first words "Two invented examples." become "Three invented examples.", and
           one sentence is appended at its end, after "…the same document and the same date.":

           ```text
           A known product "Pellora", named before in "I asked Pellora to tidy the slides", and a found product "Pellora" in "in this chat Pellora suggested a shorter title" are the same: one product, whatever conversation it is used in.
           ```

        The text still holds no word list, no example in the notes' language and no branch by type or language; the new
        example's name is invented.
      - **Versions.** The second-look digest (`prompt.stage_digest("second_look")`) changes from `42e3012047c210b2…`.
        The Implementer computes the new one by revision 3's method (the text with the two changes above, placeholders
        as `prompt.py` writes them, one line feed at the end), records it in the task's work log and pins it in a test;
        the Verifier recomputes it from this section's text and it must agree. The digest is not part of
        `prompt_digest`, so the extractor version rises: the single run's from `2.9` to **`2.10`**, the staged run's
        from `3.9` to **`3.10`**; fill and backfill drafts take `3.10`. A version is compared by its dotted parts as
        numbers (`secondlook` parses `(2, 10)`, above the floor `(2, 5)`); no code compares versions as text (checked
        by the Architect; the Implementer confirms it). A note whose latest done run is `2.9` or `3.9` is extracted
        again (step 4). Unchanged: every other prompt and its digest, the system line, the definitions and the rendered
        registry blocks (amendment 29's pin test changes in its versions only), the draft's version,
        `secondlook.VERSION_FLOOR`, `SECOND_LOOK_MAX_PAIRS`, the answer's checks, amendment 33's rule, the counts and
        the log. SPEC-074's mentions of `3.9` are read as `3.10`, and its writer is told. The extraction prompts do not
        change, so the recorded answers of a29f1, a29f2 and a29f3 replay: AC-26.
      - **Cost.** The text grows by about 120 words, about 160 input tokens a request; at 11 to 13 requests a replay
        and Flash's $0.05 a million input tokens that is about $0.0001 a replay. AC-25 (iv)'s seven replays were metered
        at $0.0097 in all; AC-26's E is about $0.0021 (x1), $0.0017 (x3) and $0.0022 (each x2), about $0.015 in all,
        with a stop at $0.05.
      - **Known limits.**
        - **Two individuals of one proper name.** Two different organisations or products that share a name, with
          nothing in the note to tell them apart, are now merged. The persona corpus has none; it is a wrong merge where
          it happens, and only the note's words guard against it.
        - **Still the model's verdict.** Flash may still refuse a named product on one draw; a refusal leaves a
          duplicate of that product (no duplicate person), as amendment 33's limit "a correct merge can now be lost"
          says.
        - **C20 and the deal's guard are not measured by AC-26** *[amendment 29, revision 4, reading]*. On x1 to x3 C20 is a code merge (anchored
          "Раунд Qadam AI"), and there is no Terra replay, so no Flash replay asks the second look about the deal or an
          organisation of its name. The guard sentence and C20 are first measured on the next live or Terra run.
      - **What must keep working.** Amendments 1 to 33 as amended and every injected criterion: injected second-look
        answers are judged as before. The tests that render the second-look request or pin its digest take the new
        text and digest.
      - AC-26 checks it.

30. **A model server on this Mac that needs a key** *[amendment 30]* (2026-12-04; product decision `DEC-341`, "The
    owner's local Qwen4 is measured beside Flash": the model `Qwen4-35B-A3B-oQ6e-mtp`, served on this Mac, is measured
    as the extractor on the invented persona's notes, invented data only, at no model cost). SPEC-064's fifth amendment
    of 2026-12-04 lets a `local` provider on loopback carry a key by reference, and its `resolve_key` gives that key.
    This module still refuses such a job before any call: step 1's technical check (amendment 26, rev 2) takes every
    `http` base URL as `base_url_not_https`.
    - **What step 1 admits.** The check of `base_url` now depends on the job's `locality` (from `extract_graph_job`):
      - a `cloud` job: unchanged, `https` on the default port with no user, password, query or fragment (`https_host`);
        so a loopback proxy over `http` (a `cloud` provider with `forwards_to`) is still `base_url_not_https`;
      - a `local` job, by this rule only: `http` or `https` with its hostname in this module's `LOOPBACK`
        (`127.0.0.1`, `::1`; a new constant equal to `model_config.py`'s set, which a test compares), a port that is
        not 0 (absent means the scheme's default), and no user, password, query or fragment (a new `loopback_host`).
        `localhost` and every other host are refused, as the models file already refuses them for a `local` provider
        (`endpoint_invalid`, `local_provider_not_loopback`); this is a second check, not a widening.
      Anything else is `base_url_not_https`, at its place in the order of step 1, its name unchanged.
    - **The key.** A `local` job is admitted only with a key: `resolve_key`'s `key_not_referenced` for a local provider
      without one stays a refusal of step 1 (passed through as the note run's reason, as every refusal of
      `resolve_key` is), because this module sends `Authorization: Bearer <key>` with every request and has no path
      without a key. A keyless local server is not part of this amendment.
    - **The request.** As for every job: `base_url + "/chat/completions"`, one `Authorization` header per request, no
      proxy (~~the opener's empty proxy table~~ the module's own connection, which reads no proxy variable *[amendment 31,
      reading N-11]*, so an environment proxy never carries a loopback call), no redirect, the
      ~~120 s~~ deadline (amendment 31) *[amendment 31]*, step 8's retries. The prompt, its digests, the body, the job's `request` table merged unchanged
      (whatever the server needs, `chat_template_kwargs` for one, is the models file's business) and
      `request_sha256`'s recipe do not change.
    - **The log.** `MODEL_CONFIGURED` carries `locality=local`, `host` the loopback host as the base URL names it
      (`127.0.0.1` or `::1`, no port) and `key=found`; never the key, its file, its variable's name or the base URL.
      No event or field is added. A local server's answer carries no `usage.cost`: `MODEL_CALL_ANSWERED cost=-`,
      counted in `cost_unknown`, tokens as returned.
    - **Egress.** For a `local` provider the egress question answers yes for every note: `extract_graph_allows`
      asks `Policy.decide`, which allows every request to a provider that is not `cloud` with no rule needed (SPEC-064,
      "Egress and transcript consent at run time"), so the answer is `{"allowed": true, "scope": "all", "also":
      {each digest: true}}`; `EGRESS_DECIDED scope=all`, the blocks of other notes are shown whole (no
      `BLOCKS_FILTERED`), and `egress_not_allowed` does not arise for text. A transcript would still need a rule naming
      `transcripts` ~~(the reader refuses speech notes, so none is sent)~~ (a speech note without one ends `skipped`
      `transcripts_not_allowed`, amendment 34) *[amendment 34]*. The layer rule is unchanged: `layer_not_allowed`
      for any layer but `synthetic` and `owner`, whatever the locality. The owner's word for this model covers invented
      data only: its runs are on synthetic stands, and the file of a deployed instance names no local provider
      for `extract_graph` without his word; that is a duty of whoever writes the file, which code does not check.
      On the owner's layer a local provider needs no rule; which model may receive his text is his word, kept by
      whoever writes his file; code does not check it *[amendment 30, reading]*. A server on loopback that forwards
      to a cloud is declared `cloud` with `forwards_to`; a key on it does not make it local, and declaring it `local`
      skips every egress rule *[amendment 30, reading]*.
    - **What must keep working.** Amendments 1 to 29 as amended; every refusal of step 1 and its order for a `cloud`
      job; AC-4's cases (the loopback proxy over `http` stays `base_url_not_https`); injected runs
      (`configure_injected` checks no host and is unchanged).
    - AC-22 checks it.

31. **A call that does not end: a deadline that holds, and a cap on the answer** *[amendment 31]* (2026-12-04; found in
    the live run q1 of the measured local model, `DEC-341`, invented persona data only). Two defects, fixed at their
    root and alike for every model and provider: code gains no branch by model, provider or locality.
    - **What happened.** On the measured model on loopback (staged run, temperature 0, thinking off), the `links` request
      of note 8 of 17 (content `sha256:bca07631…`, request `63fb0686…`) answered a degenerate loop: the same `value`
      item, numbered on (`V306`, `V307`, `V308`, …), without end. Sent again with streaming, outside the module, the
      answer was still going after 240 s, at 58,277 characters (about 19,900 tokens at the 2.93 characters a token of
      the model's answers in q1). The module's call was sent at 14:15:33 and logged `MODEL_CALL_FAILED reason=timeout
      retry=yes` only at 14:23:50, about 497 s later; the retry, the same request, hung again until the run was stopped.
      The server stops generating when its client disconnects (a probe right after was answered in 0.15 s).
    - **Defect 1, the deadline.** `HttpTransport` passes `timeout=` to `urllib`, which bounds each socket operation,
      not the call; `_read` looks at the clock only between `read(65536)` calls, and each blocks until 64 KiB arrive
      or the stream ends. A server that trickles bytes, before or after its headers, holds the call as long as it
      goes on. Point 14 of the amended paragraph ("so no call runs past 120 s") was not true of the code.
    - **Defect 2, no cap.** `request_body` sends `model`, `messages`, `response_format` and the job's `request` table;
      nothing bounds the answer, so a looping answer runs to the server's own limit. Amendment 29's `repeats.py`
      collapses repeats in an answer that ended; it cannot help one that does not end.
    - **The deadline holds whatever the server does** *[amendment 31, reading B-2]*. The first draft's watchdog on the
      calling thread's socket was not race-free (a timer that fired before the socket existed was lost; a deadline in
      the headers came out `unreachable`; name lookup was not bounded). It is replaced by the simplest mechanism whose
      bound does not depend on what the worker is doing: **the caller waits on a worker thread and never longer than
      the deadline.**
      - **The caller.** `HttpTransport.post` starts one daemon thread, the worker, which makes the whole request, and
        joins it with a timeout of `deadline`. The call's state (the registered socket, `result`, `expired`) is held
        under one lock. When the join returns, the caller takes the lock: if the worker has set `result`, that is the
        call's outcome; otherwise the caller sets `expired`, shuts down the registered socket, if any, both ways
        (`socket.socket.shutdown(sock, SHUT_RDWR)`, the base-class method, so a TLS socket's `_sslobj` is not touched
        from another thread; errors ignored), releases the lock and raises `TimeoutError`. Which of finishing and
        expiring came first is decided once, under the lock: a `result` set before the caller took the lock is
        returned whole; after `expired` is set, the worker's outcome is dropped. So `post` returns no later than
        `deadline` plus the time a thread takes to wake (under 1 s in the tests), whatever the worker is blocked in:
        name lookup, `connect`, the TLS handshake, the send, the headers or the body.
      - **The worker.** It connects by the module's own code: `socket.getaddrinfo` for the host, then for each address
        a socket is created and registered under the lock (if `expired` is already set, it closes it and stops), its
        timeout set to the time left (at least 0.1 s), and `connect` called; for `https` the connected socket is wrapped
        with `ssl.create_default_context()` and `server_hostname` (the verification `urllib` gives now), and the wrapped
        socket replaces the raw one in the register (wrapping detaches the raw object), so the handshake is covered.
        The connected socket is handed to an `http.client.HTTPConnection` (its `sock` set, so `http.client` opens
        nothing of its own), which sends the request and reads the answer with `getresponse()` and `read()`. Under the
        lock, unless `expired` is set, the worker stores its `result`: a `Response(status, headers, body)` for every
        HTTP status (a 3xx comes back as its status and is not followed); `ConnectionError` for an `OSError`, any
        `http.client.HTTPException` (a body shorter than its `Content-Length` or a broken chunked body raises
        `IncompleteRead`, so a cut body is never an answer) or a refused connection. It closes its socket on every way
        out. A worker left in name lookup after the deadline ends by the resolver's own limit, opens no socket after
        it (it finds `expired`) and holds nothing the caller waits for; loopback literals need no lookup.
      - **The address** *[amendment 31, reading B-1]*. From `urlsplit(base_url + "/chat/completions")`: the host is its
        `hostname` (an IPv6 literal without its brackets), the port is its `port`, or 80 for `http` and 443 for `https`
        when the URL names none, always passed explicitly (`http.client` given `::1` and no port would read host `:`,
        port 1); the request target is its `path` alone (step 1 refuses a query or a fragment). So
        `http://[::1]/v1` gives `('::1', 80, '/v1/chat/completions')`, `https://[::1]/v1` `('::1', 443, …)`,
        `http://127.0.0.1:8080/v1` `('127.0.0.1', 8080, …)` *[amendment 32, reading B-3]* and `https://openrouter.ai/api/v1`
        `('openrouter.ai', 443, '/api/v1/chat/completions')`.
      - **The headers** *[amendment 31, reading B-3]*. Exactly those sent until now: `Content-Type` and `Authorization`
        from `ModelSource`, `User-Agent: Python-urllib/<major.minor>` (the value `urllib` sent, from the running
        Python) and `Connection: close`; `http.client` adds `Host`, `Accept-Encoding: identity` and `Content-Length`;
        nothing else. Keeping the `User-Agent` avoids a front end's 403, which this module counts `provider_refused`.
      - **No proxy, no redirect** by construction: the module's own `connect` reaches only the URL's host, and
        `http.client` follows no redirect.
      - **The phase.** The worker notes, under the lock, the phase it is in (`connect`, `tls`, `headers`, `body`) and
        the bytes of body received; a timeout logs both (`MODEL_CALL_FAILED … phase=… bytes=…`), so a stall before
        the headers and a trickled body are told apart *[amendment 31, reading N-8]*.
      - **Known limit:** name lookup is not interrupted; the caller still returns at the deadline, but a worker thread
        may live on until the resolver gives up.
    - **`DEADLINE_SECONDS` becomes 240** (from 120). The cap below must be reachable before the deadline on the slowest
      server the module runs on; otherwise the clock, not the cap, ends every long answer, and there is no answer to
      judge or to retry with a hint. The largest answers measured in the stands: the local model 2,217 tokens in
      49.0 s (45 tokens a second; first token after 3.9 s), Terra 4,416 in 53.8 s (82 a second), Flash 2,876 in 10.3 s.
      A full cap of 8,192 tokens takes about 186 s on the local model (8,192 / 45 + 4) and about 100 s on Terra; 240 s
      leaves 29% over the slowest. No answer that ended in the stands took more than 54 s, so the change reaches only
      calls that stall or run to the cap. With a timeout no longer retried (below), the longest a request can take
      falls from 370 s as specified (three tries of 120 s, waits of 2 s and 8 s; 497 s and more as built) to 240 s.
    - **A cap on the answer, in every request.** `request_body` adds `"max_tokens": MAX_ANSWER_TOKENS` (a new constant
      of `model.py`, **8192**) after `response_format` and before the job's `request` table is merged. `request_body`
      builds every request of the module, so the cap goes with the single run's request, each staged pass (roots,
      subtypes, links), the backfill's and the second look's. A fill makes no request (SPEC-074, "Filling from the
      draft"), so there is none to cap.
      - **The name.** `max_tokens` is OpenRouter's parameter and the one OpenAI-compatible local servers take. OpenAI's
        own API takes `max_completion_tokens` for its reasoning models and refuses `max_tokens` there; no job of this
        module calls that API (chat goes through OpenRouter, `DEC-341`), and code has no branch for it. A provider that
        refuses the field answers 4xx, which step 8 does not retry (`http_status`), and the note ends `not_done`
        `model_unavailable` with the reason in the log (a known limit, below).
      - **Reasoning counts.** In our records, OpenRouter's `completion_tokens` for Terra already holds its reasoning: the
        largest Terra answer reports `completion_tokens` 4,416 with `reasoning_tokens` 664 inside it (its content is
        11,542 characters, about 3,750 tokens), so `tokens_out + tokens_reasoning` (5,080) counts the reasoning twice.
        The cap is read as bounding that same count, reasoning included, and its margin is set on it.
      - **The value, 8,192.** 1.86 times the largest measured answer (Terra, 4,416 with its reasoning; the largest
        reasoning alone was 1,034 tokens, in stand a29t), 2.85 times Flash's largest (2,876, stand f3), 3.7 times the
        local model's (2,217, q1). At about 50 tokens an item in the largest answers, it holds about 160 items; the
        largest had 85. It is below `MAX_ITEMS` (300): an honest answer past 8,192 tokens is truncated (known limit).
      - **The graph's own field, not a models-file parameter.** Like `response_format`, it belongs to the module.
        `max_tokens` is outside SPEC-064's closed set of `request` keys, so the models file cannot carry it and the
        merge cannot override it. SPEC-064, its closed set and `model_config.py` (owned by the models-file session)
        are not touched. Step 8's "no temperature or reasoning parameter of the module's own" stands: the cap is
        neither; it is the module's one parameter of its own.
    - **A truncated answer.** An HTTP 200 answer whose `choices[0].finish_reason` is `length` is truncated. It is judged
      before the schema check, whatever its text: an answer cut at the cap is the loop's mark, and items parsed from
      it may be the loop's repeats.
      - **Extraction (the single run, a staged pass, the backfill):** rejected with the new reason
        **`answer_truncated`**, kept in `draft_calls` with that rejection, logged `ANSWER_REJECTED
        reason=answer_truncated`; step 9's one retry follows, as for every rejection. In a staged or backfill pass the
        retry carries SPEC-074's hint for the whole answer (`Your previous answer was refused: answer_truncated at $.
        Write the whole JSON object again and follow the rules above.`), so the second request is not the first and a
        loop that is deterministic for the first may not recur. The single run sends the same request again, as step 9
        does for every rejection. A second rejection ends the run `not_done` `schema_failed`, the draft kept with its
        `failures` (`answer_truncated` named there), nothing written. `answer_truncated` joins the schema check's
        reasons (`draft.REASONS`, and so `STAGE_REASONS`) and the whole-answer reasons of `retry_hint`.
      - **The second look:** not asked again (amendment 28, revision 2); a truncated answer makes every pair `refused`
        `answer_invalid`, as any invalid whole answer does, and the note run goes on. `MODEL_CALL_ANSWERED finish=length`
        says why, and its `draft_calls` row is kept with `rejection = answer_truncated` *[amendment 31, reading N-7]*.
      - A server that cuts an answer without saying `length` gives, in practice, text that is not JSON: `not_json`,
        as now. Injected answers carry no `finish_reason` and are never truncated.
    - **A timeout is not retried.** A timeout leaves step 8's retried set: `MODEL_CALL_FAILED reason=timeout retry=no`,
      then `model_unavailable` as now. A 429, a passing 402 and a 5xx keep their two retries after 2 s and 8 s, and
      `unreachable` stays unretried. Why: with the cap, a timeout means the server did not finish at most 8,192 tokens
      in 240 s. Of the causes left, a server too slow for the cap and one that ignores the cap repeat on the identical
      request at temperature 0 (q1's retry hung again), and each try pays the whole deadline; only a passing stall may
      clear, and the next `process` takes the note again at a longer horizon (step 4's shortcut needs a `done` run).
      The local server stops on the disconnect, so a second try would add no load, but it would pay 240 s for a
      repeat. The second look's call goes through the same `ModelSource` and follows the same rule (pairs
      `call_failed`).
    - **The log.** `MODEL_CALL_FAILED` gains `ms`, the elapsed time of that try, for every reason; a deadline shows
      `reason=timeout error_class=TimeoutError retry=no ms=<at most DEADLINE_SECONDS × 1000 plus the wake>`.
      `MODEL_CALL_ANSWERED` gains `finish`: `stop`, `length`, `other` (any other value, never written as given) or `-`
      (none). `CallRecord` gains `finish`. A timeout's `MODEL_CALL_FAILED` also carries `phase` (`connect`, `tls`,
      `headers`, `body`) and `bytes` (body bytes received). No event and no reason of the note run are added;
      `answer_truncated` is a value of `ANSWER_REJECTED`'s `reason`. The partial body of a timed-out call is not kept.
      **A failed request is kept** *[amendment 31, reading N-8]*: step 8 says every request is kept in `draft_calls`,
      but a request that ended in `ModelUnavailable` left no row. `ModelSource.get` now attaches the last try's record
      to every `ModelUnavailable` it raises (`seconds`, `http_status` when there was one, `rejection` the failure's
      reason: `timeout`, `unreachable`, `server_error`, `rate_limited`, `http_status`; no answer body), and
      `obtain` and `ask_once` keep it as they keep a quota's record.
    - **Versions.** The extractor versions stay `2.8` and `3.8`. A version moves when a kept draft would differ; the cap
      changes no answer that ended under it (a token cap changes nothing a model emits before it is reached), and the
      prompts, their digests, the draft and its checks for an ended answer are unchanged. A note done at `2.8` or `3.8`
      is not extracted again, which spares a paid rerun that would change nothing. What changes is every new request's
      bytes, so `request_sha256` of a new request differs from a recorded one for the same prompt; step 5's recipe is
      unchanged and nothing keys on a recorded digest (the shortcut keys on the version and the prompt digest).
    - **Replays of recorded answers stay valid.** A replay injects recorded extraction answers with `--answer-file`:
      no request is sent for them, their text is judged as at their recording, and they carry no `finish_reason`. Only
      a live pass (`--live-pass second_look`) sends a request, now with the cap; the second-look answers recorded were
      at most a few hundred tokens and end far under it. The rev 3 acceptance stands (a29f1, a29f2, a29f3, a29t2)
      replay as before; AC-23 (iii) shows OpenRouter takes the field for Flash and Terra. Their extraction under the cap
      is not run live by AC-23: the first live Flash or Terra run after the build is watched for `finish=length`
      *[amendment 31, reading N-6]*.
    - **Known limits.**
      - A provider that refuses `max_tokens` fails every request of the job (4xx, not retried). None in use does; if
        one is added, the field's name is decided again for every provider, not branched.
      - A server that ignores the cap is ended by the deadline; on the local model that is `timeout` at 240 s.
      - An honest answer over 8,192 tokens (about 160 items) is rejected `answer_truncated`; the largest measured is 54%
        of the cap. A note that needs more is a finding for the passes' split, not for this cap.
      - A truncated staged pass costs at most two capped answers: on the local model about 6 minutes of a run, on a
        cloud model two capped answers' price. Per note, a staged run has 2 + R passes (roots, R subtype passes,
        links); at worst each is truncated once and then answered just under the deadline, (2 + R) × 2 × 240 s, plus
        240 s for the second look. A timeout ends the note at once *[amendment 31, reading N-2]*.
      - The full-cap time on the local model (about 186 s) leaves a thin margin: slower decoding of a long answer, or
        another user of the same server, turns `length` into `timeout`, which AC-23 accepts *[amendment 31, reading N-1]*.
      - A server that checks the prompt plus `max_tokens` against its context answers 400 (`http_status`, not retried)
        when they do not fit: the largest `tokens_in` (2,978 in q1) plus 8,192 must fit the server's context
        *[amendment 31, reading N-4]*.
      - "A token cap changes nothing a model emits before it is reached" holds for the three measured jobs (Flash and
        the local model with reasoning off; Terra, whose effort does not depend on the cap). For a provider that takes
        a reasoning budget, OpenRouter derives the budget from `max_tokens` when an effort is given, so the cap would
        change answers: if such a job is used (GLM 5.3 is under trial), the extractor versions are decided again
        *[amendment 31, reading N-5]*.
    - **What must keep working.** Amendments 1 to 30 as amended; every injected criterion with its outcome; AC-22's
      stub counts (a 503 is still tried three times); the refusals and order of step 1; the egress check.
    - AC-23 checks it.

32. **A button in the web app runs the graph once for the app's instance** *[amendment 32]* (2026-12-04; product task
    `T-324`, the owner's request). The owner (translation): "Can we add to the UI for now a button that would start the
    graph sync? Now it has to be typed in the console, which is not convenient for me". Until the feed on
    `note_written` (slice 6, week 51) the button is how an instance's graph is kept current; afterwards it stays for a
    manual run.
    - **Today.** `kos-graph process` runs only from a shell, with the pipeline's interpreter, `KOS_MODELS_CONFIG`, the
      app's `/mcp` and a store folder typed by hand. The server neither starts nor knows the module: `Graph.ts` and
      `GRAPH_ENABLED` (slice 6) are not built, and no route or page of the app names the graph.
    - **What is built.** One press starts one `process` command run over every final enriched note of the instance;
      the page shows that it runs, how far it is, and then its counts. The module's code, its commands, its output
      line and its log are not changed: the server runs the command as a person types it, and reads what the command
      already prints and logs.
    - **Where the button is: the Library page.** A panel "Graph" between the page's lede and its tabs, so it shows on
      both tabs, with the button "Update graph", one line of state and, after a run, its counts. The Library is where
      the types the graph writes live, and it exists today; an Objects tab is week 51 and would make this slice wait
      for a page of its own. When the Objects tab comes, the panel moves there unchanged.
    - **The server: the service `GraphRun`** (new `apps/server/src/GraphRun.ts`, an Effect `Context.Service` with its
      `layer`, composed in `main.ts` beside `Search.layer`; read `node_modules/effect/AGENTS.md` before writing it).
      Its interface: `status` (availability, the run in hand, the last finished run) and `start(operationId)`, which
      fails with a `Schema.TaggedError` `GraphRunRefused { reason, running? }`, mapped to `409` in one place as
      `SearchRoutes.ts` maps its `Refusal` *[amendment 32, reading N-9]*. It spawns the command as
      `PipelineProcess.ts`'s `runStep` spawns a start step: `node:child_process` `spawn`, `detached: true` (a process
      group of its own, so uv and its Python are stopped together), stdin ignored, stdout and stderr piped and read to
      their end (never left full) *[amendment 32, reading N-4]*. The launch is a value the tests replace with a stub,
      as `defaultLaunch` and `searchLaunch` are.
      - **The command.** In the pipeline module's folder (`apps/mdfy-pipeline`, the `cwd` of `PipelineProcess.ts`'s
        `defaultLaunch`): `uv run --locked --no-sync --no-env-file python -B -m kos_graph process --data <graph data
        directory> --mcp http://127.0.0.1:<PORT>/mcp --test-lake --all --passes staged --operation-id <operation>
        --log-level 6`. It is the pipeline's interpreter and its locked environment (`uv run --locked`), not synced
        again (`--no-sync`: the pipeline's supervisor runs `uv sync --locked` at every start of its worker, and the
        button is offered only while that worker is ready, below), uv loads no dotenv file (`--no-env-file`) *[amendment
        32, reading B-2]*, and the module's code comes by `PYTHONPATH`. No `--today` (the command run's UTC date), no
        `--registry` (the store's recorded file set), no `--again`, no `--answer-file`, no `--live-pass`. `PORT` is the
        port the server listens on (`Config.Port("PORT")` with `main.ts`'s default) *[amendment 32, reading N-9]*.
      - **The child's environment, and nothing else of the server's.** Built by one pure function (`graphEnvironment`,
        beside `stepEnvironment` in `PipelineEnvironment.ts`), each name only when the server's own value is set and
        not empty: `PATH`, `HOME`, `USER`, `LOGNAME`, `TMPDIR`, `LANG`, `LC_ALL`, `LC_CTYPE` (`baseEnvironment`);
        ~~uv's own settings as `stepEnvironment` takes them (`UV_*`, none of `UV_PUBLISH_*` or a name holding
        `PASSWORD` or `TOKEN`), except `UV_ENV_FILE`, which would make uv load a file of variables into the child
        *[amendment 32, reading B-2]*;~~ no `UV_*` name at all: the server's rule for its children (decided with product task
        `T-100`, its decision record written by that task's session) gives a step that runs code (`uv run …`) the base above and `PYTHONDONTWRITEBYTECODE=1`, plus what
        the step needs, and `--no-env-file` on every `uv run` *[amendment 32, the children's rule]*; and three set by the server:
        `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` (the absolute path of
        `apps/graph/src` in this checkout) and `KOS_MODELS_CONFIG` (`realpath(DATA_DIR)/models.toml`, the path
        `startPipelineProcess` already gives the pipeline and search). Not passed, even when the server has them: any
        key variable (`OPENAI_API_KEY`, `OPENROUTER_API_KEY`, a name the models file references), `MEMORY_OS_*`,
        `SEARCH_*`, `KOS_GRAPH_MCP_URL` (the URL is the option), `KOS_GRAPH_FAULT` and `KOS_GRAPH_CHECKING` (test
        switches never reach a run the button starts), proxy and certificate variables (the module's transport reads
        no proxy variable, amendment 31, and its interpreter finds the system's certificates without one). These are
        the uv launcher's names; uv and the operating system add a few of their own to the Python child (`UV`,
        `UV_RUN_RECURSION_DEPTH`, `VIRTUAL_ENV`, and on macOS `__CF_USER_TEXT_ENCODING` and `LC_CTYPE`) and nothing
        else *[amendment 32, reading B-4]*. The names, never the values, are logged at the spawn. ~~`stepEnvironment`
        passes `UV_ENV_FILE` to the pipeline's steps too; that is fixed by a task of its own, outside this amendment's
        scope.~~ The other children's steps are brought to the same rule by `T-100` *[amendment 32, the children's rule]*.
      - **The key.** The module resolves its key itself, from the models file's reference (amendment 1, step 1). A
        `{ file = …, var = … }` or Keychain reference needs nothing from the server. A `{ env = "NAME" }` reference
        would need that variable copied into the child, and the server cannot learn which one without reading the
        file; so the button is not offered for it (`key_by_variable`, below): the extraction job's key must be
        referenced by file or Keychain, as open question 5 already asks of the fed child. No key ever passes through
        the server.
      - **No new network door.** The routes are the server's own, on the address it already listens on (`127.0.0.1`),
        under `LocalOnly.layer` like every other route; the app has no authentication to add. Where `ALLOWED_HOST`
        names the owner's other devices, they reach this `POST` as they reach uploads and folder adds: the same trust,
        no wider *[amendment 32, reading N-8]*. The child gets no port and listens on nothing; its only connections are
        the app's own `/mcp` on loopback and the model the instance's models file names, judged by its egress rules
        note by note, as for a run typed in a shell.
    - **One run at a time, and the server's stop.** `GraphRun` holds its state in one `Ref`: `idle`, `running`
      (the run in hand) or `closing`. `start` judges availability afresh (it never trusts the last `GET`), then in one
      `Ref.modify` refuses `already_running` (with the running run's operation ID) or `host_shutdown` (`closing`), or
      takes `running`; the spawn and the registration of its group follow as one uninterruptible step *[amendment 32,
      reading N-1, N-9]*. The server's signal handler (`SIGINT`, `SIGTERM`, as `Pipeline.ts` handles them) and the
      layer's finalizer set `closing` first, then send `SIGTERM` to a running group and `SIGKILL` 10 s later. A run
      that ends after `closing` was set is `stopped` `host_shutdown`, whatever its exit status and output line (the
      HTTP server closes first, so the child's next `/mcp` call fails) *[amendment 32, reading N-2]*. A press while a
      run is in hand starts nothing and answers `409` `already_running`; the page keeps showing that run. A run typed
      in a shell at the same time is refused by the module's store lock (exit 3), as two shell runs are.
    - **The data directory and the Lake.**
      - **The graph data directory** is `GRAPH_DATA_DIR` when set, else `<DATA_DIR>/graph`: the place "Fed by the
        server" gives the child, and the place every stand of this specification uses. An installation whose store
        lies elsewhere sets the variable *[amendment 32, reading B-3]*. A relative value does not stop the server: the
        button is `graph_data_dir_not_absolute` *[amendment 32, reading N-7]*. The server never creates the directory
        and never creates a store in it: without a regular file `graph.sqlite` there the button is `graph_not_set_up`,
        because `process` makes a store before it refuses `owner_missing`. A directory that holds another instance's
        store is opened and migrated by `process`, which records a run row and closes its stopped note runs, then is
        refused by the guard (`marker_mismatch`) before any note is read, any model called or anything written to
        the Lake. A store deleted between the server's `stat` and the spawn is made new and empty, then refused
        `owner_missing` *[amendment 32, reading N-10]*.
      - **The Lake** is the instance's own, the one the server serves at its `/mcp`. The run always carries
        `--test-lake`, and the module's guard decides as for any run: a Lake this store did not mark is refused
        (exit 4, the guard's reason, nothing read, nothing called, nothing written). The button neither marks a Lake
        nor records an owner: `lake mark-test` (only when the Lake is new and empty) and `owner` stay commands typed
        once when an instance's graph is set up.
    - **When the button is offered.** `status` answers `available: true`, or `false` with the first reason of this
      list, judged from memory and from `stat` calls, never by spawning:
      1. `module_missing`: `apps/graph/src/kos_graph/__main__.py` is not a regular file in this checkout;
      2. `graph_data_dir_not_absolute` *[amendment 32, reading N-7]*;
      3. `pipeline_disabled` (`PIPELINE_DISABLED=true`) or `pipeline_not_ready` (the pipeline's availability is not
         `ready`): the run reads every note through the pipeline, and a ready worker means its environment was
         synced and its models check passed;
      4. the `extract_graph` row of the pipeline's last models check: no row, or a row whose `state` is not
         `configured`, gives that row's `reason` (`model_not_configured`, `off`, …; no file at all is
         `model_not_configured`);
      5. `key_by_variable`: that row's `key_source` is `env`;
      6. `key_missing`: that row's `key` is `missing`; `egress_none`: its `egress` is `none` (every note would end
         `not_done` at no cost; shown before the press instead) *[amendment 32, reading N-6]*;
      7. `graph_not_set_up`: no regular file `graph.sqlite` in the graph data directory.
      The check's row is read where the check is decoded: `decodeModelConfigCheck` (`ModelConfigCheck.ts`) also takes
      from the check's `jobs` the row whose `job` is `extract_graph` (`state`, `reason`, `key_source`, `key`,
      `egress`, each a code; any other field of it ignored, an absent row is `undefined`), `startPipelineProcess`'s
      `configured` callback receives it, and `Pipeline.layer` keeps the latest in a context tag `GraphJobCheck` it
      returns for `GraphRun` *[amendment 32, reading N-9]*. The server still never parses the models file and never
      resolves a key. The panel shows the reason in words and the button disabled; it is not hidden, so the owner sees
      why.
    - **The routes** (new `apps/server/src/GraphRunRoutes.ts`, under `LocalOnly.layer`, composed in `main.ts`; the
      web app's Vite proxy gains `/graph`, `WebApp.ts`'s comment lists it):
      - `GET /graph/run` → `200` the status as JSON: `{ available, reason?, running?: { operationId, startedAt,
        phase, notes: { done, unchanged, skipped, notDone }, ms }, last?: { operationId, startedAt, finishedAt,
        outcome, reason?, exitCode, counts?, notDoneReasons? } }`. `phase` is `starting` (spawned, no `RUN_STARTED`
        yet), `checking` (from `RUN_STARTED` until `TEST_LAKE_CONFIRMED`), `listing` (until the first
        `NOTE_RUN_STARTED` or `NOTE_RUN_SKIPPED`: `--all` reads every note before the first run) or `processing`.
        The last finished run is kept in memory until the next run or the server's restart (the store keeps every
        run; the page shows only the last).
      - `POST /graph/run` with `Content-Type: application/json` and the body `{}` (at most 1 KiB; any field is `400`):
        `202 { operationId }` when started; `409 { reason }` when not (`already_running` with `operationId`,
        `host_shutdown`, or the availability's reason); `415` for another content type, so a page of another origin
        on this machine must ask first, as `SearchRoutes.ts` explains. Every answer has `Cache-Control: no-store` and
        `X-Operation-Id`.
      - Neither answer ever holds a path, a key, a URL, a model's key reference, a note's text, a name, an alias, a
        quote or a proposal's name: only codes, counts, times and identifiers.
    - **The relay of the child's log** *[amendment 32, reading B-1, N-5]*. The server relays the child's stderr into its
      own log through `pipelineStderr` (with a fresh token that the child never sees, the operation ID and a
      classifier `graphFields` of its own, as search has `searchFields`). The relay drops a whole line with a field
      its classifier refuses, so `graphFields` judges by key and value form, as `pipelineFields` does, not by a closed
      list of events, and the module's log contract ("No event holds note text, a quote, a name …") is what lets it:
      - any key: an integer (`^\d{1,15}$`), `-`, `none`, `true` or `false` (lower case, as `log.py` writes them), a
        SHA-256 (`[a-f0-9]{64}`, with or without `sha256:`; `content_id`, `note_sha256`, `request_sha256`,
        `eligible_sha256`, `answer_sha256`, `prompt_digest` …), a UUID (`run_id`, `run`, `operation_id`, `marker`,
        `draft_id`, `lake_id`, `subject`, `object` …);
      - a decimal (`^\d{1,9}(\.\d{1,9})?$`) under `cost`, `cost_usd` ~~;~~ and `minutes` *[amendment 32, browser
        check]*;
      - a code (`^[a-z][a-z0-9_.:-]{0,63}$`) under a listed key. ~~`command`, `result`, `reason`, `outcome`, `step`,
        `stage`, `root`, `scope`, `phase`, `finish`, `retry`, `trigger`, `variant`, `mode`, `job`, `provider`,
        `locality`, `layer`, `doc_type`, `state`, `document`, `meeting`, `modified`, `live_pass`, `extractor_version`,
        `registry_version`, `version`, `status` (a number or a code)~~ The list is complete for every field a
        `log.event` call of `apps/graph/src` writes, its spread dictionaries included (counted from the code at the
        browser check of 2026-12-04) *[amendment 32, browser check]*: `action` (`STORE_OPENED`'s `opened` or
        `created`, the projection's and the inbox's actions), `class` (a relation's key), `client`, `code` (a quota
        refusal's or a protocol error's code), `command`, `doc_type`, `document`, `fault`, `finish`, `job`, `key` (a
        registry key in `REGISTRY_REFUSED`; below for its other forms), `kind` (`LAKE_WRITE`'s), `lake_id`, `subject`
        and `object` (a Lake ID that is not a UUID, `system:…`), `layer`, `live_pass`, `locality`, `meeting`, `mode`,
        `modified`, `new` and `old` (`STATUS_CHANGED`'s statuses; in
        `PROJECTION_WRITTEN` of a number or a date value also a number, an integer or a decimal, or a day), `outcome`, `phase`, `precision`, `provider`,
        `reason`, `reference_rule`, `result`, `retry`, `role`, `scope`, `stage`, `state`, `status` (a number or a
        code), `step`, `time_kind`, `tool`, `trigger`, `type` (`OBJECT_CREATED`'s type key) and `variant`; the
        browser check found `action` missing (`STORE_OPENED` dropped on a refused run), and the count found `class`,
        `client`, `code`, `fault`, `kind`, `new`, `old`, `precision`, `reference_rule`, `role`, `time_kind`, `tool`,
        `type` and the non-UUID forms of `lake_id`, `subject` and `object` missing too;
      - a version (`^\d{1,6}(\.\d{1,6}){0,3}$`) under `version`, `extractor_version`, `registry_version` and
        `files_version`; a day (`YYYY-MM-DD`) under `today`, `as_of` and `protocol` (the MCP protocol's date, a list
        of two in `MCP_SERVER_READY`) *[amendment 32, browser check]*;
      - an assertion's short key, its first 16 hex digits (`log.short`), under `key`, `write_key`, `winner` and
        `keys` (a list), and a digest's first 16 hex digits under `digest` and `sha256` (a list) *[amendment 32,
        browser check]*; `key` also as `found` (`MODEL_CONFIGURED`) ~~only~~;
      - a store identifier (`^[A-Z]-\d{1,6}$`: an inbox entry `P-nnnn`, a registry file `F-n`) under `entry`, `file`
        and `files` (a list) *[amendment 32, browser check]*;
      - `message` only as the module's quota sentence, exactly as `log.py` writes it (spaces as `_`; a test pins it)
        *[amendment 32, browser check]*;
      - `error_class` (`^[A-Za-z][A-Za-z0-9_]{0,63}$`); `model` only as a name in the models check's `models`, or
        `none` or `-`; `host` as a host name or a loopback address (no port, no path);
      - a comma-joined list only of values each of which its key accepts.
      A field a later change of the module adds is dropped with its line until this list names it: the test of AC-24
      (i) that reads the module's `log.event` calls keeps the two in step *[amendment 32, browser check]*.
      So `MODEL_CALL_SENT`, `EGRESS_DECIDED`, `EGRESS_REFUSED`, `RUN_FINISHED` with every counter of the output line
      (the session counters `batches`, `resumed`, `repaired`, `remade`, `status_changes`, `projection_writes`, `held`
      among them) and a skipped note's `NOTE_RUN_STARTED model=none` pass whole, and a button's run keeps the same story
      as one typed in a shell. A line still dropped is counted in `RELAY_DROPPED`.
    - **Progress and the counts: what the command already gives.**
      - **While it runs:** from the relayed events, each `NOTE_RUN_FINISHED` by its `result` (`done`, `not_done`;
        `reason` kept for a `not_done`) and each `NOTE_RUN_SKIPPED` by its `reason` (`unchanged` and `epoch_updated`
        count as unchanged, the rest as skipped). The total of notes is not known before the end (`process` logs no
        plan size), so the page says "12 notes so far", not "12 of 17".
      - **At the end:** the outcome by exit status (below; the line's own `outcome` is not kept) *[amendment 32, reading
        N-3]*, and the counts from the one JSON line `process` prints on stdout, decoded with an Effect `Schema` in
        which every field is optional (a refused run's line has only `run_id`, `command`, `outcome`, `reason`,
        `contradictions`, `lake_calls`, `lake_ms`) and which keeps only: `reason` (a code, `[a-z_]` up to 40
        characters, else `unknown`), `notes`, `done`, `unchanged`, `skipped`, `not_done`, `claims_refused`,
        `stopped`, `not_started`, `objects_created`, `aliases_added`, `claims`, `refused`, `assertions_written`,
        `assertions_known`, `withdrawn`, `cost_usd`, `cost_unknown`, the length of `contradictions`, and of
        `proposals` its length and the number with `new: true`, with `proposals_suppressed` and
        `proposals_existing_type`. Every other field, each proposal's `name` among them, is never kept, logged or
        answered. To these the server adds `enriched`, the sum of the relayed `NOTE_RUN_FINISHED` events' `enriched`.
        A line over 256 KiB, not JSON, or absent does not change the outcome: the counts are then taken from the
        relayed `RUN_FINISHED` (which carries every integer of the line), and the cost and the proposals are shown
        as unknown *[amendment 32, reading N-4]*.
      - **What the panel shows after a run**, in words: notes processed (`done`), already up to date (`unchanged`),
        skipped (`skipped`), not done (`not_done`, with each reason and its count); objects created
        (`objects_created`) and known objects enriched (`enriched`); links and values accepted, new or already known
        (`claims` less `refused`), and refused (`refused`) *[amendment 32, reading N-12]*; new assertions
        (`assertions_written`); type proposals touched (the proposals' count, "N new"); and the cost (`cost_usd`,
        "unknown for N calls" when `cost_unknown` is not 0). The output line counts links and values together, and
        the panel shows that one count (open question 15, closed).
      - **The outcome by exit status:** 0 `done`; 1 `done_with_refusals` (claims refused); 7 `not_done` (some note
        runs not done, their reasons shown); 8 `stopped` with `quota_exhausted` (no credit; `not_started` shown); 2
        `refused` with the line's `reason` (`owner_missing`, …); 3 `refused` `store_in_use` (the line's reason is
        `in_use`; the words: "another graph run is using the store"); 4 `refused` with the guard's reason
        (`no_marker`, `store_not_bound`, `marker_mismatch`, …); 6 `refused` with the line's reason (a registry file
        gone or changed); 5 `failed` with the line's reason (a store `unreadable` or `too_new`, the Lake, the
        unforeseen) *[amendment 32, reading N-3]*. A spawn that failed is `failed` `spawn_failed`; a run past the
        limit `failed` `time_limit`; a run that ended after `closing` `stopped` `host_shutdown`; any other exit with
        no line `failed` `exited` with its status. Each shows in words, and the button is offered again.
      - **The limit.** A run is stopped after 120 minutes (`SIGTERM` to the group, `SIGKILL` 10 s later): each call
        ends by its 240 s deadline (amendment 31), so only a store with very many new notes reaches it. Its words say
        that the next press goes on where it stopped (a note done is `unchanged`) *[amendment 32, reading N-13]*. A
        run stopped so, or by the server's stop, leaves its note run `not_done` `stopped` for the next command to
        close (`persist.close_stopped`).
    - **The page** (new `apps/web/src/graphRun.ts`, the store, with its `fetch` and timers injected as
      `processing.ts` takes them; `apps/web/src/graphRunPanel.tsx`; the words in `apps/web/src/graphRunWords.ts`;
      `library.tsx` places the panel). It asks `GET /graph/run` when the Library page opens, every 2 s while a run is
      in hand, every 30 s otherwise while the page is visible, and not while it is hidden. The button is disabled
      from the press until the answer says no run is in hand, and while `available` is false (with the reason in
      words). A `409 already_running` shows the run in hand, not an error. A failed request shows "Can't tell now"
      and is asked again after 10 s. Every code the page does not know is shown as itself, never dropped.
    - **The log** ([logging](../architecture/LOGGING.md), function `GraphRun`, through `pipelineTrace`; every event carries `operation_id`, the run's
      own, which the child's relayed lines carry too, so one run reads as one story):

      | Event | Imp. | Fields |
      |---|---|---|
      | `GRAPH_RUN_REQUESTED` | 6 | `operation_id` |
      | `GRAPH_RUN_REFUSED` | 9 | `reason` (`already_running`, `host_shutdown`, and each reason of the availability list), `running` (the run in hand's operation ID, or `-`) |
      | `GRAPH_RUN_STARTED` | 8 | `launcher_pid`, `names` (the launcher's environment names, sorted), `data` (`default` or `set`, never the path) |
      | `GRAPH_RUN_PHASE` | 6 | `phase` |
      | `GRAPH_RUN_FINISHED` | 9 | `outcome`, `reason` or `-`, `exit_code`, `signal`, the kept counts, `counts_from` (`line`, `log`), `ms` |
      | `GRAPH_RUN_FAILED` | 10 | `reason` (`spawn_failed`, `time_limit`, `exited`), `error_class`, `exit_code`, `ms` |
      | `GRAPH_RUN_STOPPING` | 8 | `reason` (`host_shutdown`, `time_limit`), `launcher_pid` |
      | `GRAPH_RUN_AVAILABILITY` | 8 | `available`, `reason` or `-`; logged when the answer changes, not at every `status` |

      The child's own lines follow, relayed as above, and `RELAY_DROPPED` counts what the classifier refused. No event
      holds a path, a URL, a key, a variable's value, note text, a name, an alias, a quote or a proposal's name.
    - **Slice 6 later.** When the fed child is built, `start` becomes a job of that child (the button's route and the
      page unchanged), since the child then holds the store; until then `GraphRun` is the server's only way into the
      module, and `GRAPH_ENABLED` is not read by it.
    - **Known limits.** The total of notes is not shown before the end; a run cannot be stopped from the page; the last
      result is forgotten at the server's restart; an `env` key reference is not offered; the first run on a large
      store takes as long as the same command typed in a shell. Each press spends from the account the models file
      names with no estimate shown beforehand; the last run's cost on the panel is the guide *[amendment 32, reading
      N-13]*. The availability rests on the models check of the worker's last start; a models file edited since is
      read afresh by the child, which may refuse what the panel offered (never the other way) *[amendment 32, reading
      N-6]*. A server killed outright (`SIGKILL`, a crash) leaves the detached group running until its next `/mcp`
      call fails or, if the server is back on the same port, to its end; meanwhile a press is refused `store_in_use`,
      so nothing runs twice *[amendment 32, reading N-1]*.
    - **What must keep working.** Amendments 1 to 31 as amended; the module's commands, output line, exit codes and log
      unchanged; the pipeline's start, its models check and the search child as before; a server whose graph is not
      set up shows the disabled panel and nothing else changes.
    - Read on 2026-12-04 by a Verifier: 4 blocking findings (B-1 to B-4) and 14 notes; corrected in place, each marked
      *[amendment 32, reading …]*.
    - AC-24 checks it.
33. **A lone word names no one until the store has seen it in a fuller name** *[amendment 33]* (2026-12-04; the
    product session's direction, translated: fix at its root why code merged the Work "домашка" across three notes, by
    a structural rule only, shown on the recorded x2 stand's answers before any paid run, every bar kept). ~~This
    amendment is a draft until one reading by a Verifier.~~ Read by a Verifier on 2026-12-04 (`review-amendment-33.md`,
    recount `review-a33-count.py`, which reproduces every figure): not ready, with two blocking points, B-1 (a rerun of
    the same note) and B-2 (a descriptive name anchors its common word), fixed as the reading wrote them; notes N-1 to
    N-10 taken in. Each change is marked *[amendment 33, reading]*. The Architect's notes, with the offline count and its
    script, are `architect-notes-a33.md` beside the measurement's other notes.
    - **The evidence.** The orchestrator's diagnosis (`diagnosis-domashka.md`), checked by the Architect against the
      drafts of stand-a29f2 (3.6), its replay x2 (3.7) and the five replays y2a to y2e (3.8, revision 3 built), which
      hold the same items and decisions:

      | Note | Item | Decision | Quote | Evidence of the pick (`mergeguard.evidence`) |
      |---|---|---|---|---|
      | chats/gpt-teaching-format | Work "домашка" | `new` | "… в переписку или в комментарии к домашке" | – |
      | chats/gpt-assistant-hiring | Work "сбор домашек", `match` that Work's label | `enriched`, `model` | "По задачам: чат потока, напоминания о занятиях и сроках, сбор домашек, логистика" | "домашка", standing by the ending tolerance |
      | notes/homelab-journal | Work "домашка", `match` that Work's label | `enriched`, `model` | "Прогнал на старых домашках потока 3" | "домашка", by key (grounded) and standing |

      No second look was asked. Revision 2's weak test did not fire: Work is compatible with every Task, Project and
      Meeting, yet no stored word of any of them matches "домашка" by `shares_word` ("домашек" has its length and is no
      prefix of it). Even the aliases "сбор домашек" and "собирать домашние задания" that the first merge stored on the
      Work did not make the form shared, being the same object's. This is revision 2's known limit "the first of a
      kind": three senses of one common noun (homework as a topic of a channel, the assistant's duty of collecting it,
      one cohort's old homework used as test data) joined by code.
    - **Why it is code's defect.** Amendment 28 makes code the judge of a model's pick. Code takes a pick when one form
      of the known object stands in the quote or keys the name, and revision 2 withdraws a one-word form only on
      negative evidence: another known object shares its word. A one-word form that nobody else holds yet was taken as
      positive evidence of one individual. It is none: a single word that the store has never seen beside a fuller name
      of the object says nothing about which individual it names.
    - **The rule.** A one-word form carries a pick by code only when the store holds it as part of a fuller name of the
      same object, and no other known object of a compatible type shares it.
      - **Anchored.** A one-word strong form F of the known object K is **anchored** when another strong form of K
        (`Known.strong_forms()`, revision 4) has two or more words and one of its words matches F's word by
        `mergeguard.shares_word`. Words are `stands`'s words (normalised, split on spaces). "Ильяс" is anchored in
        "Ильяс Галиев"; "Qadam" in "Раунд Qadam AI"; "домашка", "раунд", "Telegram" and a person known only as "Алия"
        are anchored in nothing.
      - **Weak.** Revision 2's definition gains a third condition. F is weak for an item of type T when F has exactly
        one word and either (2) its word matches, by `shares_word`, a word of a stored form of another known object of
        a type compatible with T (revision 2, unchanged), or **(3) F is not anchored in K** *[amendment 33]*.
      - Everything else of revision 2 stands as written: a weak pick (every form of its evidence weak) is refused with
        cause `form_weak` and goes to the second look; a weak strong rule hit counts as hint-only (shape 2, cause
        `form_weak`); the order of the checks; the owner admitted by name, `M-REC`, the overlay, repeats and the fill's
        own new objects exempt; the fill ends a weak pick or hit `unsure` with a pair and no second look. As in
        revision 2, an index that offers no `shares` (a test double) runs no weak test.
      - **The note's own objects** *[amendment 33, reading B-1]*. Condition (3) does not apply to a known object made by a
        run of the same source content as the deciding run (`idx_objects.run` → `run_runs.source_content_id` equals the
        deciding run's). It is the note's own word for an object it named first: provenance, not words. An object this
        content only enriched earlier is not exempt (so homelab-journal's re-extraction does not re-admit its `3.8`
        merge into gpt-teaching-format's Work). Without it, every rerun of a note (`--again`, step 4's re-extraction after
        this version change, a backfill that re-reads an extracted note) would ask about, or in a fill or backfill
        duplicate, the note's own one-word objects. Condition (2), sharing, still applies to them.
      - **Hint rows never anchor.** A form a second-look merge stored is a hint (revision 4). If it anchored, one wrong
        "same" (W1's shape) would let every later pick of the bare word merge by code, the cascade revision 4 closed.
        So a known object born with a one-word name stays unanchored until a direct, quoted merge or its own note
        stores a fuller name as a strong form.
      - **Why it is structural.** It names no word, no type, no language and no script. It reads only the known
        object's own strong forms, its provenance, and the word rule `shares_word` that revision 2 already uses.
        Revision 2 asks whether the store shows the word fits another individual; this asks whether the store holds the
        word in a fuller name of this one. ~~It is revision 2's test made whole~~ It closes "the first of a kind" for a
        known object whose strong forms hold the word in no fuller name; a common word stored beside a fuller name of its
        object still merges by code (Known limits, "A descriptive name anchors its common word") *[amendment 33,
        reading B-2]*.
    - **What it sends**, counted by the Architect on the recorded stands, read-only and with no model call (the notes,
      section 3). Rows: every item `enriched` by `model` or `rule` into an object an earlier run made, the owner apart;
      forms: the strong rows of runs started before the item's run. Order: an item the rule sends is taken as answered
      "same", so the rows its run stored on that object count as hints from then on (the upper bound of later sends).

      | Recorded run (and its replays) | Merges by code | Sent by revision 2 today | Sent by this amendment | Of them Persons | Notes newly asking | Largest pairs in a note, before → after | Residue: one-word code merges left, anchored *[amendment 33, reading B-2]* |
      |---|---|---|---|---|---|---|---|
      | a29f1 (x1, y1) | 58 (56 on the replays) | 2 (0 on the replays, already asked) | 13 | 4 | 6 (5) | 4 → 5 | 9 |
      | a29f2 (x2, y2a–e) | 65 (62) | 3 (0) | 13 | 4 | 6 (5) | 4 → 5 (5 → 6) | 10 |
      | a29f3 (x3, y3) | 53 | 0 | 9 | 4 | 6 | 3 → 4 | 9 |
      | a29t2, Terra (xt, yt) | 57 (56) | 1 (0) | 14 | 4 | 5 | 3 → 4 (4 → 4) | 6 |

      The residue (the reader's recount) is seven first names into full names (Лейла, Кайрат, Арман, Марат, Санжар,
      Айгерим, Ильяс), "Qwen" into "Qwen3 8B", and, on seven stands, qadam-term-sheet-outline's "Qadam AI — основные
      условия раунда" into "Раунд Qadam AI" on the word "раунд" alone, anchored by that object's own fuller name. All are
      correct by the gold; the last is the limit B-2 names.

      Each replay sends exactly what its recorded run's row says. By kind:
      - **x2:** the two "домашка" picks (Work); four picks of one Person, "Алия" (below); seven picks of named products
        and organisations: ChatGPT twice, Claude twice, Telegram twice, Hermes once.
      - **x1:** the two "раунд" picks (Project: qadam-term-sheet-outline's "## Раунд" and claude-qadam-dd's "решили
        входить в раунд", into sozvon-sanzhar's "раунд"), the four "Алия" picks and the same seven named ones.
      - **x3:** the four "Алия" picks and five named ones.
      - **Terra:** the four "Алия" picks and ten named products.

      **The Person.** The note potok-3-retro makes the Person "Алия" with no surname. In the recorded runs
      potok-4-plan's direct merge of "Алия Нурланова" stored the full name as a strong alias, which anchored the later
      picks. Under the rule that pick is asked; a "same" stores the full name as a hint, which anchors nothing, so the
      three later picks of "Алия" (gpt-assistant-hiring, telegram/arman, telegram/aliya) are asked as well: four Person
      pairs a run, one individual. Without the order effect the rule sends 10 / 10 / 6 / 11 with one Person.
    - **The C pairs.** No pair of C1–C21 is moved from code to the second look on any of the sixteen stands: none of the
      sent items is an instance of one (amendment 33's condition; on the recorded 3.6 stands revision 2's sharing
      also sends C2, as AC-25 (i-a) says *[amendment 33, acceptance]*). The C pairs that rest on one-word forms today keep their path: C2 ("созвон",
      `form_weak` already, by sharing), C14 and C20 (`merge_unquoted`), C16 (`alias_hint`); their causes come before the
      weak test. Where C14, C16 or C20 are code merges (x1 to x3), their form is anchored ("Ильяс Галиев", "Раунд Qadam
      AI") and stays a code merge. Requests that carry C pairs gain one or two pairs each (claude-qadam-dd,
      grok-homelab, qadam-term-sheet-outline on x1, telegram/aliya with C17–C19, D1 and R4, telegram/arman with W1);
      the largest request holds 6 pairs, under `SECOND_LOOK_MAX_PAIRS` (20).
    - **The expected verdicts** of revision 3's request, unchanged:
      - gpt-assistant-hiring's "сбор домашек" against the Work "домашка" of gpt-teaching-format: **not same**. One side
        is a duty of the hire, the other homework as a kind, spoken of in general; no owner, date, people or event ties
        them ("a kind in general against a particular one").
      - homelab-journal's "домашка" against the same Work: **not same**. One cohort's old homework used as test data
        against homework in general; only the common word is shared.
      - The four "Алия" pairs: **same**. A first name for the full name; what the found passages say (she co-teaches
        the stream, she is the assistant's co-host, she writes the message) agrees with the known passage (stream 3's
        homework review). Revision 3's first bullet names this case. The reading judges the first two "same" with high
        confidence and telegram/aliya's and telegram/arman's (reported speech, the weakest) as probable. A refusal on any
        of them is a duplicate Person that fails `DEC-333`'s bar; it is reported to the product session as found and is
        not tuned away (no wording, rule or exemption is changed to pass it). A refusal of the first pair cascades: the new
        Person "Алия Нурланова" is then a rule hit for gpt-assistant-hiring's pick, which ends `unsure` with two pairs
        *[amendment 33, reading N-3]*.
      - ChatGPT, Claude, Telegram, Hermes, WhatsApp: **same**: proper names of one product or organisation.
      - x1's "раунд": claude-qadam-dd's **same** (the same decision with the same partner); qadam-term-sheet-outline's
        bare heading "## Раунд" is expected **same** (the note is that round's term sheet), and a "not same" there
        leaves a duplicate Project, which no gold form names.

      So on x2 the Work "домашка" stays one object of gpt-teaching-format, and the two other notes each make a new Work
      with one `possibly_same_as` to it.
    - **Alternatives weighed** (counted the same way, order effect included; the notes, section 5).
      - **(a) Every one-word form is weak**, whatever other objects hold (also the reading "the names must share more
        than one word"): 22 / 23 / 18 / 20 sent a run, 12 / 12 / 12 / 10 Persons, seven different people, among them
        C14's and C16's "Ильяс" where it is a code merge today. `DEC-333`'s 0 duplicate persons would rest on seven
        people's verdicts every run. Rejected, as revision 2 rejected it.
      - **Cover**: the pick is weak when its evidence is one-word and the item's own name has more words (the
        structural reading of "the known form inside a longer phrase"). It sends "сбор домашек" but not
        homelab-journal's "домашка", whose name equals the form: half the defect, with 2 / 4 / 5 / 2 sent and 2 to 5
        Persons. Rejected.
      - **Case**: on this corpus it would spare the brands and catch "домашка", but "## Раунд", "Созвон" and every
        common word at the start of a sentence are capitalised, and a script without case has nothing to read: a
        per-script branch. Rejected, as revision 2 rejected it.
      - **Anchoring by the item's own name** (the item's longer name holds the word): the item's name is the claim
        under judgement and cannot vouch for itself; "первый агент" and "агент остатков" would anchor "агент". Rejected.
      - **Anchoring by hint rows**: see "Hint rows never anchor". Rejected.
      - **A Person exempt by type**: spares the four Person pairs; a branch by type against amendment 28's uniform
        test. Not taken: the product session accepted on 2026-12-04, as the reading recommends, that a Person known by a
        first name goes to the second look with no exemption, and AC-25's replays are the test. It stays the owner's lever
        if AC-25 clause 3 fails *[amendment 33, reading N-4]*.
      - **Chosen: anchoring**, the positive evidence beside revision 2's negative evidence.
    - **In code.**
      - `mergeguard.py` gains `anchored(form, forms, ending=MERGE_ENDING) -> bool`, pure: true when `form` has exactly
        one word and some form in `forms` with two or more words holds a word that `shares_word(form's word, word,
        ending)` matches. `stands`, `has_key_of`, `grounded`, `refuses`, `one_word`, `shares_word`, `evidence`,
        `MERGE_ENDING` and `MIN_KEPT` are unchanged.
      - `matching._weak_form` gains the known object's strong forms and returns, for an index that offers `shares`,
        `one_word(F) and (shares(F, …) or (not own and not anchored(F, K.strong_forms())))`, where `own` is true when K
        was made by a run of the deciding run's source content; `_weak_pick` and `_weak_hit` pass them.
        `fillpolicy._weak_form` does the same with `MemIndex.strong_forms(object_id)`. `ObjectIndex` gains a read-only
        accessor of the source content that made an object (or `Known` carries it), and `MemIndex` carries it in `objs`;
        `decide` and `fillpolicy.decide` are given the deciding run's source content *[amendment 33, reading B-1]*.
        `ObjectIndex.shares`, `MemIndex.shares` and the word map are unchanged.
      - **Counted and logged as revision 2 counts them.** The cause stays `form_weak`; `form_weak`, `merges_unquoted`
        and `SECOND_LOOK_ASKED weak_pairs` count both conditions. No count, field or event is added, so the server's
        relay of the log (amendment 32) is untouched. The Verifier tells the two conditions apart with the built
        `anchored` and `shares`.
    - **Versions.** Code only. Decisions change, so the extractor version rises: the single run's from `2.8` to `2.9`,
      the staged run's from `3.8` to `3.9`; fill and backfill drafts take `3.9`. A note whose latest done run is `2.8` or
      `3.8` is extracted again (step 4). Unchanged: every prompt and its digest (the second look's stays
      `42e3012047c210b2…`), the definitions and the rendered registry blocks (amendment 29's pin test changes in its
      versions only), the draft's version, `secondlook.VERSION_FLOOR` (`2.5`, `3.5`) and `SECOND_LOOK_MAX_PAIRS`.
      SPEC-074's mentions of `3.8` are read as `3.9`, and its writer is told. The recorded extraction answers of a29f1,
      a29f2, a29f3 and a29t2 are valid answers to this version's prompts, so they replay: AC-25.
    - **Cost.** One more second-look request in five or six notes a run and 9 to 14 more pairs. At the rates of
      revision 3's notes (Flash about $0.05 a million input and $0.48 a million output tokens; about 1,700 input tokens a
      request and 70 output tokens a pair, measured on y1 to y3), a Flash replay rises from about $0.0011 to about
      $0.0021 (x2), $0.0020 (x1) and $0.0016 (x3); a live Flash run's second look rises by the same, under 1% of the
      run. AC-25's paid part is seven Flash replays, about $0.014 (its "Cost").
    - **Known limits.**
      - **A one-word name is asked on every later note.** An object the store knows only by one word (a brand, a person
        known by a first name, a bare common noun) is asked each time a later note picks it, for good, since a
        second-look merge stores hints. Each pair is cheap; a Person pair rests `DEC-333`'s bar on its verdict. On the
        persona corpus that is one person, four pairs a run.
      - **AC-20 (ii) changes.** Its "Динара", made first-name-only and then picked by "Динара Сапарова", is a code merge
        today and goes to the second look under this rule: with no answer a new Person with a pair, with "same" a merge
        of layer `second_look`. Amendment 28's widening ("persons in an inflected quote still merge") then holds by code
        where the store holds the fuller name, and through the second look elsewhere. Accepted by the product session on
        2026-12-04 *[amendment 33, reading N-4]*.
      - **A correct merge can now be lost** where it was a code merge (the brands, the "Алия" pairs, x1's "раунд"), when
        the second look answers "not same". It leaves a pair and a duplicate of its kind; for the Person, a duplicate
        person and a failed bar. AC-25 measures it: about 45 brand verdicts and 28 Person verdicts over its seven replays
        *[amendment 33, reading N-8]*.
      - **A descriptive name anchors its common word** *[amendment 33, reading B-2]*. An object whose first note gives a
        fuller name holding the word and the word alone as an alias (on the stands: "Раунд Qadam AI" with "раунд") lets a
        later bare pick of that word merge by code; which note runs first decides. The same three "домашка" notes in
        another order, the first answering "домашка потока 3" with the alias "домашка", would merge by code again. The
        prompt's "never a common word alone" (amendment 29) is the only defence. AC-25 (ii-h) shows it on purpose.
      - **A wrong anchor holds.** A fuller form that an earlier wrong direct merge stored anchors the bare word;
        aliases stored before are not migrated (amendment 28's limit).
      - **The note's own object** *[amendment 33, reading B-1]*. A one-word object stays mergeable by code from reruns of
        the note that made it; another note's pick of it is judged.
      - **Longer generic forms** ("первый агент", "созвон 3 ноября") still merge by code when they stand (revision 2's
        limit, unchanged).
      - **The fill** makes a duplicate without asking: an unanchored one-word pick or hit in a fill ends `unsure` with a
        pair, every time (revision 2's limit, now wider). For a Person known by a first name this is a duplicate person
        every time, which `DEC-333`'s bar does not measure: no fill is in AC-25 *[amendment 33, reading N-9]*.
      - **Script.** Anchoring compares normalised words, with no Latin key: a fuller name stored only in another script
        does not anchor the bare word.
      - **Inflected fuller names** *[amendment 33, reading N-2]*. `shares_word` cuts no letter, so a one-word form
        anchors only in a fuller name holding the same word or a longer form of it: "лейле" is not anchored in "Лейла
        Хасанова" (the pick still merges when "Лейла" is also in its evidence).
      - **Terra is not re-measured.** The owner will not run Terra (product decision `DEC-343`); its counts above are
        offline only.
    - **What must keep working.** Amendments 1 to 32 as amended, and every injected criterion, except the outcomes
      AC-25 (ii) names: AC-20 (ii)'s Person case and AC-21 (x-c). A rerun of a note keeps every outcome it had (the
      note's own objects) *[amendment 33, reading B-1]*. An injected case whose pick or rule hit rests only on
      one-word forms that are not anchored changes its outcome; the Implementer lists each with its cause, and none is
      taken as expected unless AC-25 names it. Revision 3's accepted state: W1, R2–R4 refused, the C pairs, the owner's
      allowed D1 and "Qadam", and the C9 loss accepted (`DEC-343`).
    - AC-25 checks it.

34. **The graph reads speech notes: recorded calls and voice messages become objects** *[amendment 34]* **Status: ready, after one reading, corrected** *[amendment 34, reading]* (2026-12-07;
    product task `T-323`, queued by the owner on 2026-12-03 after `T-322`; the transcript consents of product decisions
    `DEC-336`, `DEC-341` and `DEC-343` ("Recordings, 2026-12-04"); the meeting of `DEC-327`; the bar of `DEC-333`). ~~This
    amendment is a draft until one reading by a Verifier.~~ Read by a Verifier on 2026-12-07 (`reading-a34.md`): not
    ready, with two blocking points, B-1 (a live run given `--live-pass`) and B-2 (no path when a description does not
    finish on Flash), fixed as the reading wrote them; notes N-1 to N-10 taken in. Each change is marked *[amendment
    34, reading]*. The Architect's notes, with what was checked in the code at
    file and line, are `architect-notes-a34.md`, kept outside the repository with the session's other notes. Where it
    corrects a line above or below, that line is marked *[amendment 34]*.
    - **What a speech note is today** (read in this working copy, base `eb873f8`). The speech writer publishes
      `speech_guide_version: 5` (`DEC-075`). Its header holds `kind: media`, `speech_timeline_version: 1`, `sha256` (the
      recording's digest: the content ID), `media_kind`, `audio_stream` *[amendment 34, reading]*, `duration_ms`, `transcript_sha256`, `timeline_sha256`; the catalog
      (`doc_type`, `topic`, `summary`, `tags`, `people`, `organizations`, `places`, `enriched_by`, `summary_method`), whose
      `doc_type` the type request decides since the pipeline's `T-087` (`meeting_notes` for a grounded record of one
      call); and the header items `summary_points`, `topics`, `facts` (identity `title`, `author`, `date`, `period`,
      `party` with `role`; `event`, `quantity`, `requirement`, `target`), `outcomes` (`agreement`, `proposal`, `goal`,
      `action`, `open_question`, with `actor`, `due` and the other qualifiers) and `dates`, each item anchored
      `speech-sA..speech-sB`. It has no typed `mentions` (`DEC-346`'s core is the Harness format's). The body holds the
      guide region (topic titles with timecodes), `## Time Contents`, `## Transcript` (one row per recognized passage,
      `- <a id="speech-sN"></a>[H:MM:SS.mmm](#speech-sN) TEXT`, punctuation written as numeric entities) and an appendix
      with the timeline (`sN start_ms end_ms byte_start byte_end`), the spans and the guide records. Recognition gives
      **no speaker labels**. The **transcript** is the rows' decoded texts joined with `\n`: its SHA-256 is
      `transcript_sha256`, and the timeline's byte ranges index it. The pipeline's offline reader
      `scenarios/speech_note_reader.py` verifies all of this and returns `transcript`, `segments`, `timeline`, `spans`
      (row, start and end within the row's bytes) and `rows` with their `evidence`.
    - **The reader.** `note.read_note_bytes` sends a note whose header (the bytes before the first `\n---\n`) holds the
      key `speech_timeline_version` to the pipeline's speech reader, loaded by its path with
      `load_reader(format_name="speech")` (`speech_note_reader.py`, with `literal_rule.py` beside it), as the compact
      reader is loaded, and copied nowhere. Every other note is read as today (the Harness branch, then the compact
      reader). Only guide version 5 is read; a speech note of guide version 1, 2 or 3, a base note with no guide, and a
      note the speech reader refuses end `skipped` `reader_not_supported`, as today. *Choice (the decisions are silent):*
      the earlier versions keep their seeds in guide rows of another grammar, and `DEC-075` moves an earlier note by
      `again`, so one more branch would serve no new note.
    - **Eligible text, units and quotes.** The eligible text of a speech note is its **transcript, whole, as one run**:
      no header byte, guide line, Time Contents, row label, timecode, anchor or entity form is sent or searched, so
      `eligible_sha256` equals the header's `transcript_sha256` (a check any reader can make). The bytes that byte
      ranges index are the transcript's. The units are the transcript's rows: row `n` is the unit `segment:<n>`, its
      range `[byte_start, byte_end)` from timeline row `s<n>`, its anchor `speech-s<n>`. Step 10 is unchanged: exact,
      then with whitespace collapsed, inside the one run, so a quote may run across two rows (the `\n` between them
      reads as a space), and its unit is the row holding its start; a quote that carries a timecode or an entity form
      is not found. An assertion's source is content, note epoch, unit `segment:<n>` and the byte range in the
      transcript, so a reader finds the moment in the recording on timeline row `s<n>`. In code `quotes.find`, and the
      seed passages of `note._passage` and `note._literal_passage`, take the unit's label from the unit's `unit` when
      the reader gives one, else `fragment:<id>` as today. **A `byte_range` now means two things** *[amendment 34, reading]*: for a
      `fragment:` unit it is in the unmarked body, for a `segment:` unit in the transcript; only the unit's prefix
      tells them apart. No graph code cuts note bytes by it (it is validated in form and copied), but whoever cites
      from it (the citation path, a Lake reader) branches on the prefix, and the module's `AGENTS.md` says so.
    - **The seeds.** The speech reader's result is mapped to the shape `build_seeds` reads, and `build_seeds` and
      `render_seeds` are unchanged: each row a guide entry (`id`, `kind`, `fields` = the item's values, `evidence`),
      each span a passage ~~of its row (`fragment` = the row number~~ (`fragment` = the span's `segment`, the transcript
      row *[amendment 34, reading]*; `start` and `end` within that row, `text` its bytes).
      So a speech note gives `doc_type`; the catalog's `people` and `organizations`; the identity `title`, `date` and
      `party` with `role`, each with its passage in the transcript; event and requirement dates; and the outcomes with
      `kind`, `statement`, `actor` and `due`. `places`, `topics`, `summary_points` and `summary` are not read, as for a
      text note.
    - **Size.** `MAX_ELIGIBLE_CHARS` (48,000) holds for the transcript unchanged: about fifty minutes of Russian speech
      at some 900 characters a minute (an estimate, not measured). A longer recording ends `not_done` `note_too_long`,
      as a long text does; windows come later for both (`DEC-320`'s option a; open question 16).
    - **Consent: the transcript goes only where the models file allows it.** The note's material (`text`, or
      `transcripts` for a speech note) goes to amendment 27's one call: `extract_graph_allows(job, digest, environ,
      material, also)`, which judges `transcripts` by `Policy.transcript_consent` (a local provider gets no free pass,
      amendment 30). Nothing of the judgement is re-implemented in the graph; `model_config.py` does not change. Where
      and when it is asked is amendment 27's (after the shortcut, before the first request; single, staged and
      backfill runs; a checking run with `--answer-file` asks it and applies the answer).
      - **Yes:** the note run goes on as a text note's does.
      - **No** (`{"allowed": false}`): the note run ends **`skipped` `transcripts_not_allowed`**, with no request, no
        injected answer used, no draft and no Lake write; the log holds `EGRESS_REFUSED material=transcripts
        reason=egress_not_allowed`, then `NOTE_RUN_SKIPPED reason=transcripts_not_allowed`; the command goes on and its
        exit status counts the note as skipped (0 when nothing else failed). *Choice:* `skipped`, not `not_done`. A
        missing transcript consent is a standing choice of whoever keeps the models file, per recipient (`DEC-343`:
        the consent "covers this instance and this recipient"), not a failure to retry: exit 7 would mark every command
        of an instance that holds recordings without that consent as failed, and every press of amendment 32's button
        with it. Enrich treats a refused egress the same way (skipped, not retried, no request). A skipped run is not a
        `done` run, so the shortcut never holds it: once the file consents, the next `process` reads and sends the note,
        and nothing is lost. A reason of its own keeps the table unambiguous, since `egress_not_allowed` stays
        `not_done` for text (amendment 27, unchanged).
      - **Refused** (`{"refused": REASON}`) and **step 1's refusals**: the run ends `not_done` with that reason, as for
        text.
      - **Fail closed.** A speech note's run never passes this point without an allowed `transcripts` answer: ~~where the
        question is not asked (no job set up, no source), the run ends `skipped` `transcripts_not_allowed` before any
        request or injected answer, unless step 1 refused, which ends it as above.~~ in a run that has read a speech
        note and does not ask the question (no job set up, no source), the run ends `skipped` `transcripts_not_allowed`
        before any request or injected answer, unless step 1 refused, which ends it as above. A backfill with no source
        ends `not_done` `model_not_configured` before it reads the note, as today (`inbox/backfill.py`), so it never
        reaches this point *[amendment 34, reading]*.
      - The deployed instance has the consent in words (`DEC-343`, "Recordings, 2026-12-04"); its models file names
        `transcripts` in ~~the extraction rule~~ an egress rule that matches the `extract_graph` job's provider, layer and
        model (rules match by provider, layer, material and model, not by job) *[amendment 34, reading]* (with `models` and `recorded`, as
        the owner's layer requires) by whoever
        keeps that file, on that recorded word. Until it does, his recordings end `skipped`. Code does not check who
        wrote the rule.
    - **Other notes' material.** The store gains the step `0005_run_material`: `run_runs.material` (`text`,
      `transcripts`; empty reads as `text`), set once step 3 has read the note, for every note read.
      `egress.other_sources` returns `(digest, material)` pairs, a source being `transcripts` when any run of it was, and the
      one call judges each by its own material (the pair form `extract_graph_allows` already accepts). A store of text
      sources only makes the same call as today.
    - **What the request carries of other notes.** Amendment 27 filters the blocks only under `scope: listed`, because
      under `all` every other text source was allowed. With transcripts in the store that no longer holds: a text note
      under a `text` rule with `sources = "all"` is answered `all` while a speech source may be judged not allowed. So
      `Allowance` filters the blocks (the candidate block, the links pass's lists, the backfill's `known`, the inbox's
      `pending` and `do_not_propose`, the second look's names) when the scope is `listed` **or any source in `also` is
      judged not allowed**, and `BLOCKS_FILTERED` logs the scope as answered. The second look's passages are judged in
      either scope already (amendment 28, revision 2), so a passage from a transcript is shown only under
      `transcript_consent`. When every source is judged allowed nothing is filtered, as before, so no text note's
      request changes.
    - **The recorded call** (`DEC-327`). A speech note whose header says `doc_type: meeting_notes` records one meeting
      as a text note does: step 6, `M-REC` with the identity date and parties (their passages in the transcript), one
      Meeting with a `records` link from the content, the note's objects `mentioned_in` it (AC-10). Any other type
      gives no meeting, and the objects attach to the content: a voice message gives none. The graph never infers a
      meeting from the transcript or from the file being a recording; the type is the header's (`DEC-327`). A recorded
      call typed otherwise is the pipeline's typing (its `SPEC-071` measured the type of a speech call to vary from one
      description to the next): described again (`again`), its new note is read by a new run (a new note content ID,
      so the shortcut does not hold), and the meeting comes then. A voice message typed `meeting_notes` gets a meeting:
      the graph follows the header, and the case is reported to the pipeline's session as a typing defect.
    - **Staged runs, the fill and the backfill.** The staged passes read the note as step 3 gives it: the eligible
      block is the transcript, and instances keep the unit `segment:<n>` and the anchor `speech-s<n>` (SPEC-074 has a
      sentence marked for it). The backfill reads through the same function and asks the same question with the
      note's material (`skipped` `transcripts_not_allowed` on a no). The fill makes no call and is unchanged.
    - **Versions.** The extractor versions **stay `2.10` and `3.10`**, the draft's version 2, every prompt and its
      digest (the second look's included). A version moves when a kept draft of the same note would differ
      (amendment 31's rule). No text note's draft, request or decision changes: its reading, seeds, eligible text and
      blocks are as before, and its `also` call is the same; amendment 29's pin of the rendered registry blocks is
      unchanged. A speech note never had a `done` run (step 3 skipped every one), so no shortcut can hold an outcome
      from before. So the recorded extraction answers of a29f1, a29f2, a29f3 and a29t2 stay valid answers, and AC-26's
      replays stand; AC-27 (iii) replays one to show it. The store's schema version rises by the new step, and an
      older build refuses the newer store (SPEC-070).
    - **The log.** `NOTE_READ` gains `material` (`text`, `transcripts`); `EGRESS_DECIDED` and `EGRESS_REFUSED` gain
      `material` (the note's); `NOTE_RUN_SKIPPED` and `NOTE_RUN_FINISHED` take the reason `transcripts_not_allowed`;
      `BLOCKS_FILTERED` logs `scope` as answered (`all` or `listed`). No event holds transcript text, a timecode or a
      name. The server's relay (amendment 32) drops a line with a key it does not list, so `material` joins the code
      keys of `GraphRun.ts` in the same change, and the module's test that keeps the two in step covers it.
    - **The invented recordings.** One scenario script, `apps/graph/scenarios/speech_persona.py`, holds two invented
      scripts of the persona Dauren Alzhanov (Даурен Альжанов), in Russian, as the persona's material is. No real
      voice, person or fact.
      - **The call** (eight to ten lines): Даурен Альжанов, Ильяс Галиев (known from the persona's text notes) and
        Тимур Касенов (new) on the Qadam AI round, on a stated date; an agreement (the investors' demo moves to a
        stated day), a task (Тимур Касенов sends the updated financial model by Friday) and a second task (Ильяс
        prepares the investors' questions by Wednesday). Each full name is said once.
      - **The voice message** (four lines): Даурен Альжанов to Алия Нурланова (known): the review of stream 5's
        homework on Thursday, a task (she lists the works to review by Wednesday) and his promise (he sends the
        recordings of the last two classes).
      - `notes DIR` writes speech notes of guide version 5 directly, from the scripts, invented timings and header
        items written in the script (doc_type, people, organizations, identity date and parties, outcomes with actor
        and due, the derived `dates`): `call.md` (`meeting_notes`), `call-as-note.md` (the same transcript typed
        `note`, another invented source digest), `voice.md` (`note`), `call-base.md` (no guide) and `long.md` (a
        transcript over 48,000 characters). The script loads the pipeline's `speech_note_reader.py` by path and writes
        no note that it refuses (its `check_items` included). These are the injected tests' fixtures; the tests load
        the script by path. Beside them the tests read, by path, the pipeline's own invented earlier-version notes
        `tests/fixtures/speech_v2/brief_typed.md` and `speech_v3/brief_typed.md`, which its reader reads (verdict
        `read`, guide versions 2 and 3), so only the graph's version check stops them; and its writer-made
        `speech_v5/brief_typed.md` as a version-5 note from the writer itself *[amendment 34, reading]*.
      - `audio DIR` renders the two scripts to `call.wav` and `voice.wav` with macOS speech synthesis (the Russian
        voice) and ffmpeg, through `speak` and `assemble` of the pipeline's `speech_fixtures_v2.py`, loaded by path
        with the pipeline's `scenarios/` folder put on `sys.path` while it loads (it imports `semantic_text_fixtures`),
        as `note.load_reader` does *[amendment 34, reading]*, and writes beside each a JSON of its lines, their times and the recording's SHA-256, with the expectations of
        AC-27 (ii). The live check puts these in the stand's watched folder, so the stand's own pipeline makes the
        notes.
      - After writing, the script's output is searched for real addresses by the forbidden-strings check (the list kept outside the repository), as the
        project requires for generated data.
    - **Cost.** The injected tests call nothing. The live check (AC-27 (ii), (iii)), on Flash through OpenRouter at the
      rates amendment 33 used (about $0.05 a million input and $0.48 a million output tokens): the persona replay about
      $0.002 ~~(AC-26's d1 measured $0.00197)~~ (AC-26 estimates about $0.0021 for x1; its acceptance report, kept with
      the measurement's records, gives $0.001969 metered for d1) *[amendment 34, reading]*; ~~describing the two recordings about $0.005,
      plus at most $0.005 for two more descriptions of the call~~ a description of one short recording about $0.002 on
      Flash (some 10,000 tokens in and 3,000 out), at most three Flash descriptions per recording, so at most about
      $0.012; a description on Terra through OpenRouter, the fallback of AC-27 (ii) 1, about $0.025 (at about $1 a
      million input and $5 a million output tokens, amendment 26's list price), at most one per recording, so at most
      $0.05 *[amendment 34, reading]*; the staged runs of the two notes with the second look about $0.01. About $0.02 in all when Flash
      describes both; at most about $0.075 when both need Terra. The stop is ~~at $0.06~~ at **$0.08**, raised by $0.02
      for the Terra fallback *[amendment 34, reading]*.
    - **Known limits.**
      - **No speaker.** A transcript does not say who speaks, so an actor comes only from the words ("Тимур пришлёт");
        "I" in a call is no one in particular.
      - **Recognition.** A name recognized wrong is a wrong form: a new object, or an alias; the quote is still the
        transcript's literal text.
      - **Long recordings** end `note_too_long` (above).
      - **A call typed otherwise** gets no meeting until described again, and the objects of its earlier note stay
        attached to the content; nothing moves them under the later meeting.
    - **What must keep working.** Amendments 1 to 33 as amended, and AC-1 to AC-26 with their outcomes, except AC-19's
      speech case (now `skipped` `transcripts_not_allowed` with `EGRESS_REFUSED material=transcripts`, below); AC-2's
      "compact note" reads "compact or speech note". Every text note's request byte for byte, and `DEC-333`'s bar.
    - AC-27 checks it.

35. **A task has a definite doer, the source is named by its file, and Concept waits** *[amendment 35]* **Status: ready** (2026-12-10:
    read once by a Verifier, then confirmed on its corrected lines by the same Verifier; draft before) (2026-12-10; product decision `DEC-384`, the owner's: a new Concept type, a narrower Task, and the
    Content object named by its file). Where it corrects a line above or below, that line is marked *[amendment 35]*. Read
    once by a Verifier on 2026-12-10 (`REVIEW.md`, kept outside the repository with the session's notes): not ready, with
    two blocking points, B-1 (step 13's and AC-10's lines on the content's name) and B-2 (AC-28 proved only that false
    tasks go), fixed as the reading wrote them; notes N-1 to N-4 and N-7 to N-8 taken in, N-5 and N-6 left open (open
    questions 20 and 21). Each change is marked *[amendment 35, reading]*.
    - **What was found** (in this working copy, base `e5d55e3`). On one philosophical text, 22 of 32 objects were "tasks" made
      of the text's calls to every reader: Task's definition (`registry_view.DEFINITIONS["task"]`, amendment 29) counts an
      action somebody "was asked" to do, and a call to all readers reads as such a request. The batch declares the content's
      object with `"name": facts.content_id` (`extraction/batch.py`), so every source node shows `sha256:…`. The type set has
      no type for an idea, a teaching or a term, so such terms went to Product.
    - **1. Concept: held.** The owner reopened Concept for research on 2026-12-10, before it was built (`DEC-384`, "Concept
      is reopened"): its **name, definition and place in the hierarchy are to be taken from the ontology** the owner's options
      memo settles, not invented here. This amendment adds no Concept code, no registry entry and no definition. When the
      owner chooses, a revision of this amendment names: the type's key, name, aliases and parent; whether it enters
      `registry/base.toml` (a new base version) or a release through the owner's inbox (SPEC-074; the inbox pack
      `registry/proposals/concept-and-publication.toml` already proposes one); its line in `DEFINITIONS`; whether
      `mentioned_in` takes it (the default: yes, as for every found object); and the extractor versions. The web Graph page
      reads types and their colours from the Lake (`apps/web/src/graphView`), so a new type needs nothing there.
    - **2. Task is narrowed.** `DEFINITIONS["task"]` becomes, exactly:
      `One action that a definite doer from the world of the notes promised, offered, was asked or agreed to do, perhaps
      with a due date: the doer, or the one asked, is a person, team or organisation the note names or identifies, or the
      owner of the notes, and a to-do that the owner of the notes sets counts as promised. It is a task whether still open
      or already done, when the note says it was promised, offered, asked or agreed; an action only reported as done is
      not a task. A call, a piece of advice or an exhortation that a text addresses to all its readers or to anyone in
      general is not a task, nor is a rule or a practice it recommends, nor an instruction between figures of a story, a
      scripture or an example that the text retells or quotes: they are not from the world of the notes. It is an object
      of its own beside any thing it concerns.` *[amendment 35, reading]* (the reading's N-1: an owner's bare to-do fits
      none of the four verbs for sure; N-2: a named teacher instructing a named disciple in a retold text passed every
      clause before) *[amendment 37]* A task's name is its action without its doer (amendment 37, item 3).
      The definition is shown on every route from this one place: the single request's registry block (`ModelView.render`),
      the staged roots pass (`stage_blocks.roots_registry`) and the Harness route's `REGISTRY.md`
      (`harness/inputs.registry_text`, which takes the roots block). No prompt repeats it: the Harness `DRAFT` paragraph
      names "task" only as a kind of candidate and the second look's example is a promise of a named person, so no prompt
      text, prompt digest or `SYSTEM_LINES` changes. The two pinned registry-block digests change, so the extractor versions
      rise: **`2.11`** (single), **`3.11`** (staged, fill and backfill) and **`3.11.5`** on the Harness route (the route part
      `.5` unchanged). Every note runs again once on its next run, under the new definition and the naming below.
      *[2026-12-11, SPEC-096 Amendment (g)]* The Harness route part becomes `.6` (`3.11.6`): a pass ended by time or money
      keeps the draft's written parts, and a pass spends at most USD 0.17. The direct versions `2.11` and `3.11` stay.
      *[2026-12-11, SPEC-096 Amendment (h)]* The route part becomes `.7` (`3.11.7`): the pass share binds on settled spend.
    - **3. The source node is named by its file** (a defect; `DEC-384` fixes it without a decision of its own).
      - **The name.** The content's object is named by, in this order: the file's name as the app shows it; else the note's
        title (the header's `title` row, the `Title` seed); else the content ID, as before. `process` reads the file's name
        from the same `get_object` that gives the file's `modifiedAt` (`source.file_of`, now `(file ID, modifiedAt, name)`),
        so no Lake call is added; `process_note` takes it as `file_name` and `NoteFacts` carries it. A content no file holds
        has no file name. A name is cut to 1,000 characters. Bytes held by several files take the name of the file with the
        smallest file ID, the file `file_of` already chooses for `modifiedAt` *[amendment 35, reading]*.
      - **The content ID stays findable** as an alias of the object (the module's pattern for another name of one object),
        whenever the name is not the content ID itself. Every assertion's source still names the content ID, as before.
      - **An object named by its ID before.** A full note run (not a fill or a backfill) whose content's object already has
        a Lake ID declares it by `lake_id` with `name` (the name above), `rename_from` (the content ID) and the content ID as
        its alias. SPEC-070's entry renames the object with the Lake's `rename` write only while its Lake name is exactly the
        content ID, then adds the alias. A name the object was given since, in the app or by an earlier run, is never
        overwritten, and no alias is removed. So an existing source node takes its file's name on its note's next run (which
        the version rise brings) and keeps it. *Choice:* this extends SPEC-070's claim format by two fields on a `lake_id`
        declaration, both or neither (one alone is refused `bad_shape`); a declaration by `ref` still never renames. Product
        decision `DEC-332` writes an object's name directly; this rename touches only a name code made: the rule is that
        the object is renamed only while its Lake name is exactly its content ID *[amendment 35, reading]*.
      - **Fill and backfill** batches (`header=False`) never rename; a content they would create (none has a Lake ID yet)
        is named by its content ID, ~~by its title when they carry seeds, else by its ID~~, so that the next full run of its
        note gives it its file's name through the rename above *[amendment 35, reading]* (the reading's N-3: named by its
        title, it would never take its file's name).
      - **The Harness route** declares the content by the same batch code (its `C-NOTE` label is only a token in the passes'
        files), so it names it the same way.
      - **Log.** `OBJECT_RENAMED` (level 8, `enter`) with `lake_id` only; the `rename` write's `LAKE_WRITE` as every write
        has. No file name, title or content text enters the log. The output line gains no field.
    - **What must not change.** Every other definition, every prompt and its digest, `SYSTEM_LINES`, `STAGED_DEFINITIONS`;
      `registry/base.toml` and the registry version (`0.1`); the store's schema (no step, no column); the draft's version;
      matching, the merge guard, the second look and `VERSION_FLOOR`; `mentioned_in` and the content's `ref`
      (`content:<content ID>`), so the source node is the same object with another name; the claims of a run; the output
      line; the gold, the scorer and the models files; the server and the web app.
    - **What must keep working.** Amendments 1 to 34 as amended, AC-1 to AC-27 with their outcomes. AC-12 holds: the same
      note again commits no new Lake event, a renamed content included.
    - AC-28 checks it.
36. **Product leaves out ideas, teachings and terms; Concept is released by SPEC-074 Amendment 5** *[amendment 36]*
    **Status: ready** (2026-12-10: confirmed by a Verifier with SPEC-074 Amendment 5; draft before) (2026-12-10, product decision `DEC-384`, its section "Concept decided after the research"). The owner
    chose one Concept root with a bar checked by code, released with Publication through his inbox. The pack, the bar, the
    release, the fill, the backfill and the Concept gold are SPEC-074's, so the change is written there as its Amendment 5
    (with AC-21 to AC-24); this amendment records the one line it changes in this specification.
    - **Product.** `DEFINITIONS["product"]` (`extraction/registry_view.py`) becomes: `A product, tool, app or service that is
      made, sold or used; not an idea, teaching, principle or term that a text names or explains.` *[amendment 37]* Amendment
      37, item 1, adds ", nor a written work such as a book, article or essay". It does not name
      Concept, which a registry without the release does not have; before the release such a thing is a type proposal.
      The single block, the staged roots block and the Harness `REGISTRY.md` show it.
    - **The bar on this specification's run.** A note run holds Concept items (and items of a type under Concept) to
      SPEC-074 Amendment 5's bar right after step 10 (quotes), on the single, staged and Harness routes; an item below it is
      a `candidate` (dropped `concept_bar`), which step 11 does not match and step 12 does not write; the export (`export_v1`)
      leaves it out as it leaves out `quote_not_found`. Nothing changes while the registry has no Concept.
    - **The versions.** Amendment 35's rise (`2.11`, `3.11`, `3.11.5`) carries this line while both are committed together,
      before any run under `3.11`; otherwise this amendment raises to `2.12`, `3.12`, `3.12.5`. The block digests pinned in
      `tests/test_amendment29.py` are pinned again.
    - **What must not change.** Every other definition, the prompts and `SYSTEM_LINES`; matching, the merge guard, the
      second look; `registry/base.toml`; the store's schema and the draft's version.
    - SPEC-074's AC-21 to AC-24 check it.
37. **Product leaves out written works, an object left with no current assertion goes to the trash, a task is named by its action, and a deadline is a value with a retry that says what was wrong** *[amendment 37]*
    **Status: ready (read 2026-12-10, READING.md round 4)** (draft before; read in four rounds by one Verifier, the reading kept with the session's notes). Product decision `DEC-384`, its section "Retype and empty objects",
    records the owner's four answers of 2026-12-10. This amendment carries answer 3 (Product leaves out written works) and
    answer 2 (empty objects go to the trash). SPEC-074 Amendment 6 carries answers 1 and 4 (the retype, and links kept and
    offered as widenings). Items 3 and 4 are root fixes of two defects that amendment 35's live check found
    (`apps/graph/scenarios/task-doers-and-source-names.md`, Result and its follow-ups 1 and 2). Each line this amendment
    changes elsewhere carries *[amendment 37]*.
    - **What was found** (counts only).
      - **The deployed instance** held 1 described note, with graph objects 22 task, 5 product, 4 person and 1 meeting.
        Under amendment 35's Task, the note's next full run makes no task from the text's calls to its readers. Its complete
        batch withdraws the old tasks' assertions (SPEC-070, withdrawal), and the 22 objects stay in the Lake and on the
        Graph page with no current assertion.
      - **Task names.** On the persona notes, the follow-up A/B ran 4 runs a build. The model wrote amendment-35 tasks as a
        sentence with the doer as subject ("Даурен покажет архитектуру Hermes"); the earlier build named them by the action
        ("показать архитектуру Hermes"). The gold's aliases match the action form, so `c_show_hermes` scored 0 of 4 against
        4 of 4, and the mean of gold tasks found fell to 6.25 of 11 from 8.0, though the model made the task in every run.
        A name that holds its doer also matches worse across notes, where the same task is written another way.
      - **`schema_failed` on a deadline.** In `owner-todo.md`, the links stage's answer gave `"date_kind": "due"` twice
        (as written "tomorrow", "this week"). `date_kind` allows only "starts", "ends" and "holds at". The registry lists a
        value class "Due date" beside the `date` item, and nothing tells the model which to use. The retry's appended
        message (SPEC-074 step 9, `model.retry_hint`) named only the reason and the path (`field_type at
        items[N].date_kind`), and the model repeated the slip.
    - **1. Product leaves out written works.** `DEFINITIONS["product"]` (`extraction/registry_view.py`) becomes exactly:
      `A product, tool, app or service that is made, sold or used; not an idea, teaching, principle or term that a text
      names or explains, nor a written work such as a book, article or essay.` It names neither Concept nor Publication,
      which a registry without the release does not have; there such a thing is a type proposal. Every route shows it from
      this one place: the single block, the staged roots block and the Harness `REGISTRY.md`. SPEC-074's AC-21 reads the
      new ending.
    - **2. An object left with no current assertion goes to the trash.**
      - **When.** In SPEC-070's entry, right after step 4 (statuses and the projection) of a batch whose withdrawal ran
        ([SPEC-070](SPEC-070-assertions-and-the-projection-of-current-links-and-values.md), "Withdrawal"). The check covers each object that is the subject, or the object value, of an
        assertion this batch withdrew. Nothing else triggers it: fill and backfill batches (`complete: false`), a batch
        with a refused claim other than `object_in_trash` and `kos-graph project` never trash anything, and there is no sweep command.
      - **Which objects. All of these must hold:**
        - (a) this module made it on this Lake: a row of `asrt_refs` under this Lake's marker;
        - (b) its type is not one code makes: not `content`, `meeting_recording`, `assertion` or `system_work`
          (`CODE_OBJECT_TYPES` and `STAGED_CODE_TYPES`), so a source node is never trashed;
        - (c) it is not the owner: not the object the store records as the owner (`idx_objects.owner`);
        - (d) at least one assertion of this Lake names it, as subject or object value, and after step 4 every such
          assertion is `withdrawn`;
        - (e) it is not touched in the app, as far as the Lake's MCP lets code see (below);
        - (f) it is not in the trash already, and not in `asrt_emptied` as restored. An object a person put in the trash gets
          a row with `reason` `trashed_by_person` and no `trash` write.
      - **Touched in the app.** The MCP shows no author of a change, so code reads the object once (`get_object`) and
        takes it as touched when any of these holds:
        - its Lake name differs from the index's name for it (`idx_objects.name`, where the index has it);
        - its Lake types differ from the type the store holds;
          *[2026-12-16, [SPEC-122](SPEC-122-the-graph-reads-the-owners-type-change-back-into-its-store.md) (T-131)]* The store now reads the owner's type change from the Lake at each command's start into an owner row of the retype ledger, so an object with an owner row counts as touched too.
        - after the projection, a property holds a value other than an alias or the partner side of an assertion's Subject
          or Object, that is, a link, value or text no withdrawn assertion of this module accounts for;
        - it has an alias the index does not hold for it (where the index has it).
        - an entry noted a person's work on a value or a link of a fact that names it (`asrt_status_changes`, `set_by_hand` or
          `removed_by_hand`).

        A touch that leaves none of these traces, such as only looking at the object, cannot be seen (open question 22).
      - **What code does.**
        - One `trash` write (the app's tool, unchanged), one row of `asrt_emptied`, and `OBJECT_TRASHED`.
        - `asrt_emptied` is new and append-only, added by a store step. Its columns are `lake_marker`, `lake_id`, `run`,
          `batch_id`, `file`, `content_id`, `assertions` (how many were withdrawn), `reason` (`no_current_assertion`, `trashed_by_person`),
          `held_at` and `released_at` (the hold above; null otherwise), `trashed_at` (null while held), and the restore
          fields `restored_at`, `restored_by` (`command`, `claim` or `app`),
          `restored_who` and `restored_basis` (the `--by` and `--basis` of a command; null otherwise), `restore_run`, and
          `restore_content_id` (the content of a restoring claim). The restore fields are set once *[amendment 37,
          reading S-1]*.
        - **`history`.** `history --json` gains `trash_changes: [{trashed_at, run, content_id, reason, assertions,
          restored_at, restored_by, restored_who, restored_basis, restore_run, restore_content_id}]` from
          `asrt_emptied`, so `history` alone tells when and why an object left the Lake and came back *[amendment 37,
          reading S-1]*.
        - **A hold against a poor run** *[amendment 37, reading S-8; changed after round 2 of the reading by `DEC-384`,
          section "Person matching guards (2026-12-10, third round)", answer 2]*. The hold fires only when both of these
          hold:
          - the same build: the batch's run has the same `extractor_version` and `prompt_digest` (`run_runs`, reached
            through `asrt_batches.run_id`) as the run of the file's previous complete batch. A batch with no run row,
            such as a claims file entered by `kos-graph enter`, never holds;
          - a large drop: the batch would trash more than half of the objects it supported, or more than 20 objects.
            `supported` is the objects that the file's current assertions named before the batch, together with the
            file's held objects.

          A new extractor version or a new prompt (this release among them) trashes freely: there a large drop is the
          new definitions working. When the hold fires:
          - it trashes nothing and logs `EMPTY_HELD` with `would` (the count) and `supported`;
          - each held object gets a row of `asrt_emptied` with `held_at` set and `trashed_at` null;
          - the next complete batch of the file judges every held row of the file again by (a) to (f), as if this batch
            had withdrawn them. A held object that the batch claims again has its row closed with `released_at` and
            `released_by: claim`. One that still meets the conditions is trashed (the row gains `trashed_at`), unless
            the hold fires again;
          - `emptied list` shows held rows with `held_at`.

          The hold is a default the owner accepted in that answer.
        - An object that meets (d) but not (b), (c) or (e) is kept, and logged `EMPTY_KEPT` with `reason` `made_by_code`,
          `owner` or `touched`.
        - The withdrawn assertions stay as they are, with their sources, and `history` reads them.
      - **Restore from the trash.** Three ways:
        - (1) `kos-graph emptied restore --data D --mcp URL --test-lake --object LAKE_ID --by WHO --basis TEXT`: the
          guard, then one `restore` write. It sets `restored_at` and `restored_by: command` and logs
          `OBJECT_RESTORED reason=command`. Its refusals exit 6 and write nothing: `by_missing`, `basis_missing`,
          `object_unknown` (no row) and `not_trashed`.
        - (2) The owner restores it in the app. Code finds the object not in the trash on its next read of it, or at
          `emptied list --mcp URL`, and sets `restored_by: app` (`OBJECT_RESTORED reason=app`).
        - (3) A claim. A batch whose declaration or claim names an object that `asrt_emptied` holds as trashed and not
          restored restores it first, in step 1 (identity): one `restore` write, `restored_by: claim`, `OBJECT_RESTORED
          reason=claimed`. So the claims are not refused `object_not_found`, and the object keeps its ID. A row `trashed_by_person` is not restored by a claim. For this reason
          the matching index keeps a trashed object.

        An object restored by any of the three ways is never trashed by code again.
      - **The list.** `kos-graph emptied list --data D [--json] [--mcp URL]` prints the rows of `asrt_emptied`, with the
        object's name from the index where it has one. It is the owner's command output, never the log. With `--mcp` it
        also reads each trashed object's state and records restores made in the app.
      - **The run summary.**
        - `enter`'s output line and summary gain `objects_trashed`, `objects_restored` and `empty_kept`.
        - `NOTE_RUN_FINISHED` and `process`'s output line gain `trashed` (0 when none).
        - The Library page relays the output line as today and shows no new field (the app is not changed).
      - **The log.** `OBJECT_TRASHED` (8, `enter`): `lake_id`, `assertions`. `EMPTY_KEPT` (6, `enter`): `lake_id`,
        `reason`. `EMPTY_HELD` (9, `enter`): `would`, `supported` *[amendment 37, reading S-8]*. `OBJECT_RESTORED` (8):
        `lake_id`, `reason` (`command`, `claimed`, `app`). No name or text.
      - **The order in step 1** *[amendment 37, reading S-2]*. For one declaration: the restore first (this item), then
        a retype (SPEC-074 Amendment 6), then amendment 35's guarded rename, then the aliases.
      - **With SPEC-074 Amendment 6.** A retyped object is like any other: its membership assertion is one of its
        assertions.
    - **3. A task is named by its action, without its doer.**
      - **The rule.** In the "Names." paragraph shared by the single prompt and the staged roots prompt (the Harness
        route takes it as `passes.NAMES`), one sentence is added after its first sentence:

        `A task is named by its action, in the note's own language and words, as an infinitive or a verbal noun ("показать
        архитектуру Hermes", "send the venue contract to Mira"), without its doer and without the words of the promise or
        request; the doer is given only as an assigned_to link.`

        The prompt decides the name.
      - **Code warns and never rewrites a name.** Rewriting would remove words by morphology code cannot judge, and could
        leave a name the note does not hold. After the links stage (or the single answer's links), code checks each Task
        item with an `assigned_to` link. Its name holds the doer when a word of the name, by the keys of
        `extraction/normalize.py` (normalised, Latin or stem key), equals a word of a strong form of the link's endpoint
        (the endpoint item's name and aliases, or the known object's strong forms, the owner's included). The run logs
        `TASK_NAME_HAS_DOER` (6, `match`) once, with `count`, when the count is above 0. `NOTE_RUN_FINISHED` gains
        `task_names_with_doer`. The draft item gains `name_has_doer: true`. The name is written as given.
      - **The gold.** The gold's aliases stay as they are: the fix brings the names back to the action form they
        describe.
    - **4. A deadline is a Due date value, and a retry says what was wrong.**
      - **(a) The prompt.** Every `date` line gains one sentence:
        - in the single prompt, the staged links prompt and the Harness `DATE_LINE`: `A deadline, the date by which a
          task is to be done ("до 14-го", "tomorrow" in a to-do), is never a date item: give it as a value item of class
          Due date.`
        - in the backfill prompt and the Harness `BACKFILL_DATE_LINE`, which show no value classes: `A deadline, the
          date by which a task is to be done, is never a date item: leave it out.`
      - **(b) The retry.** It carries the rejection. Checked first: the staged and backfill passes on the direct route
        already append one user message on a retry (SPEC-074 step 9, `model.retry_hint`), with the reason and the JSON
        path only. The Harness route's review passes get `REMARKS.json`, one row an item with `reason` and `as_written`,
        the value as sent. Both are reused:
        - `AnswerRejected` (`extraction/draft.py`) gains `given` and `allowed`. `given` is the refused field's value as
          sent, at most 80 characters, cut with no mark. `allowed` is the field's closed list of values, for a field
          that has one: `date_kind`, `kind`, `level`, a State member, a value class or a link type; it is empty otherwise.
        - `retry_hint` becomes: `Your previous answer was refused: {reason} at {where}` + ` (you gave "{given}"; allowed:
          "{a}", "{b}", ...)` when `allowed` is not empty, or ` (you gave "{given}")` when only `given` is known, + `.
          Write the whole JSON object again and follow the rules above.`
        - On the Harness route, a remark row of reason `field_type`, `unknown_member`, `unknown_class` or
          `unknown_type` gains `field`, the last key of the refused path (such as `date_kind`), and `allowed`, the same
          list *[amendment 37, reading S-5]*. A row's `as_written` is the whole item as sent (at most 2,048
          characters), not one field. `REVIEW_FILES`'s sentence on `REMARKS.json` gains: `A row may carry "field", the
          refused field, and "allowed", the values that field takes.`
        - **`allowed`** is the values that the pass's own request shows for that field, not the whole registry: a
          staged pass hides subtypes. It is cut to 40 values on both routes *[amendment 37, reading S-5]*.
        - The single route keeps SPEC-069's retry, the same request sent again, unchanged. It is not a production route:
          staged is the default and Harness the instance's route *[amendment 37, reading N-8]*.
        - The log is unchanged. `ANSWER_REJECTED` carries `reason` and never `given` or `allowed`, which may hold words
          of the note.
    - **The versions.** Items 1, 3 and 4(a) change the registry blocks and the prompts, and 4(b) the retry's message. They
      ride amendment 35's rise (`2.11`, `3.11`, `3.11.5`) on the same condition as SPEC-074 Amendments 5 and 6: committed
      together before any run under `3.11` on a kept store. Otherwise they raise to `2.12`, `3.12` and `3.12.5`.
      *[amendment 37, reading S-9]* The rule is mechanical:
      - amendments 35 to 38 and SPEC-074 Amendments 5 and 6 go into one commit;
      - or, before any of them is committed alone, the Implementer reads `run_runs.extractor_version` of every kept store
        (the stands' and the deployed instance's), and raises to `3.12` if any holds a `3.11*` value. The
      prompt and block digests pinned in `tests/test_amendment29.py` and the Harness pins are pinned again. The draft's
      version stays: `name_has_doer` is one more optional field. Item 2 changes no prompt and no draft.
    - **SPEC-070 lines this changes** (the orchestrator marks them):
      - entry step 4, which gains the empty-object check;
      - step 1, which gains the restore by a claim;
      - the store's tables (`asrt_emptied`);
      - the output line (`objects_trashed`, `objects_restored`, `empty_kept`);
      - the events table (`OBJECT_TRASHED`, `EMPTY_KEPT`, `OBJECT_RESTORED`).
    - **A stated departure.** Amendment 35 and SPEC-074's scope left SPEC-070's withdrawal code untouched. This amendment
      adds a step after it.
      - *Purpose:* the owner's answer 2. An object no current claim supports is noise on the Graph page and in matching.
      - *Way back:* `emptied restore` for every row, and the app's own restore.
      - Withdrawal, statuses and the projection are not changed.
    - **What must not change.**
      - every other definition;
      - matching, the merge guard, the second look and `VERSION_FLOOR`;
      - the assertions and their statuses;
      - a Content object and the meeting of a recorded call while its content records it;
      - `registry/base.toml` (`0.1`);
      - the gold and the scorer;
      - the server and the web app.
    - **What must keep working.** Amendments 1 to 36 as amended, and AC-1 to AC-28 with their outcomes. AC-12 holds: the
      same note again commits no Lake event and trashes nothing.
    - AC-29, AC-30 and AC-31 check it.
38. **A person named by a given name alone joins the one known person whose full name holds it, and never when two people could share it** *[amendment 38]*
    **Status: ready (read 2026-12-10, READING.md round 4)** (draft before; read in four rounds by one Verifier, the reading kept with the session's notes). Product decision `DEC-384`, section "Retype details and
    duplicate persons (2026-12-10, later)", answer 4: fix the person matching now, with a safe rule for a short name beside
    a full name in the same store and a guard against merging two different people.
    - **What was found** (invented data; the evidence kept outside the repository, the scored exports, and
      `apps/graph/scenarios/task-doers-and-source-names.md`, Result).
      - Both builds make about one duplicate person a run on fresh notes: 4 in 6 runs of `3.11` (the persona runs and
        A1 to A3), and 4 in 4 runs of `3.10` (the control and C1 to C3).
      - Every duplicate is a one-word given name beside a full name of the same person, and the order runs both ways.
        - "Алия" was made after "Алия Нурланова".
        - "Айгерим Жумабаева", "Санжар Темиров" and "Марат Оспанов" were made after "Айгерим", "Санжар" and "Марат".
        - The owner was made again as "Даурен", beside "Даурен Альжанов", when the setup did not record "Даурен" as
          his alias.
      - No run merged two different people by a given name.
    - **Why the layers of `DEC-322` miss it** (in this code):
      - **The rule layer** hits only when a name's key equals a whole stored form (`rule_hits`, `strong_hits`). A given
        name alone is a part of a form, never a form, so code finds no hit in either order.
      - **The stem rule** (`normalize.stem_match`) needs `s >= min(k, 2)` shared stems. One given name shares one stem of
        a two-word form, so it never meets a full name. That is also why the owner's guard (`OwnerGuard.meets`) does not
        admit "Даурен" for "Даурен Альжанов".
      - **What is left is the model's pick**, and it is unreliable here:
        - for "Алия" the model answered `"match": "new"` although the block offered "Алия Нурланова", and code keeps a
          `new` that the block offered;
        - for "Айгерим Жумабаева" it picked "Айгерим", but amendment 33's weak-form rule found the bare one-word form
          weak (`form_weak`, not anchored in a fuller form of its object), and the second look answered "not same". The
          item became `unsure`, with a `possibly_same_as`.
        - The same path gave "same" for Марат and Санжар in the same run.

      So the outcome depends on the model's run-to-run variation, and `DEC-322`'s "when unsure, a new object" makes the
      duplicate.
    - **The rule: a given-name hit** *[amendment 38; revised after round 2 of the reading, with `DEC-384` section "Person
      matching guards (2026-12-10, third round)"]*. Code finds it for an object item of type `person` only, against known
      objects of type `person` only, and never against the owner. Item name N and a known person K form a *given-name
      pair* when one of the two is one word (the short form S) and the other is a strong form F of two to four words,
      and all of these hold:
      - (a) **The given name, as the model names it, by its key only** *[revised after round 3 of the reading R3-B1]*.
        - **N = S, K holds F.** S equals K's stored given name (`idx_objects.given_key`, below) by the normalised or
          the Latin key.
        - **N = F, K is the bare S.** The item's own `given` and K's stored given name both equal S by those keys.
        - **No stored given name, no pair.** A known person with no `given_key` forms no pair, on the safe side.
        - **Never the stem key.** So "Aliya" meets "Алия", but neither an inflected "Алию" nor "Александра" against
          "Александр Петров" does: the stem key drops a final "а" and would join a woman's given name to a man's. An
          inflected mention is decided as today.
        - **Two scripts.** A pair in two scripts passes only through amendment 25's script guard
          (`scriptguard.passes`).
        - **Word order is not used.** Nothing takes F's first word for the given name. "Сапарова Алия" stored with the
          given name "Алия" never pairs with a bare "Сапарова".
      - **A bare surname never joins** (`DEC-384`, third round, answer 3). S must equal a stored given name, and a
        surname never is one. A bare surname stays a separate candidate for the model. The `surname` refusal stays as a
        backstop: a word that is the last word of a strong form of any known person, and is not that person's given
        name, is never S.
      - **Where the given name comes from** *[after round 3 of the reading R3-B1]*.
        - **The item.** A `person` object item may carry an optional `given`: the word of its name that is the given
          name, exactly as written in the name. The object line of the single prompt (`PROMPT`), the staged roots
          prompt (`ROOTS_PROMPT`) and the Harness `OBJECT_LINE` gain one sentence:
          `For a person, give "given": the word of the name that is the given (first) name, whatever the word order.`
          The backfill makes no persons, and its prompt is unchanged.
        - **The schema.** `draft.OPTIONAL["object"]` takes `given`, as it takes `candidate`. The draft's version stays,
          as it did for `name_has_doer`.
        - **Code's check.** `given` is kept only when it equals one word of the item's name by the normalised key.
          Otherwise it is dropped, the draft item records `given_invalid`, the Harness review passes get a remark, and
          the item forms no given-name pair. `given` on an item of another type is dropped the same way.
        - **The store.** The index keeps the given name of each person in one nullable column,
          `idx_objects.given_key` (the normalised key). It is added by `ALTER TABLE ... ADD COLUMN` in the store step
          that amendment 37 brings. It is set from the item that creates or enriches the object, when it is null. A
          later item with another `given` does not change it, and its draft item records `given_differs`.
          *[2026-12-10, the reader's round 4, by the orchestrator's brief]* Changed: a later item with another `given`
          sets `given_key` back to null for good (`idx_objects.given_differs`), so the person forms no given-name pair from
          then on; the first value is not kept. The draft item records `given_differs`, and the run logs `GIVEN_DIFFERS`.
          This replaces the sentence above and the last sentence of AC-32 (xix).
        - **Existing objects.** The instance's persons get their given name at the press under `3.11`. The fresh
          persona runs have it from their first run.
      - (b) **One full name in the store.** Among the known persons, the trashed ones included, exactly one has a strong
        form of two or more words that holds the word, **in any position**. A second person whose full name holds it as
        a first, last or middle word refuses the pair (`second_full_name_in_store`). Every other person whose forms hold
        the word holds it only as the bare one-word form S. At most one such bare object exists, and the pair names it
        (else `bare_forms`).
      - (c) **One full name in the note.** The note's answer gives no other person item whose name holds the word beside
        another word. In the note's eligible text, wherever the word stands next to a capitalised word of two or more
        letters, **after it or before it**, separated by one space, that word is F's other word by key. Any other
        capitalised word there counts as a second full name and refuses the pair (`second_full_name_in_note`).
        *[2026-12-10, amendment 39, R5-N3]* The scan reads amendment 39's plain view of the eligible text, with marks
        removed and hard boundaries kept, so a bold `**Алия** Сапарова` counts. One
        exception: a word before the given name that begins its sentence ("Вчера Алия написала") does not count when
        the note also uses that word in lower case elsewhere. A sentence-initial word the note never writes in lower
        case counts, on the safe side. There are no word lists.
      - (d) **The quote.** The item's quote holds N, as every enrichment needs (amendment 29's grounding applies).
      - *[amendment 38, after round 2 of the reading R2-S1]* **No check of an earlier split.** The module has no signal
        today that the owner split two persons. No command or inbox kind rejects a `possibly_same_as`, and none
        withdraws a `same_as`. So the draft's check (e), `owner_split`, is dropped. It returns with the owner's
        hand-merge (open question 25), which will give that signal.
    - **What a given-name pair decides.** It is a strong rule hit, layer `given_name`, in `rule_hits` for persons:
      - **N = S, K holds F** ("Алия" after "Алия Нурланова"). The item enriches K by rule. S is added as K's alias.
      - **N = F, K is the bare S** ("Айгерим Жумабаева" after "Айгерим"). The item enriches K by rule, and amendment 33
        does not count K's one-word form as weak for this pair. F is added as K's alias. K's Lake name stays S: a name
        is not rewritten (`DEC-332`), and the owner may rename it in the app (open question 24).
      - **A model's pick of K for such an item** is taken by the same rule, in both directions, so the second look is
        not asked.
      - **The merge guard** (amendment 28) is not applied to a given-name pair *[after round 2 of the reading R2-N3]*.
        S is a word of K's form, not a form of it, so the guard would refuse every such pair. Conditions (a) to (d)
        stand in its place.
      - **Two or more given-name hits, or a given-name hit beside another strong hit,** decide as today: `unsure`, with
        a pair to each.
      - **The owner** *[`DEC-384`, third round, answer 1]*. The rule never applies to him. His given name joins him only
        through a recorded alias: at setup, or by the owner command on his word. His guard (`OwnerGuard`) is unchanged.
        AC-32's live setup records "Даурен" as his alias.
      - **When a condition fails,** the item is decided exactly as today. The draft item records `given_name_refused`
        with one of:
        - `no_given`: K has no stored given name, or the full item gives none;
        - `given_mismatch`: S is not the stored or given name;
        - `second_full_name_in_store`, `second_full_name_in_note`, `bare_forms` or `script`;
        - `surname`: S is the last word of a known person's form and not that person's given name.
    - **Where.** One function, `extraction/matching.given_name_hits`. It is used by `matching.decide` (single, staged and
      Harness routes) and by `inbox/fillpolicy` (the fill). The backfill never makes persons. Its counts are
      `by_given_name` and `given_name_refused` in `MATCHES_DECIDED` and `NOTE_RUN_FINISHED`.
    - **What it does not do.**
      - It does not merge objects that already exist as two. Both would hit, which makes `unsure`, as today. A merge of
        existing duplicates is a `same_as` link the owner makes (`DEC-322`).
      - It does not touch other types: "Qadam" and "Qadam AI" stay as they are.
      - It does not read nicknames or diminutives ("Алик" for "Алия").
      - It does not merge by hand and does not search for orphans or duplicates (open question 25).
    - **The versions.** *[revised after round 3 of the reading]* The `given` sentence changes three prompts. Like
      amendment 37's prompt lines, it rides the open fold (`2.11`, `3.11`, `3.11.5`) under the same commit rule, and
      the digests are pinned once for both.
    - **What must not change.**
      - The merge guard for every other case, the second look, the script guard, amendment 33 for every object that is
        not in a given-name pair, and amendment 29's shared-word rule for every other type.
      - The owner's guard for every form outside this rule.
      - `DEC-333`'s bar.
    - AC-32 checks it.
39. **A quote is found when it is the note's text without its markdown marks** *[amendment 39]*
    **Status: ready (read 2026-12-10, READING.md round 6).**
    - **What was found** (invented data; the evidence kept outside the repository, section "AC-16", and
      `live/DIAG-AC16.md`).
      - On the 17 persona notes, the direct route loses 19 to 26 quotes a run, on format 1 and on format 2 alike. The
        scorer's means are 22.7 on format 1 and 19.3 on format 2, over 3 runs each.
      - Of 26 lost quotes checked by hand, 24 are the note's text quoted without its markdown marks. Examples:
        `1. **12 ноября** — занятие 1: ...` quoted as `12 ноября — занятие 1: ...`, and `**Даурен:** Хочу ...` quoted as
        `Даурен: Хочу ...`. The marks were bold and italic marks, backticks, list numbers and bullets, `|` and `#`.
      - The other 2 are task lines the model composed. They are rightly refused.
      - The finder (`extraction/quotes.py` `_locate`) takes exact text, or text with whitespace collapsed (step 10).
    - **The rule.** Step 10 gains a third try, after the exact one and the whitespace one, each of which is unchanged:
      **marks**. The quote and each eligible run are both reduced to a *plain view*, and the quote is looked for in it.
      - **What the plain view removes.**
        - **Inline marks:** every run of `*`, every run of `~~`, every run of backticks, and a run of `_` that touches a
          word edge (it has a space, punctuation or a line edge on at least one side). So `snake_case` keeps its `_`.
        - **At the start of a line**, after leading spaces: a heading's hashes and their space (`#` to `######`), a
          list bullet and its space (`-`, `*`, `+`), a list number and its space (`1.`, `12)`), and a task box after a
          bullet (`[ ]`, `[x]`). *[amendment 39, after its reading R5-N2]* A list number has 1 to 3 digits, so a
          prose line that begins "2024. " keeps its year.
        - **Table pipes:** a `|` at the start or the end of a line is removed, and a `|` between cells counts as one
          space.
        - **Not removed:** an escaped mark (`\*`) stays as written. A link is not decoded: `[text](url)` stays as
          written, so a quote of its text alone matches only through the exact try, as today.
      - **Then whitespace.** In the plain view, every run of whitespace is one space, as in the second try.
      - **Hard boundaries** *[amendment 39, after its reading R5-B1]*. Some line breaks are hard boundaries: the marks
        try never matches across them, and they do not become a space. A line break is one when the line before it
        or after it either had a line-start mark removed (a heading, a bullet, a number, a task box) or is a table row
        (it starts or ends with `|`). So two list items, or two table rows, never read as one line, and a name the
        model assembled from two attendees is not found. The evidence's quotes are single lines, so none of the gain
        is lost.
        *[2026-12-10, after the build, round 7]* The hard boundaries bind the marks try only. A known limit follows: a list item wrapped
        over two lines is not found when its quote both needs a mark and spans the wrap
        (`- **Ербол** Касымов,` then `  агент`, quoted `Ербол Касымов, агент`). Without a mark the same wrap is found
        by the whitespace try, as before, since the `- ` lies before the quote; a heading followed by a prose line is
        found the same way. The module's `AGENTS.md` records the limit.
      - **Case** is not folded, and nothing else is changed. A composed or reworded line is still not found.
      - **Empty.** A quote whose plain view is empty is not found.
    - **The range maps back exactly.**
      - **The map.** The plain view keeps, for each of its characters, its index in the original run, as `_collapse`
        does today. The found range starts at the original index of the first matched character and ends after the
        last.
      - **The marks are included.** The range is then widened over removed characters that touch it: to the left,
        over marks directly before its start on the same line (so `**` and `1. ` before `12 ноября` are inside); to the
        right, over marks directly after its end on the same line (the closing `**`). Marks inside the range are
        already in it. So the range is exact for the reader: its bytes are the note's own text, marks included.
        *[amendment 39, after its reading R5-S2]* The widening also crosses the one space that belongs to a mark: the
        space after a line-start marker, and the space between a table pipe and its cell's text, but only when a mark
        lies beyond that space. It never crosses a line's leading indent, and never a space followed by text. So a
        table row quoted whole is the whole row, from its first `|` to its last, and an indented bullet's range starts
        at its marker.
      - **What is kept.** `quote_at_range`, the note's own text at the range, holds the marks. The byte range and the
        unit follow from it as today. A range never crosses an eligible run, and the front matter is never searched.
      - **Checks that look for a name or a date in the quote** compare against the plain view of `quote_at_range` as
        well as against the text itself; a match in either counts. These are amendment 29's grounding, the merge
        guard's quote check, amendment 38's (d) and the meeting date's `as_written` check. Before this amendment such
        an item was not found at all. *[amendment 39, after its reading]* Three limits apply:
        - ~~the plain view is read only for an item whose `quote_match` is `marks` (R5-N2);~~ *[2026-12-10, after the build, round 7]* Lifted
          (R6-N1). The checks compare against the plain view for every found item, whatever its `quote_match`. The
          quote as written is always compared first, so the plain view can only add a pass. So an exact quote
          `**12** ноября` keeps its meeting date "12 ноября", as `enter` already accepts it. A prose year is not
          lost: a list number has 1 to 3 digits, so "2024. " stays in the plain view (R5-N2);
        - in these checks a table's cell pipe is a hard boundary too, so a name or a date that spans two cells does not
          count, although the finder may match a quote across cells (R5-B1);
        - SPEC-070's own `as_written` check at entry reads the plain view the same way (R5-S1, below).
      - **Amendment 29's grounding is not changed** *[2026-12-10, after the build, round 7]*. It reads the note's whole eligible text by word sets, in
        any order, and its `normalise` already drops `*`, `_` and backticks. So it grounded a marked name before this
        amendment and still does. The checks that read the quote in order, where the cell pipe and the hard boundaries
        hold, are the merge guard's quote check and amendment 38's (d). They refuse a name assembled across two cells
        or two list items (AC-33 (xiv-a)).
      - **Time mentions and the due date** *[2026-12-10, after the build, round 7]*. The time mentions of links and values, and the due date's
        value, also read the plain view, in the same way and with the same boundaries. So the batch never claims a
        date that `enter` would refuse, and never drops one that `enter` would accept. This is part of the rule.
      - **SPEC-070's check at entry** *[amendment 39, after its reading R5-S1]*. `enter` refuses a claim
        `as_written_not_in_quote` when its date mention is not in its quote. A date with a mark inside it, such as
        `**12** ноября` with `as_written` "12 ноября", would be found by marks and then refused at entry. A batch
        with a refused claim other than `object_in_trash` withdraws nothing and, under amendment 37, trashes nothing. So `enter` looks for the
        mention in the quote as written first, then in the quote's plain view, with the hard boundaries and the cell
        pipes of the checks above. It uses the same function as the finder (`quotes.plain`). A claim is refused only
        when both fail. SPEC-070's refusal list is marked. This was chosen over dropping such mentions in the batch:
        the date is in the note, and dropping it would lose a true date to the formatting.
    - **More than one match.** The first match in reading order is taken, as the exact and whitespace tries already
      do. When the plain quote occurs more than once in the eligible text, the draft item records `quote_matches` (the
      number), and the log counts it.
    - **The draft.** Each found item records `quote_match`: `exact`, `whitespace` or `marks`. It is an optional field,
      and the draft's version stays.
    - **Where.** One finder, `extraction/quotes.py`, used by every caller of `quotes.find`: the note run on every route,
      the backfill and the second look. The Harness route's quote check uses the same finder.
    - **The log.** `QUOTES_FOUND` gains `by_marks` (the quotes found by the third try) and `marks_ambiguous` (those of
      them with more than one match). No quote text is logged.
    - **Amendment 38 (c) reads the plain view** *[amendment 39, after its reading R5-N3]*. Its neighbour scan of the
      note's eligible text runs on the plain view, with its hard boundaries. So a second full name in bold,
      `**Алия** Сапарова`, is seen.
    - **The versions.** No prompt or registry block changes. It rides the open fold (`2.11`, `3.11`, `3.11.5`) under the
      commit rule of amendment 37.
    - **What must not change.**
      - The exact and whitespace tries, their order and their ranges. An exact quote gets the same range, unit and
        `quote_at_range` as before.
      - The front matter is never searched.
      - A quote lies inside one eligible run.
      - Speech notes' `segment:` units (amendment 34).
      - The prompts.
    - AC-33 checks it.

## Current state (checked in the code at `fbc04d2`)

- **No graph code exists.** The search module is the pattern: a Python child of the server's supervisor
  (`apps/server/src/Search.ts:1-13`), started with the options of `searchChild` and `searchLaunch`
  (`Search.ts:236-295`: steps `sync` (`uv sync --locked`), `migrate` (`kos-search prepare --index`) and `serve`
  (`kos-search serve --index … --port 0`); the token in its own variable; the serve step's environment is `PATH`,
  `HOME`, the token, `KOS_MODELS_CONFIG`, each of `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL` that is set, and
  the flags `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY` and `PYTHONDONTWRITEBYTECODE`,
  `Search.ts:198-232`). The supervisor reads one JSON
  ready line `{"ready":true,"url","pid","contract"}`, accepts only `http://127.0.0.1:PORT` and a process it owns, then
  asks `GET /v1/status` with the bearer token (`PipelineProcess.ts:14-20`, `PipelineProcess.ts:815-831`), and restarts
  after 1 s, doubling to 60 s, back to 1 s after 10 minutes ready (`PipelineProcess.ts:402-408`). A child kind gives its
  directory, contract, token variable, status reader, relayed fields and per-step environment (`PipelineProcess.ts:410-446`).
  Search follows `PipelineView.changes` and sends each content a `note_written` event names (`Search.ts:762-788`).
- **The Lake over MCP** (`docs/mcp-schema.md`, tools table): `create_object`, `create_type`, `create_property`,
  `add_value`, `replace_value`, `list_objects`, `get_object`, `list_types`, `get_properties`, and the pipeline's
  `processing` and `read_note`. `create_object` makes a new object on every call, and nothing finds objects by words in
  their names (MAR-99) or merges two (`mcp-schema.md`, "Repeating a call" and "Current limits"). A relation's ID is
  computed from its class and its two objects, so one pair has one relation per class (`docs/model.md:150`). A text
  value holds at most 4096 characters (`model.md:232`) and is a new text on every `add_value`.
- **The run stamp.** Every event carries `client`, the MCP client's name from `initialize`, and may carry `run`
  (`docs/events.md:26-28`); the Lake stamps `run` when the caller gives one (`packages/lake/src/Lake.ts:100-110`), but
  MCP always gives `run: null` (`apps/server/src/Mcp.ts:376`). No MCP tool takes a `run` argument.
- **The note.** It stays in the pipeline's store (product decision `DEC-315`). `read_note` gives it by content ID in byte
  pages with `note.contentId`, `epoch`, `state` and `final`, and refuses a later page of another note when
  `noteContentId` is passed (`mcp-schema.md`, "The pipeline's processing and notes"). A content the pipeline already
  holds is `seen_again` and is not processed again (`apps/mdfy-pipeline/src/memory_os/door_store.py:336-348`).
  Processing a content again runs Enrich again, which is not deterministic, so it gives another note: the product's
  interface has no way to make a new epoch with the same note bytes. `processing` gives no modification time; a file
  object's `version.modifiedAt` does, read with `get_object` (`mcp-schema.md:58`), and `processing` by content ID
  names the files that hold it. `processing` takes 1–200 IDs and lists nothing; `list_objects` with `typeId`
  `system:file` lists the files.
- **The reader.** `scenarios/compact_note_reader.py`'s `read_note` (line 326) returns `source` (the unmarked body),
  `header`, `fragments`, `spans`, `guide`, `credits` and either `eligible_runs` or `eligible_start` (lines 478-481); it
  needs markdown-it-py and PyYAML and imports `literal_rule` from its own folder. Search loads it by path
  (`apps/search/src/kos_search/readers.py`). The header's `doc_type` is one of `DOC_TYPES`
  (`src/memory_os/description.py:3`), `meeting_notes` among them; its lists `people`, `organizations`, `places`, `tags`
  are what search's filters read (`apps/search/src/kos_search/cut.py:237-253`); its identity rows are title, author,
  date, period and party with a role (SPEC-020, "Identity rows"). An identity date is kept as the source writes it:
  in the measurement's enriched notes it is, for example, a day and a month with no year and a trailing dot (`22.10.`), and some notes
  have no identity date at all.
- **The models file.** `model_config.py` knows seven jobs and reserves `extract_graph`: a file that declares it is
  refused `job_not_built` (`src/memory_os/model_config.py:22-24`, `500-502`; SPEC-064). Its public functions for another
  module are `embed_job`, `rerank_job` and `resolve_key`, and `resolve_key` resolves keys of the search jobs only
  (`model_config.py:1684-1723`, the list at line 1703). Search loads the file by its path (`apps/search/src/kos_search/models.py:23-45`).
- **The measurement** (product task `T-314`, `SPEC-301` of the product records) runs now on the 17 notes of the invented
  persona. Its draft is `draft_version: 1` with item kinds `object`, `link`, `date` and `type_proposal`, quotes found by
  code with a `unit` and byte range, a given owner object `K-0000`, and registry v0.1. It names a winner among h (header
  rules, no model), t1 (`gpt-6.1-terra` with the registry) and s1 (`gpt-6-luna` with t1's prompt), and proposes the bar
  for this task. Its report does not exist yet. The draft shape is one for t1 and s1, since s1 runs t1's prompt; it is
  written out in the measurement's t1 prompt. At the time of writing, the measurement's enrichment had described 13 of
  the 17 notes; 4 had failed (`describe = failed / model_refused`), among them the corpus's only document written as
  the notes of a meeting, so the frozen set may hold no note whose `doc_type` is `meeting_notes`.

## What we build

Words. A **note** is the pipeline's Markdown of one **content** (the bytes a `sha256:` content ID names); its **note
content ID** is `sha256:` of the note's bytes and its **epoch** the pipeline's run on the content (SPEC-061). A **command
run** is one start of `kos-graph`, with SPEC-070's `run_id` (UUIDv7). A **note run** (`run`, UUIDv7; "run" alone below)
is one processing of one note by this module inside a command run; it is product decision `DEC-324`'s graph run, and
the Run of every assertion it enters. The **draft** is what one run extracted, before
anything is written. An **item** is one entry of a draft. A **mention** is a name in the note that may stand for an
object. A **candidate** is a known object offered for a mention. The **index** is this module's table of known objects
and their name keys. A **claim** is SPEC-070's claim input: one link or one changing value with its source, handed to
SPEC-070's code, which records it as an Assertion and projects the current link or value. A **write** is one call that
changes the Lake. The **manifest** is this module's record of what each run handed to SPEC-070's entry and the Lake
IDs it got back.

### The module

A Python project `apps/graph/` in the knowledge-os repository: package `kos_graph`, command `kos-graph`, Python 3.14,
its own `pyproject.toml`. Its code uses the standard library only (`sqlite3`, `urllib`, `json`, `hashlib`, `uuid`,
`unicodedata`). It loads the pipeline's `scenarios/compact_note_reader.py` (with `literal_rule.py` beside it) and
`src/memory_os/model_config.py` by their paths, as search does, and copies nothing of them. The reader needs PyYAML and
markdown-it-py. **The module has no lock** (the owner's answer of 2026-12-02 in the graph-module session): it is one
package with SPEC-070's and runs as SPEC-070's "The module" says, under the pipeline module's interpreter
(`PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m kos_graph <command>` from the repository root),
which has markdown-it-py and PyYAML at the pipeline's pins. Whether the module gets its own lock is weighed when the
commit is prepared. Tests run with that interpreter's `pytest`, as SPEC-070's do.

One store, `graph.sqlite`, in the directory `--data DIR`, as SPEC-070's "The store" defines it (its `meta`, its
versioning by append-only named steps, its one writer, its refusals). This specification adds the step
`0002_extraction` (version 2), which creates the `draft_`, `idx_` and `run_` tables below; `show` and `export` open the
store read-only and take no lock.

| Table | One row per | Holds |
|---|---|---|
| `run_runs` | note run | `run`, the command run's `run_id`, trigger (`cli`, `feed`), source content ID, note content ID, epoch, extractor version, prompt digest, registry version, model (or `none`), started and finished (ISO-8601 UTC), result (`done`, `unchanged`, `skipped`, `not_done`) and reason, counts (items, objects created and enriched, claims, possibly-same pairs, writes made and skipped, calls, tokens in, out and reasoning, seconds), `injected` (checking only) |
| `run_writes` | hand-off (the manifest) | run, the batch handed to SPEC-070's entry (its digest and canonical JSON), each declared object's `ref` and the Lake ID the entry returned for it, and the entry's answer per claim, the run that made it, when |
| `draft_drafts` | run | run ID, the four keys of `DEC-321` (source content ID, note content ID, epoch, extractor version), `draft_version: 2`, registry version, prompt digest, eligible text digest, the reference dates as written and as resolved (step 5), status (`complete`, `schema_failed`, `not_done`), the whole draft as canonical JSON |
| `draft_items` | item | draft, item ID, kind, type key, name as written, quote, `quote_found`, unit, byte range, the match decision and its layer, the object ID it resolved to (ours) and that object's Lake ID |
| `draft_blocks` | data block of a run | run, block (`registry`, `seeds`, `recorded_meeting`, `candidates`, `eligible_text`), its text and SHA-256: what the prompt is filled with, kept apart from the prompt text so it can be read before the slot is filled |
| `draft_calls` | model request | run, attempt, request digest, request and answer bodies as sent and received (or the injected answer), HTTP status, tokens, seconds, rejection reason |
| `idx_objects` | known object | object ID (ours, UUIDv7), its `ref` in the batches (`object:<object ID>`), registry type key, name, the Lake ID SPEC-070's entry returned, the run that declared it, `owner` (true for the instance's owner) |
| `idx_keys` | name form of an object | object ID, `name` or `alias`, the form as written, the normalised key, the Latin key, the run that added it |
| `idx_pairs` | pair | two object IDs, `possibly_same` (or `same`, which week 50 never writes), the run, the claim's Lake ID |
| `idx_contents` | content | content ID, its Lake ID, its type key (`content` or `meeting_recording`), the meeting's object ID when it records one |
| `idx_renderings` | note of a content | content ID, note content ID, epoch, the run that first saw it ("rendering of", `DEC-327`) |

Every run is kept: a new run never changes an earlier run's rows. Items refer to objects by our object ID and its Lake
ID, never by name, so a rename in the app changes nothing here.

**The index lives in this store** for week 50 (the owner's answer of 2026-12-02 in the graph-module session, to the
question whether to depart from product decision `DEC-322`'s "an object index in our search module"): week 50 needs
exact and near name keys over a few hundred objects, which a table answers without a model. Candidates by meaning over
objects come in week 51 through the search module. The index is reached only through one interface of `kos_graph`
(`ObjectIndex`: add an object or a name form, look up rule hits and near candidates for a mention), so the week-51
layer adds a source of candidates behind it and changes nothing else.

### Commands (the agent interface for week 50)

Each command prints one JSON line on stdout at its end and logs to stderr. Exit codes, refusal reasons, the log
contract and `KOS_GRAPH_FAULT` are SPEC-070's shared tables ("Shared tables"); this specification adds only its rows
("Exit codes and refusals of these commands", "Log"). Every command that writes the Lake takes `--test-lake` and the
URL as SPEC-070's commands do.

- `kos-graph prepare --data DIR` creates or opens and migrates the store (SPEC-070's `STORE_OPENED`,
  `STORE_MIGRATED`), and writes nothing else.
- `kos-graph owner --data DIR --name NAME [--alias FORM]…` records the instance's owner as a Person of the index
  (`owner: true`), with its aliases (such as the first person pronoun of the notes' language); a second call adds
  aliases, never replaces. The owner is written to the Lake by the first run that needs it.
- `kos-graph process --data DIR --mcp URL --test-lake (--content-id ID … | --all) [--again] [--today YYYY-MM-DD]` runs one run per content, one after
  another in the order given. `--all` lists the files with `list_objects` (`typeId` `system:file`), asks `processing`
  for their file IDs in pages of 200, keeps each content whose version is `final` and `ready` once, reads its note
  (step 3) and orders the contents by their day: the resolved document date, or else the UTC date of the resolved weak
  date (step 5), a content with neither last; within a day a document date first; then by content ID *[amendment 25]*.
  A content whose every file is out of a watched folder (`not_watched`) is skipped with that reason and nothing entered from
  it is withdrawn; a content also held by a file in a watched folder is taken from that file. A state of one file is that
  note's result and never ends the command. `URL` is the app's `/mcp` (or `KOS_GRAPH_MCP_URL`). `--again` makes a new
  run even where the shortcut below would answer `unchanged`. `--today` is passed to SPEC-070's entry as today (the
command run's UTC date when not given).
- `kos-graph show --data DIR --mcp URL --content-id ID [--run RUN]` prints the latest (or the given) run's draft with
  each item's decision, our object ID, its Lake ID and the object's current name read from the Lake by ID (`get_object`
  only): one place to check a note by eye until the Objects tab (week 51). `show` and `export` only read: they take no
  write lock on the store and write nothing to the Lake.
- `kos-graph export --data DIR --out DIR --run RUN…` writes the given runs as one run folder in the measurement's shape
  (`run.json`, its `model` the configured model, `none` for injected runs *[amendment 26]*; `drafts/<note sha256>.json` in
  `draft_version: 1`, value items left out, our object IDs as known IDs),
  so the measurement's scorer can score it.
- `kos-graph serve --data DIR --port 0 --test-lake` (slice 6, week 51) is the child the server starts ("Fed by the server").

**For checking only**, switched on by `KOS_GRAPH_CHECKING=1` and refused (`checking_off`) without it: `process
--answer-file FILE` (repeatable) puts the given files, in order, in the place of the model's answers to a run's
attempts, through the same schema check, quote finding, matching and writing; the run is marked `injected` and logs
`ANSWER_INJECTED`. Such a run ~~skips step 1 (it needs no models file, job, key or filled prompt)~~ asks step 1's job question
(`extract_graph_job`, whose refusals and `layer_not_allowed` it records on every note run) and the egress question per note,
but needs no key, host check or filled prompt (amendment 28, revision 2) *[amendment 28, revision 2, reading]*; it logs `MODEL_CONFIGURED` with `injected=1` and without `host` and `key` *[amendment 28, revision 2, second reading]*, and skips step 8; it still
assembles and stores the data blocks (`draft_blocks`) that a real call would be filled with. This specification's row
of SPEC-070's fault table, `KOS_GRAPH_FAULT=malformed_first`, makes the first real answer of each note run count as
malformed (`FAULT_FIRED`), so the schema path is shown on one real call.

#### Exit codes and refusals of these commands

Codes from SPEC-070's table; the reasons below are this specification's own rows.

| Exit | When `process` (and `serve` at start) ends so |
|---|---|
| 0 | every note run ended `done`, `unchanged` or `skipped` |
| 1 | as 0, and SPEC-070's entry refused at least one claim |
| 2 | misuse, SPEC-070's cases, `checking_off` (`--answer-file` without `KOS_GRAPH_CHECKING=1`), `--answer-file` with more than one content, and `owner_missing` |
| 3, 4, 5 | SPEC-070's: the store in use; the guard refused (before any note is read or any model called); failed (the Lake, the store, the unforeseen) |
| 7 | at least one note run ended `not_done` (it takes precedence over 1) |

A note run's results and reasons, in `run_runs` and in `NOTE_RUN_FINISHED`:

| Result | Reasons |
|---|---|
| `done` | — |
| `unchanged` | `unchanged`, `epoch_updated` |
| `skipped` | `no_note`, `not_final`, `not_enriched`, `not_watched`, `version_changed`, `reader_not_supported`, `transcripts_not_allowed` *[amendment 34]*; `no_note` is logged and counted but leaves no `run_runs` row, as AC-2 asks no write *[2026-12-07, defect fix]* |
| `not_done` | `model_not_configured`, a refusal `extract_graph_job` or `resolve_key` answers (`key_missing`, `job_without_egress`, …), `base_url_not_https` *[amendment 26, rev 2]*, `layer_not_allowed`, `prompt_not_filled`, `note_too_long`, `version_changed`, `identity_unavailable`, `model_unavailable`, `provider_refused` *[amendments 25–26, reading]*, `egress_not_allowed` *[amendment 27]*, `schema_failed`, `stopped` (week 51) |

### One run

1. **Configuration, once per command.** The extraction job and its key come from the instance's `models.toml` through
   `model_config.py` and nowhere else (product decision `DEC-318`: no key from the environment except by a reference
   the file makes, no fallback). The module loads `model_config.py` by path from beside this package and calls only
   `extract_graph_job(environ)` and `resolve_key(job, environ)`, with one dictionary of `KOS_MODELS_CONFIG` and, when
   the job's provider names its key by `{ env = "NAME" }`, that one variable; nothing else of the environment reaches
   the module. **This change adds the job to `model_config.py`**, additively (see "The `extract_graph` job"). Refused
   before any call and before any write, checked in the order listed (the first that fails is the reason, so
   `prompt_not_filled` is reported only when everything else holds), each logged and recorded on every note run of the
   command as `not_done` with the reason (exit 7):
   - `model_not_configured` (the file has no such job; `DEC-318`: logged, never silent);
   - any refusal `extract_graph_job` answers (a fault of the file, `job_without_egress` when no egress rule lets `text`
     go to the job's provider and model for the instance's layer);
   - `key_missing` or another refusal of `resolve_key`;
   - `base_url_not_https` (the job's `base_url` is not `https` on the default port, or carries a user, a query or a
     fragment; for a `local` job, not `http` or `https` on loopback *[amendment 30]*); which providers and models may receive a note is the models file's egress rule, judged by
     `extract_graph_job` above (amendment 26, rev 2) *[amendment 26, rev 2]*;
   - `layer_not_allowed` (the instance's layer is not `synthetic` or `owner`: in week 50 only invented data went to a
     model, product decision `DEC-329`; the owner's layer by amendment 24);
   - `prompt_not_filled` (the prompt slot is empty, below), last.

   With variant h (below) no model is configured or called and none of these applies; with `--answer-file` no model
   is called, and only `extract_graph_job`'s refusals and `layer_not_allowed` apply (amendment 28, revision 2) *[amendment 28, revision 2, reading]*.
2. **The guard and the registry**, once per command, before the first read of a note: SPEC-070's guard
   (`open_test_lake`, with `--test-lake`) on the Lake behind `URL`; a refusal ends the command with SPEC-070's exit 4 and
   reason (`TEST_LAKE_REFUSED`), before any note is read, any model called and any write. Then SPEC-070's registry
   ensure, before any other write. The writer the guard returns is the only way this module reaches a write tool; the
   read tools (`read_note`, `processing`, `list_objects`, `get_object`) go through SPEC-070's `LakeClient` session
   (open question 13).
3. **The note.** `read_note` by content ID, pages of 1,000,000 bytes joined from offset 0 with `noteContentId` on every
   later page; the bytes' SHA-256 must equal the note content ID. Only a note with `final: true` and `state: ready` is
   processed; any other ends the run `skipped` (`not_final`, `not_enriched`, `no_note`). A note the compact reader
   refuses ends it `skipped` `reader_not_supported` (PDF ~~and speech~~ notes come later; a speech note is read by the pipeline's speech reader, amendment 34 *[amendment 34]*). A note whose eligible text is
   longer than 48,000 characters ends it `not_done` `note_too_long` (a note in windows comes later, product decision
   `DEC-320`'s option a).
4. **The shortcut.** When the latest `done` run of this content has the same note content ID, extractor version,
   prompt digest and registry version, the run ends `unchanged` with no model call and no write; with only another
   epoch, it records the new epoch in `idx_renderings` and ends `unchanged` too (the Lake holds nothing that names an
   epoch it would have to change). `--again` skips the shortcut. The epoch-only branch cannot be produced through the
   product's interface (reprocessing runs Enrich again and gives another note), so it is guarded by an automated
   regression only.
5. **The seeds**, without a model: from the header, the catalog `people` and `organizations`, the identity parties with
   their roles, the identity date and title, `doc_type`, the outcomes with their actors and due dates, and the dated
   facts. The **eligible text** is the reader's `eligible_runs` or the text from `eligible_start` of `source` (for a speech note,
   its transcript, amendment 34 *[amendment 34]*); the front
   matter of the source file, which the pipeline keeps literal, is never read or sent.

   **The reference dates.** Three, each kept with the draft as written and as resolved, and handed to SPEC-070 in its
   forms: `modified_at` as a UTC timestamp to the second (`YYYY-MM-DDTHH:MM:SSZ`) or null, `document_date` and
   `meeting_date` as days (`YYYY-MM-DD`) or null:
   - **The modification time** (`modified_at`, weak): `version.modifiedAt` of a file whose current version is this
     content, read with `get_object` on a file ID `processing` names for the content (the smallest file ID when there
     are several); in fed mode the server sends it with the note. None when no file holds the content.
   - **The document date** (`document_date`): the header's identity `Date` row, resolved with SPEC-070's closed date
     grammar ("Dates: from as written to an interval") as a `holds_at` mention, with no reference date. It is set only
     when the row by itself names a single day, its year included. A day and a month without a year (`22.10.`,
     `15 сентября`), a relative day (`today`), a month, a year, a period, prose outside the grammar, or no identity date
     gives null. The file's modification time never completes a date, since a copy resets it. The row as written stays in
     the draft whatever happens, and a full date of the note that is shown to be the document's or the meeting's own may
     complete it.
   - **The meeting date** (`meeting_date`): the recorded meeting's date (step 6), resolved the same way and completed by
     the same rule; for a meeting note it is the same row, so it equals the document date.

   A claim that needs a reference when all three are null is refused by SPEC-070 (`no_reference`); the run counts it
   and the draft keeps it.
6. **The recorded meeting.** When `doc_type` is `meeting_notes`, the note records one meeting: its date is the
   identity date (resolved as in step 5, possibly null), its parties the identity parties. It enters the draft as the
   given label `M-REC`. Other documents with a date and parties record no event in week 50; their objects attach to the
   content (open question 10).
7. **Candidates** (layers 1 and 2 of `DEC-322`). Each seed mention, and each known object one of whose keys occurs in the
   note's normalised eligible text, is looked up in the index by its **normalised key** (Unicode NFC, case folded, `ё`
   as `е`, punctuation dropped, spaces collapsed) and its **Latin key** (the normalised key transliterated by one fixed
   table for Russian and Kazakh letters, then loosened: `zh`→`j`, `kh`→`h`, `ts`→`c`, `iy`/`yi`→`i`, `y`→`i`, doubled
   letters single). A **rule hit** is a known object of the same registry type with an equal normalised or Latin key
   on its name or an alias. **Near candidates** are objects of the same type whose Latin key shares a word with the
   mention's or has a character-trigram similarity of at least 0.6. The owner (`K-0000`) is always a candidate, and so
   is a known Meeting whose resolved date is the same day as the recorded meeting's resolved date (none when either is
   null). At most 5 candidates a mention and 60 in all, each shown to the model under a short label (`K-0001`…), never
   a Lake ID. Lookups go through the index's one interface (`ObjectIndex`).
8. **The call** (variants t1 and s1): the five data blocks (the registry's closed type list with each type's one-line
   definition and each value class's members, the seeds, the recorded meeting, the candidate block, the eligible text)
   are assembled and stored in `draft_blocks` first; the request is their rendering through the prompt of the slot. One
   chat completion to `base_url + "/chat/completions"` of the job's `base_url` (amendment 26) *[amendment 26]* *[amendment 26, rev 2]*; the job's `request` table merged unchanged; no
   temperature or reasoning parameter of the module's own; its one parameter of its own is the cap `max_tokens`
   8192 *[amendment 31]*. No proxy, no redirect, ~~120 s~~ 240 s, held by the caller's bounded wait *[amendment 31]*, for the whole
   call; ~~a timeout,~~ (a timeout is not retried *[amendment 31]*) a 429 or a 5xx is tried twice more after 2 s and 8 s (a `Retry-After` of at most 30 s is honoured), then the run
   ends `not_done` `model_unavailable`. Every request and answer is kept in `draft_calls`.
9. **The schema check.** The answer must be one JSON object of the answer schema ("The draft"). An answer that fails is
   kept with its reason and the same request is sent once more (an answer whose `finish_reason` is `length` fails as
   `answer_truncated`, before the rest of the check *[amendment 31]*); a second failure ends the run `not_done`
   `schema_failed`, with the draft kept (`status: schema_failed`, its `failures` listed) and nothing written.
10. **Quotes.** Code finds every item's quote in the eligible text (exact, then with whitespace collapsed, then
    *[amendment 39]* without markdown marks on both sides, with the range widened to hold the marks) and sets its
    `unit`, the compact reader's fragment whose range holds the quote's start, and its byte range in the unmarked body
    (for a speech note, the transcript row `segment:<n>` and the range in the transcript, amendment 34 *[amendment 34]*).
    An item whose quote is not found is kept with `quote_found: false`, counted, and not written. Then, before step 11,
    a looping answer's repeats are set aside (amendment 29) *[amendment 29]*.
11. **The policy** (layer 4 of `DEC-322`), for every object item and `M-REC`:
    - the item names a candidate label and no rule hit points to another object → **enriched** (by the model);
    - the item is new, and exactly one rule hit of the same type exists → **enriched** (by the rule);
    - the item names a candidate while a rule hit points to another object, or two or more rule hits exist → **new**
      object, with a `possibly_same_as` claim to each of them (**unsure**);
    - otherwise → **new** (a `new` item whose mention had only near candidates is new with no pair: the model saw them
      and chose none).
    An enriched object gains the item's name as written, and its aliases, as aliases when their normalised keys are
    new to it and, for a Person and a form in another script than its name, when it passes amendment 25's guard; a model
    pick whose cross-script name does not pass is decided as if `new` *[amendment 25]* *[amendments 25–26, reading]*. A merge never rewrites an ID; `same_as` is never written by this module in week 50. An item of a
    reserved type (`content`, `meeting_recording`, `assertion`, `rendering of`, `records`) is kept as `reserved_type` and not
    written; a `type_proposal` stays in the draft, and an object under it is written with the parent's type (product
    decision `DEC-326`, closed first). A link the model calls `same_as` is kept and not written.
12. **The draft** is stored (`DRAFT_STORED`) before any write, in one transaction with the index rows of the objects
    this run made new (our object ID, ref, type, name forms; the Lake ID still empty). So a run interrupted after this
    point leaves its new objects known to the index: the next run's rule layer finds them and reuses their refs, and
    SPEC-070's entry, which keeps every ref it created, creates nothing twice.
13. **The writes**, with no model (product decision `DEC-323`), as one batch per run handed to SPEC-070's entry. This
    module decides which objects are new and which are known; **it creates no object itself**: only SPEC-070's entry
    calls `create_object`. The batch's `objects` declare, each with a stable `ref`, its registry type, its name and
    its aliases:
    - the owner Person, in the first batch on a Lake that does not hold it yet (ref `object:<its object ID>`);
    - the content: one Lake object per content ID, of registry type `meeting_recording` when `doc_type`
      is `meeting_notes`, else `content` (ref `content:<content ID>`), ~~named by its content ID~~ named as amendment 35
      says (the file's name as the app shows it, else the note's title, else the content ID), with the content ID as an
      alias whenever the name is not the content ID itself *[amendment 35]*; until the app makes contents objects, this
      object stands for the node. ~~and its content ID is its name, so the later move is a copy~~ The later move is still a
      copy, not a re-key (product decision `DEC-327`, which speaks of the content's ID, not its name): it rests on the
      store's ref `content:<content ID>` (`asrt_refs`, `idx_contents`) and on the content ID alias in the Lake, never on
      the object's name, which is now a file name *[amendment 35]*;
    - the recorded meeting, once per content (ref `meeting:<content ID>`), unless the policy enriched a known meeting;
      its name is the note's identity title, else `Meeting <its date as written>`, else `Meeting <the first 12 hex
      digits of the content ID>`;
    - each new object, and each object of the index whose Lake ID is still empty (ref `object:<object ID>`), with its
      full declaration;
    - each known object that gains aliases (`{lake_id, aliases}`, only the new aliases).
    A known object is otherwise referred to by `{lake_id}`, an object of this batch by `{ref}`. The entry's answer maps
    every ref the batch declared or used to its Lake ID; this module records it in `idx_objects` and `idx_contents` and
    in the manifest. The name is written once, at creation,
    from the declaration, and never replaced; a later different name of the same object is only added as an alias
    (product decision `DEC-332`: name and aliases are the only values written directly). A ref already known to the
    entry creates nothing again, so a repeated hand-off is idempotent for objects.
    **The claims** of the batch (SPEC-070's "The claim hand-off"), every one built by code from the stored draft:

    | From | Claim |
    |---|---|
    | a `link` item | `origin: model`; `relation` the link class key; `subject` and `object` from `from` and `to`; the item's `unit`, `byte_range` and `quote` |
    | a `value` item | `origin: model`; `relation` `state` (`object: {member: "<member key>"}`, the key of SPEC-070's member, such as `state.in_progress`, which code maps from the member name the model gives, such as `in progress`), `due_date` (`value: {date: <as written>}`) or `role` (`value: {text: …}`); the item's unit, range and quote |
    | a `date` item about a `link` or `value` item | that claim's `time` (`as_written`, `kind`), only when `as_written` occurs in that claim's quote and SPEC-070's limits on mentions hold; otherwise kept in the draft only and counted (`dates_kept`) |
    | a `date` item of kind `holds_at` about the recorded meeting or another Meeting object | `origin: model`; `relation` `date`; `value: {date: <as written>}`; the date item's unit, range and quote |
    | any other `date` item | kept in the draft only, counted (`dates_kept`) |
    | each written `object` item (the owner's included) of a type `mentioned_in` is recorded on (person, organization, product, work and its subtypes), except the item that is the recorded meeting itself | `origin: code`, `rule: mentioned_in`; `relation` `mentioned_in`; `object` the recorded meeting, else the content; the object item's unit, range and quote |
    | the recorded meeting | `records` (content → meeting): `origin: code`, `rule: records_from_doc_type`, `quote: null`. Its `date` from the identity Date row, only when step 5 resolved that row to a day: `origin: code`, `rule: identity_date`, `value: {date: <the row's value as written, trailing punctuation removed>}`, with the unit, range and quote of the passage the reader binds to the row (the pipeline's literal rule puts the value in that passage); otherwise, or when the value is not in that passage, kept in the draft only. Each identity party resolved to a Person (an object item of type `person` of this run whose normalised or Latin key equals the party's, or one rule hit on a `person`): `participant_of` (party → meeting), `origin: code`, `rule: identity_party`, with the unit, range and quote of the party row's passage; a party that resolves to no Person (an organization among them) is kept in the draft only, counted (`parties_unresolved`) |
    | each unsure pair (step 11) | `possibly_same_as` (the new object → the candidate), `origin: code`, `rule: match_unsure`, `quote: null` |

    The batch's `source`: `file` the app's file ID of the file step 5 read `modifiedAt` from, or, when no file holds the
    content, the producer's key `content:<content ID>`; `content_id`, `note_epoch`, `note_content_id`; `reference` the
    three resolved dates of step 5; `complete: true` (the batch holds every claim this run makes from the note: a later
    run on the same file, `--again` included, withdraws what it no longer claims, as SPEC-070's "Withdrawal" says). Items
    with `quote_found: false`, reserved types, proposals and `same_as` links make no claim. The batch is handed with
    `enter_batches(store, writer, registry, [batch], today, run)`, `run` the note run, so every assertion it writes
    carries the note run as its Run. Its answer per claim (`recorded`, `unchanged` or `refused`, the reason, the key, the
    assertion's Lake ID) and its refs map are kept in `run_writes` (`CLAIMS_HANDED`). A refused claim does not stop the
    run; it is counted, and the command exits 1 when nothing else ended `not_done`.
14. **The end.** `run_runs` gets the result and counts (`NOTE_RUN_FINISHED`). A note run interrupted before its end
    has no result and is closed `not_done` `stopped` by the next command on the store; the next run of the same content
    makes a new draft and hands its batch again: the index (step 12) reuses the refs, and SPEC-070's entry resumes or
    knows what was entered, so nothing is created twice.

**The run in the Lake, in week 50.** As SPEC-070 says ("Choices made", 3), the command's MCP session is
`kos-graph/<run_id>`, so every Lake event of the command carries the command run in `client` (`events.md:26`); every
assertion a note run enters carries that note run as its Run; and this module's events carry both. A note run is one
of a command's sequential note runs, so its Lake writes are the command's `LAKE_WRITE` events between its
`NOTE_RUN_STARTED` and `NOTE_RUN_FINISHED`; with one `--content-id`, a command run and its note run are one-to-one. The
optional `run` argument on MCP writes (product decisions `DEC-323`, `DEC-324`) is a change to the app's write tools and
a notice to the app's author, for week 51; the Extraction run object of `DEC-324` is week 51 too (open question 4).

### The `extract_graph` job

An additive change to `apps/mdfy-pipeline/src/memory_os/model_config.py`, in this working copy, with its tests; the
session that owns the models file is told before the change and reviews it. It lifts SPEC-064's reservation of the name
`extract_graph` (SPEC-064 lines 52 and 99 then read as superseded for that job) and changes nothing else that the
pipeline or search does.

- `extract_graph` becomes a known job: a chat job on the `chat-completions` protocol, material `text`, with `use` (one
  entry) and an optional `request` table of the chat set, judged by the file's `[[egress]]` rules for `text` as the
  chat jobs are (`job_without_egress` at load when no rule can match). It is not one of the pipeline's roles: the
  pipeline neither runs it nor resolves its key (`used_providers(pipeline_only=True)` leaves it out, as it leaves out
  search's jobs), so a file with a valid declaration of it starts the pipeline exactly as the same file without it. An
  invalid declaration (no egress rule that can match it, say) is a fault of the file, which `serve` refuses as it
  refuses every model-configuration fault; AC-4's invalid files are therefore per-command copies, never the stand's
  own file.
- `extract_graph_job(environ)` returns `{"provider", "protocol": "chat-completions", "base_url", "model", "request",
  "locality", "origin", "layer", "key_env"}` (`layer` the instance's) or `{"refused": REASON}`, and never raises; with no file it
  answers `{"refused": "model_not_configured"}` (no variable stands for this job).
- `resolve_key(job, environ)` also accepts what `extract_graph_job` returned, under the same rule it applies to search's
  jobs: the job must still be configured on that provider, model, address, locality and request.
- `config check` lists the job like any other.
- Tests, in a new `apps/mdfy-pipeline/tests/test_model_config_graph.py`, on invented files and keys: the job's answer
  and its refusals, egress, the key by `env`, `file` and refusal, the pipeline's start unchanged by the job's presence;
  and the existing `apps/mdfy-pipeline/tests/test_model_config*.py` and `apps/search/tests/test_model_config_contract.py`
  pass unchanged.

### The draft (`draft_version: 2`)

Fixed now, so that slices 2 and 4 are built and checked before the measurement ends. It is the measurement's
`draft_version: 1` (the shape its t1 prompt asks for, shared by t1 and s1) with the `value` kind and the given label
`M-REC` added. A winner whose shape differs is a change to this specification, not a filling of the slot; a winner may
only make the prompt ask for what this shape holds.

**The answer** (the model's, or an injected one) is one JSON object `{"items": [ … ]}` and nothing else. Each item has an
`id` unique in the answer (1–32 characters of letters, digits, `_` or `-`, not starting with `K-` or `M-`) and one
`kind`:

| Kind | Fields (all required unless marked) |
|---|---|
| `object` | `type`, `name` (as written), `aliases` (list, may be empty), `match` (`new`, a candidate label `K-nnnn` of this run, or `M-REC`), `quote`; `candidate` (optional: the `id` of a `type_proposal` item) |
| `link` | `type`, `from`, `to` (each the `id` of an `object` item of this answer, a candidate label, or `M-REC`), `quote`; `candidate` (optional) |
| `value` | `about` (the `id` of an `object` item, a candidate label, or `M-REC`), `class` (a value class of the registry: state, due date or role), `value` (for a class of objects, the name of one of the class's members given in the registry block; for a class of dates, the date exactly as written; for texts, as written), `quote` |
| `date` | `about` (the `id` of an `object`, `link` or `value` item, or `M-REC`), `as_written` (exactly as the text writes it, never converted), `date_kind` (`starts`, `ends` or `holds_at`), `quote` |
| `type_proposal` | `parent` (an object type or link type of the registry), `name`, `definition`, `quote` |

- `type` is an object type for `object` and a link type for `link`, given by the registry's key, name or one of its
  aliases (compared case-folded); code stores the key. `type_proposal` and `candidate` follow product decision
  `DEC-326` 3.1.
- `quote` is one passage of the note's eligible text, at most 400 characters; a `date`'s `as_written` and a `value`'s
  date occur in its own quote.
- `M-REC` is a given label, like the owner's `K-0000`: it stands for the meeting the note records and exists only when
  the note records one (step 6). The model never creates it; it refers to it, or gives `match: "M-REC"` on the
  `object` item of type Meeting that is that meeting.
- The schema check refuses the whole answer, with the first reason: `not_json`, `not_an_object`, `items_missing`,
  `unknown_kind`, `field_missing`, `field_unknown` (any field not in the table), `field_type`, `id_invalid`,
  `id_repeated`, `unknown_type`, `unknown_class`, `unknown_member`, `unknown_reference` (a `from`, `to`, `about`,
  `match` or `candidate` that names nothing of this answer or no given label), `quote_too_long`, `too_many_items`
  (more than 300), and `answer_truncated` (the answer's `finish_reason` is `length`; judged first) *[amendment 31]*.

**The stored draft** wraps the answer: `{draft_version: 2, run, extractor_version, registry_version, prompt_digest,
source: {content_id, note_content_id, epoch, eligible_sha256}, reference: {document_date, meeting_date, modified_at}
(each as written and resolved), given: {labels: {K-nnnn: our object ID}, recorded_meeting: {date as written, parties}
or null}, items, failures}`. Code adds to every item `quote_found`, `unit` and `byte_range` (step 10), and to `object`
items `decision`, `layer`, our object ID and the Lake ID (steps 11 and 13). `export` writes `draft_version: 1` from it:
the `value` items and `M-REC` references left out, candidate labels and our object IDs given as known IDs.

Two details of the product's decisions, for week 51: undoing one item of a draft (`DEC-321`'s "traceable and
undoable") is reading its Lake IDs and claims from the draft and withdrawing them, which needs a command not built
here; the `candidate` mark of an object written under a proposed type's parent (`DEC-326` 3.1) lives in the draft only.

### The prompt slot

Everything above is built now. Only the prompt text waits for the winner of product task `T-314` (the measurement of
four ways of extracting objects from the persona's 17 notes), named in its report, by this rule:

1. **t1 or s1 wins.** The slot holds the winner's prompt text verbatim, with exactly these changes: its block of all
   known objects is filled with the candidate block (same rendering: label, type, name, aliases), and one paragraph is
   added that asks for `value` items and for the recorded meeting under `M-REC`, in the words of the table above;
   since amendment 29 also its `object` line and its two paragraphs on names and the note's subject *[amendment 29]*. The
   models file's `extract_graph` job names the winner's model; the module does not hard-code it. The extractor version
   is raised and the prompt's digest is recorded in the task's work log.
2. **h wins.** The slot holds h's header rules, ported to the module as code; no model is called, and steps 8 and 9
   do not run; the rules produce items of the same shape. Rules give no task state from prose, so the owner decides
   before slice 5 whether the follow-up note of AC-15 is run on h or on t1's prompt, which `DEC-320`'s option a names
   as the fallback (open question 6).
3. **The bar is not met by the winner itself** (a wrong merge or a duplicate person in its own runs): slice 5 does not
   start until the owner decides, as `SPEC-301` (the measurement's specification) says.
4. The filled prompt, or h's ported rules, hold no name of the invented persona, no machine name or path: both are
   checked against the repository's rules before they are committed.

Until the slot is filled, a run that needs a model ends `not_done` `prompt_not_filled` before any call; the checking
switch (`--answer-file`) works without it.

### Fed by the server (slice 6, week 51)

The trigger on `note_written` is week 51 (product decision `DEC-329`). This section names how the server will start
and feed the module, as product task `T-315` asks; it is built only after the week-50 slices are accepted, and its
criteria (AC-16, AC-17) are outside `T-315`'s acceptance unless the owner moves them into week 50. How the child's
steps run its interpreter is settled with the module's lock (open question 3).

As search is (`Search.ts`), but opt-in: the server starts the child only when `GRAPH_ENABLED=true` (read as
`PIPELINE_DISABLED` is), since the child writes into the Lake. Child kind `graph`: directory `<DATA_DIR>/graph`,
contract `kos-graph/1`, token variable `KOS_GRAPH_TOKEN`, steps `sync` (the module's environment), `migrate`
(`kos-graph prepare --data <DATA_DIR>/graph`) and `serve` (`kos-graph serve --data <DATA_DIR>/graph --port 0`); the
server sends each note's file version `modifiedAt` with it; the child's environment is `PATH`, `HOME`, the
token, `KOS_MODELS_CONFIG`, `KOS_GRAPH_MCP_URL` (the server's own `/mcp` on `127.0.0.1`) and
`PYTHONDONTWRITEBYTECODE=1`, nothing else, so the extraction job's key must be referenced by file or Keychain
(open question 5). The child listens on `127.0.0.1` only, prints one ready line
`{"ready":true,"url":"http://127.0.0.1:PORT","pid":PID,"contract":"kos-graph/1"}` and nothing else on stdout, answers
with the bearer token, and on SIGTERM finishes the write in hand, leaves the run `not_done` `stopped` and exits 0.

- `GET /v1/status` → `{contract, started_at, store_version, queue: {pending, running}, model: {state, reason?, model?}}`.
- `GET /v1/notes?after=&limit=` → the contents it has a `done` or `unchanged` run for, with note content ID and epoch.
- `PUT /v1/notes/{contentId}` with `{note_content_id, epoch, markdown, modified_at}` (digest checked, 409 on mismatch;
  `modified_at` ISO-8601 UTC or null) queues the
  note in the store and answers `{outcome: "queued" | "unchanged"}` at once; one run at a time, in queue order, as in
  "One run" from step 3 on, the note taken from the body.
- The server reconciles at every start of the child and of the pipeline (it sends every final `ready` note the child's
  list lacks or holds with another note content ID) and follows `PipelineView.changes`, sending each content a
  `note_written` event names, at least every 2 s. A queued note survives a restart of the child and is processed after
  it. Restarts are the supervisor's.

### Log

SPEC-070's log contract holds for every event ("Shared tables", "The log"): its line form, `run_id` on every event,
what no event may hold, importance 9 for an input turned down with an answer, `reason` and `error_class` on every event
of importance 10. This specification's events about one note also carry `run`. It emits SPEC-070's shared events
(`RUN_STARTED`, `RUN_FINISHED`, `RUN_FAILED`, `FAULT_ARMED`, `FAULT_FIRED`) with their fields, `command` being
`prepare`, `owner`, `process`, `show`, `export` or `serve`; `RUN_FINISHED`'s counts for `process` are `notes`, `done`,
`unchanged`, `skipped`, `not_done`, `claims_refused`. It writes nothing to the Lake itself, so its Lake writes are
SPEC-070's `LAKE_WRITE`, `OBJECT_CREATED`, `ALIAS_ADDED`, `ASSERTION_WRITTEN` and the rest, emitted inside the entry.
Its own functions are `extract`, `note`, `seeds`, `index`, `match`, `model`, `draft`, `handoff` and `serve`. No event
holds note text, a quote, a name or alias, a prompt, a key, a key file's path or variable name, the models file's path
or a ref; contents are named by `content_id`, notes by `note_sha256` (64 hex).

This specification's own events:

| Event | Imp. | Fields besides `run_id` (and `run` where marked •) |
|---|---|---|
| `EXTRACTOR_CONFIGURED` | 8 | `variant` (`model`, `h`), `extractor_version`, `registry_version`, `prompt_digest` or `-`, `checking`, `live_pass` (`second_look` or `-`) *[amendment 28, revision 2]* |
| `MODEL_CONFIGURED` | 8 | `job`, `provider`, `model`, `locality`, `host`, `key` (`found`) |
| `MODEL_NOT_CONFIGURED` / `MODEL_REFUSED` | 9 | `job`, `reason` (step 1's reasons) |
| `EGRESS_DECIDED` • | 7 | every allowed answer of the egress question, real or injected: `job`, `provider`, `model`, `scope` (`all`, `listed`), `also_allowed`, `also_refused`, `injected` (`0`, `1`) *[amendment 28, revision 2, reading]*, `material` (`text`, `transcripts`) *[amendment 34]* |
| `EGRESS_REFUSED` • | 9 | `job`, `provider`, `model`, `reason` (`egress_not_allowed`, or `extract_graph_allows`'s refusal) *[amendment 27]*, `material` *[amendment 34]* |
| `BLOCKS_FILTERED` • | 7 | `scope` (`listed`; as answered, `all` too, amendment 34 *[amendment 34]*), `forms_withheld`, `objects_withheld` *[amendment 27, reading]*, `entries_withheld` (inbox entries left out of `pending` or `do_not_propose`) *[amendment 27, second look]* |
| `NOTE_RUN_STARTED` • | 6 | `trigger` (`cli`, `feed`), `content_id`, `note_sha256`, `epoch`, `model` or `none` |
| `NOTE_READ` • | 7 | `bytes`, `pages`, `state`, `final`, `eligible_sha256`, `eligible_chars`, `doc_type`, `records_meeting`, `material` (`text`, `transcripts`) *[amendment 34]* |
| `REFERENCE_RESOLVED` • | 6 | `document` (`day`, `null`), `meeting` (`day`, `null`), `modified` (`day`, `null`) |
| `SEEDS_BUILT` • | 6 | `mentions`, `parties`, `outcomes`, `dated` |
| `CANDIDATES_FOUND` • | 6 | `mentions`, `candidates`, `rule_hits`, `near` |
| `HINT_FORMS_READ` • | 6 | `forms` (hint rows of `idx_keys` read), `objects` (objects with a hint-only key); once per note run where step 11 or the backfill's policy reads the index, once per command for the fill's `MemIndex` (`run=-`) *[amendment 28, revision 4]* |
| `MODEL_CALL_SENT` • | 7 | `attempt`, `model`, `host`, `request_sha256`, `eligible_sha256` |
| `MODEL_CALL_ANSWERED` • | 7 | `attempt`, `status`, `tokens_in`, `tokens_out`, `tokens_reasoning`, `cost` *[amendment 26]*, `ms`, `stage` (the pass, when staged or the second look) *[amendment 28, revision 2, reading]*, `finish` (`stop`, `length`, `other`, `-`) *[amendment 31]* |
| `MODEL_CALL_FAILED` • | 8 | `attempt`, `reason` (`timeout`, `rate_limited`, `server_error`, `unreachable`, `http_status`), `error_class`, `retry` (`yes`, `no`; a timeout is `no` *[amendment 31]*), `stage` (as above) *[amendment 28, revision 2, reading]*, `ms` *[amendment 31]*, and for a timeout `phase` (`connect`, `tls`, `headers`, `body`) and `bytes` *[amendment 31, reading N-8]* |
| `ANSWER_INJECTED` • | 9 | checking only: `attempt`, `answer_sha256` |
| `ANSWER_REJECTED` • | 9 | `attempt`, `reason` (the schema check's code) |
| `QUOTES_FOUND` • | 6 | `items`, `found`, `not_found`, `by_marks`, `marks_ambiguous` *[amendment 39]* |
| `ANSWER_REPEATS` • | 6 | `stage` (`single`, `roots`, `backfill`), `items` (object items of the answer), `repeats`, `kept` (kept items with at least one repeat); only when amendment 29's repeat rule acts *[amendment 29, reading]* |
| `DRAFT_STORED` • | 8 | `draft_id`, items by kind, `failures` |
| `MATCHES_DECIDED` • | 9 | `by_rule`, `by_model`, `new`, `unsure`, `reserved`, `proposals`, `aliases_script_refused` *[amendment 25]*, `merges_unquoted` (picks ~~refused by the merge guard~~ the merge guard's predicate refused, restored or not) *[amendment 28]* *[amendment 28, revision 2]*, `by_second_look`, `second_look_asked`, `second_look_same`, `second_look_refused` *[amendment 28, revision 2]*, `merges_hint_only` (items of cause `alias_hint`, a part of `merges_unquoted`, which since revision 4 also counts the hint-only rule hits) *[amendment 28, revision 4]*, `repeats`, `key_ungrounded` (amendment 29) *[amendment 29, reading]*, `form_weak` (items whose pick or strong rule hit rested only on weak forms, a part of `merges_unquoted`) *[amendment 29, revision 2]*, `by_given_name`, `given_name_refused` *[amendment 38]* |
| `SECOND_LOOK_ASKED` • | 7 | `pairs` (asked), `not_asked`, `passages_shown`, `passages_withheld` (egress), `objects_without_passage`; only in a note run with a refused pick *[amendment 28, revision 2]* or a hint-only rule hit, or an item of cause `name_ungrounded` *[amendment 29, reading]* or `form_weak` *[amendment 29, revision 2]*, `hint_pairs` (asked pairs of cause `alias_hint`) *[amendment 28, revision 4]*, `weak_pairs` (asked pairs of cause `form_weak`) *[amendment 29, revision 2]* |
| `SECOND_LOOK_DECIDED` • | 8 | `pairs`, `same`, `merged`, `conflict`, `not_same`, `no_quote`, `quote_not_found`, `not_answered`, `answer_invalid`, `call_failed`, `cost` *[amendment 28, revision 2]*, `quote_too_long`, `no_answer`, `unused` *[amendment 28, revision 2, reading]* |
| `BATCH_BUILT` • | 7 | `objects` (declared), `claims`, `by_model`, `by_code`, `dates_kept`, `parties_unresolved`, `complete`, `links_self` (link items whose two ends resolve to one object, so no claim) *[amendment 29, reading]* |
| `CLAIMS_HANDED` • | 8 | `claims`, `recorded`, `unchanged`, `refused`, `refs` (SPEC-070's answer) |
| `NOTE_RUN_SKIPPED` • | 9 | `reason` (`unchanged`, `epoch_updated`, `not_final`, `not_enriched`, `not_watched`, `version_changed`, `no_note`, `reader_not_supported`, `transcripts_not_allowed` *[amendment 34]*) |
| `NOTE_RUN_FINISHED` • | 9 | `result`, `reason`, `created`, `enriched`, `aliases`, `aliases_script_refused` *[amendment 25]*, `merges_unquoted` (a fill run's ~~0~~ its hint-only rule hits *[amendment 28, revision 4]*) *[amendment 28]*, `merges_hint_only` *[amendment 28, revision 4]*, `repeats` (a fill's 0), `key_ungrounded` *[amendment 29, reading]*, `form_weak` *[amendment 29, revision 2]*, `second_look_asked`, `second_look_same`, `second_look_refused` (a fill run's 0) *[amendment 28, revision 2]*, `claims`, `refused`, `possibly_same`, `calls`, `tokens_in`, `tokens_out`, `cost` *[amendment 26]*, `ms`, `trashed`, `task_names_with_doer` *[amendment 37]*, `retyped` (SPEC-074 Amendment 6), `by_given_name`, `given_name_refused` *[amendment 38]* |
| `TASK_NAME_HAS_DOER` • | 6 | function `match`; `count` (Task items whose name holds a form of their `assigned_to` endpoint); only when above 0 *[amendment 37]* |
| `INDEX_CHECKED` | 8 | `aliases_checked`, `aliases_failing` *[amendment 25]* |
| `MODEL_PROVIDER_REFUSED_STOP` | 10 | `status` (403), `not_started`, `reason=provider_refused`, `error_class`; logged by the command after the second run's `NOTE_RUN_FINISHED`, so it carries no `run` *[amendments 25–26, second look]* |
| `SERVICE_READY` / `NOTE_QUEUED` / `SERVICE_STOPPING` | 8 | the child (week 51): `port`; `content_id`, `epoch`, `outcome`; `pending` |
| `GRAPH_DISABLED`, `GRAPH_NOTE_SENT`, `GRAPH_NOTE_SEND_FAILED`, `GRAPH_RECONCILE_STARTED` / `_FINISHED` | 8/8/10/8/9 | the server (week 51), through `pipelineTrace` function `Graph`, with the supervisor's own events carrying `child=graph` |

An error nobody foresaw ends the command with SPEC-070's `RUN_FAILED` (`step`, `reason`, `error_class`) and exit 5. In
fed mode (week 51) each line of the child also carries `operation_id` (the server's `X-Operation-Id`, or the command
run), since the server's relay accepts only lines with one (`PipelineProcess.ts:40-41`). `apps/graph/AGENTS.md`, written
with SPEC-070, lists these events beside the shared tables.

## Acceptance criteria

**The stand.** A server of this change started from the launch configuration outside the repository, on its own port,
with a new empty data directory and blob store outside the repository. In this order:
1. Before the first start, its pipeline instance is a copy of the one product task `T-314` froze, so it holds the
   persona's notes with their bytes and epochs (a hand-off of the same bytes is then `seen_again`).
2. After the first start and before any folder is added, the Lake, still new and empty, is marked test as SPEC-070's
   guard requires.
3. Then a watched folder is added holding copies of the 17 source files, each copy's modification time set to its
   document's date (the measurement's list of documents) so that `modifiedAt` is a meaningful weak reference.
4. The instance's `models.toml` declares layer `synthetic`, the text job on `gpt-6.1-terra`, an egress rule for `text`
   to OpenAI on that layer, and, from slice 3, the `extract_graph` job.
5. At least one note whose `doc_type` is `meeting_notes` must be enriched on the stand before slice 5's AC-10. If
   the frozen set holds none (the measurement's meeting notes failed enrichment), the stand adds a copy of that meeting
   document with one byte changed (a final newline), so its content is new and the stand's pipeline enriches it; the
   follow-up note of AC-15 is a second one.

Every `process` in these criteria runs with `--test-lake`, the stand's `/mcp` and the stand's store unless the
criterion says otherwise. A second server of the same build on another port has a Lake never marked. The Verifier drives
`kos-graph` from a shell, calls `/mcp` as an agent does (`get_object`, `list_objects`, `read_note`, `processing`),
reads `graph.sqlite` and the server's `sync.sqlite` read-only with SQLite (events and their `client`), and reads the
server's and the module's stderr. Invented data only; no file of the stand enters the repository.

**Slices and the measurement.** Slices 1–4 do not wait for product task `T-314`; slice 5 does; slice 6 is week 51.

| Slice | What | Criteria | Waits for `T-314` |
|---|---|---|---|
| 1 | Store, commands, log | AC-1, AC-13 | no |
| 2 | Note over MCP, seeds, reference dates, index, candidates, quotes | AC-2, AC-3, AC-6, AC-8 | no (checked with injected answers) |
| 3 | The `extract_graph` job, the call frame, refusals, request, schema check | AC-4, AC-5 | the frame no; the prompt slot yes |
| 4 | Draft, hand-off, guard, content and meeting, claims, manifest, `show`, `export` | AC-7, AC-9, AC-10, AC-11, AC-12 | no (checked with injected answers) |
| 5 | Real runs on the enriched persona notes and the follow-up note | AC-14, AC-15 (and AC-10, AC-11, AC-12 again on real runs) | yes |
| 6 | The server starts and feeds the child (week 51, outside `T-315`'s acceptance) | AC-16, AC-17 | no, built after week 50 is accepted |

### AC-1 · The store gets this module's tables once, is held by one writer, and a newer store is refused untouched

- **Verified by:** `kos-graph prepare --data D` on a new folder, again on the same one, a third time while a `process`
  holds it; on a store made by SPEC-070's commands alone (version 1); then on a copy of the store whose schema version
  the Verifier raised by one.
- **Passes when:** exit 0 with `STORE_OPENED action=created` (version 2), then exit 0 `action=opened`; the third exits 3
  (`STORE_REFUSED reason=in_use`); the version-1 store is migrated to 2 (`STORE_MIGRATED from=1 to=2`) and its `asrt_`
  rows are unchanged; the copy exits 5 (`STORE_REFUSED reason=too_new`) and keeps its SHA-256. SQLite shows the
  `draft_`, `idx_` and `run_` tables of "The module" and `meta.schema_version` 2.
- **Trace:** `RUN_STARTED command=prepare`, `STORE_OPENED`, `STORE_MIGRATED`, `STORE_REFUSED`, `RUN_FINISHED`.

### AC-2 · A note is read whole over the app's MCP and only a final enriched compact note is processed

- **Verified by:** with checking on, `process --content-id` for one of the 17 notes with an injected answer; for a
  content ID the pipeline does not hold; and for an invented file whose note the compact reader refuses (the Verifier
  first runs the reader on that note itself and sees the refusal).
- **Passes when:** `NOTE_READ` `bytes` equals `read_note`'s `note.bytes`, its `note_sha256` the note content ID, and its
  `eligible_sha256` the digest of the eligible text the Verifier computes from the same bytes with the pipeline's
  reader; the unknown content ends `skipped` `no_note`, the refused note `skipped` `reader_not_supported`, each with
  no model call and no write; no stored data block (`draft_blocks`) contains a byte of the source file's front matter.
- **Trace:** `NOTE_READ`, `NOTE_RUN_SKIPPED reason=no_note|reader_not_supported`.

### AC-3 · Seeds and candidates come from the header and the index without a model, under labels

- **Verified by:** injected runs over three notes that share people (and again after AC-14's runs, on a real request);
  the Verifier reads one later note's `draft_blocks`, its stored draft and the index.
- **Passes when:** the `eligible_text` block's digest equals `eligible_sha256`; the `seeds` block holds the header
  seeds; the `recorded_meeting` block is present exactly when `doc_type` is `meeting_notes`; the candidate block holds at
  most 60 objects, at most 5 per mention, each under a `K-` label, with no Lake ID in any block; every person the
  header's catalog lists that the index holds by an equal normalised or Latin key is among the candidates; the owner is
  always there; the draft's reference dates are resolved as step 5 says (the Verifier resolves the identity date row
  and the file's `modifiedAt` himself and compares); on a real run, the request's digest equals the rendering of these
  blocks through the filled prompt.
- **Trace:** `SEEDS_BUILT`, `CANDIDATES_FOUND`.

### AC-4 · The model and its key come from the models file, and every refusal comes before any call

- **Verified by:** `process` on one note with stand copies of the models file (invented keys where a key is needed,
  never sent): no `extract_graph` job; the job's key referenced by `env` with the variable unset; an egress rule whose
  `models` do not hold the job's model; the crossed pairs `z-ai/glm-5.3` at `https://api.openai.com/v1` and
  `gpt-6.1-terra` at `https://openrouter.ai/api/v1`, each under a rule listing only the other provider's model; a
  provider at `http://127.0.0.1:<port>/v1` (a loopback proxy with `forwards_to`) and one at
  `https://api.example.invalid:8443/v1` (https on another port; an `http://` other host is refused by the models file
  itself as `endpoint_invalid`, before the module) *[amendment 26, rev 2, reading]*; no egress rule for `text` to the job's
  provider *[amendment 26, rev 2]*;
  the file's layer `owner` (with the rule's `models` and `recorded` the owner layer needs; since amendment 24 this case is
  configured, and `layer_not_allowed` is shown by an automated test). Then the pipeline's own
  `memory-os config check --json --defer-env-keys` and a restart of the stand, with the job declared, and with it
  removed.
- **Passes when:** each `process` exits 7, its note run `not_done` with, in order, `model_not_configured`, `key_missing`,
  `job_without_egress` (three times: the model not listed and the two crossed pairs), `base_url_not_https` (twice),
  `job_without_egress` *[amendment 26, rev 2]* and
  `layer_not_allowed` (the last superseded by amendment 24: the owner-layer case runs); the log has no `MODEL_CALL_SENT`;
  `run_runs` has the run `not_done` with that reason and the note's IDs; no Lake event is added (`sync.sqlite` row
  count unchanged); no log line holds a key, a path or the variable's name. `config check` lists the job and is valid;
  the pipeline starts and describes notes the same with the job declared and without it (its `STEP_ENVIRONMENT` names
  and `MODEL_JOB_CONFIGURED` lines differ only by the job's own line).
- **Trace:** `MODEL_NOT_CONFIGURED` or `MODEL_REFUSED reason=…`; `NOTE_RUN_FINISHED result=not_done reason=…`.

### AC-5 · An answer that fails the schema is retried once, kept and counted, and writes nothing when the retry fails

- **Verified by:** with checking on, `process` with two injected answers, the first malformed and the second valid;
  then with two malformed; on real runs, `KOS_GRAPH_FAULT=malformed_first` on one note.
- **Passes when:** the first run is `done` with both answers in `draft_calls`, the first marked with its reason; the
  second run is `not_done` `schema_failed` (exit 7), its draft kept with `failures`, no batch handed and no Lake event
  added; the real fault run makes exactly two calls with the same request digest.
- **Trace:** `FAULT_ARMED fault=malformed_first`, `FAULT_FIRED`; `ANSWER_REJECTED attempt=1 reason=…`;
  `NOTE_RUN_FINISHED result=not_done reason=schema_failed`.

### AC-6 · Every item's quote is found by code in the eligible text, with its unit and byte range

- **Verified by:** with checking on, an injected answer with quotes that are in the note, one with collapsed whitespace,
  one that is not in it, and one that is only in the front matter.
- **Passes when:** the found ones carry the fragment and a byte range whose bytes in the unmarked body equal the quote
  (whitespace collapsed for the second); the other two are kept with `quote_found: false`, counted in `QUOTES_FOUND`,
  and nothing of them is written.
- **Trace:** `QUOTES_FOUND items=4 found=2 not_found=2`.

### AC-7 · Every run's draft is kept by the note's keys, refers to objects by ID, and keeps every date as written

- **Verified by:** two runs of one note (the second with `--again`), then a rename of one written object over MCP
  (`rename`), then `show`.
- **Passes when:** `draft_drafts` holds two drafts with the same source content ID, note content ID, epoch and extractor
  version and different run IDs, the first unchanged by the second; every item of kind `object` that was matched or
  created has our object ID and its Lake ID; every `date` item has `as_written`, its kind and its quote, and no resolved
  date; the reference dates are stored; `show` gives the renamed object's new name.
- **Trace:** `DRAFT_STORED` twice with distinct `draft_id`.

### AC-8 · Matching follows the layers: a rule hit or a consistent pick enriches, a conflict creates and marks, nothing merges by rewriting

- **Verified by:** with checking on, a sequence of injected runs on invented notes of the stand: a person written once
  in Cyrillic and later in Latin letters; a model pick of one person while the rule points to another (two rule hits
  then exist for that name, one of them the unsure object); a mention with only near candidates and `match: new`; a
  new organization; one answer with two new persons that both list the same alias; then `list_objects` of each type.
  The two-rule-hit branch without a placeholder is shown by its automated test (amendment 23).
- **Also verified by** (amendment 21): the invented notes A–D of amendment 21's test case, with injected answers,
  in that order; and one injected answer naming a new object whose stems match a known one cut from the block (the
  Verifier fills the index past the bounds first).
- **Passes when:** the Latin spelling enriches the known person (one object, the Latin form now its alias, by the rule);
  the conflicting pick creates one new object with one `possibly_same_as` claim per candidate (the pick and the rule
  hit); of the two new persons of one answer only the first takes the shared alias, the second's is kept and counted
  `aliases_kept=1`; the near-only mention creates one new object with no pair; the organization is new; no object's Lake ID
  changes, no two objects are merged, and `idx_pairs` lists exactly the unsure pairs. For amendment 21: note B's stored
  `candidates` block holds the task from note A; B with the pick leaves the Task count unchanged, B with `new` adds one
  task and no pair; note D adds no Person and no pair and its item is `enriched` with layer `placeholder`; the
  cut-from-block object gets exactly one `possibly_same_as`; the same note and index give the same block twice.
  For amendment 22, an injected answer whose person item (matched to a known person or new) lists among its aliases
  the owner's pronoun and the name of another known person: neither alias is written (the person's Aliases and every
  other object's unchanged), `aliases_kept=2` in `MATCHES_DECIDED` and `NOTE_RUN_FINISHED`, no pair, no new object;
  an answer that repeats a person's own name among its aliases adds nothing to `aliases_kept`.
- **Trace:** `MATCHES_DECIDED by_rule=… by_model=… new=… unsure=… by_stem=… by_placeholder=…`, `CANDIDATES_FOUND`.

### AC-9 · Nothing is read, called or written before SPEC-070's guard passes, and nothing at all on a Lake it does not prove test

- **Verified by:** on the stand's store (bound to the stand's Lake): `process` on one note without `--test-lake`; then
  `process --test-lake` with the same store against the second server, whose Lake was never marked; a real
  configuration and key in both. The Verifier counts both Lakes' `sync.sqlite` events before and after.
- **Passes when:** both exit 4, the first with `TEST_LAKE_REFUSED reason=flag_missing`, the second with
  `reason=no_marker`; neither logs `NOTE_READ`, `MODEL_CALL_SENT` or `LAKE_WRITE`; both Lakes have as many events as
  before; `run_runs`, `run_writes` and the `draft_` tables have no new row.
- **Trace:** `RUN_STARTED command=process`, `TEST_LAKE_REFUSED`, `RUN_FINISHED outcome=refused`.

### AC-10 · Each meeting note yields one meeting with a "records" link from its content, and its objects attach to it

- **Verified by:** injected runs on a meeting note and on a note of another kind; then on slice 5, every enriched note
  on the stand whose `doc_type` is `meeting_notes` (at least one besides the follow-up note: the stand's step 5), and
  the follow-up note; `get_object` on each content and meeting, and on the current links SPEC-070 projects.
- **Passes when:** each meeting note's content (type `meeting_recording`, ~~named by its content ID~~ with its content ID as its name or as an alias *[amendment 35]*) has exactly one current
  `records` link, to one Meeting, whose `participant_of` links come from the identity parties; every object written from
  that note has a current `mentioned_in` link to that Meeting; a second run of the same content makes no second Meeting;
  the other note's objects link `mentioned_in` to its Content and no Meeting is made for it.
- **Trace:** `BATCH_BUILT`, SPEC-070's `OBJECT_CREATED` for the content and the meeting (first run only), `CLAIMS_HANDED`.

### AC-11 · Every written object and link shows its source content, note epoch and unit, read back over MCP

- **Verified by:** for 10 objects and 10 links the Verifier picks itself across the written notes: `get_object` on the
  object, on its `mentioned_in` link's assertion and on each link's assertion, following SPEC-070's assertion format.
- **Passes when:** each object reaches, through its provenance claim, an assertion whose source names the content ID,
  note content ID, epoch and unit of a draft item that made it, and the quote at that byte range of that note equals the
  item's quote; each link's assertion names its source the same way and carries the note run as its Run; this module's hand-off
  adds no value to an object but its name at creation and its aliases, and every other value the object shows is
  SPEC-070's projection, backed by a current assertion.
- **Trace:** `CLAIMS_HANDED` and SPEC-070's `ASSERTION_WRITTEN` of the note runs named by the assertions' Run.

### AC-12 · Processing the same note again commits no new Lake event and calls no model; a new note of the content repeats nothing it already wrote

- **Verified by:** (a) `process` again on every content already `done`; the Verifier counts `sync.sqlite` events
  before and after. (b) The Verifier reprocesses one done content through the stand's test-only reprocess hook (the
  pipeline's `reprocess`, which runs Enrich again and so gives another note in a new epoch), then runs `process` on
  it, and counts events again. The same-note-new-epoch branch (step 4) is not produced on the stand: it is covered by
  an automated regression only.
- **Passes when:** (a) the event count is unchanged; every run ends `unchanged`; no `MODEL_CALL_SENT`, no `LAKE_WRITE`.
  (b) the run is `done` with a new draft kept beside the earlier one; no `OBJECT_CREATED` names an object an earlier
  run created (no declared ref is created a second time); every claim it makes whose key the earlier note's batch
  entered is answered `unchanged`; what the new note no longer claims is withdrawn (the batch is complete, SPEC-070's
  "Withdrawal"), or, when the batch had a refused claim other than `object_in_trash`, nothing is withdrawn and `WITHDRAWAL_SKIPPED
  reason=refused_claims` is logged, with the refused claims counted in `CLAIMS_HANDED`; the events added equal the Lake events of the command's `LAKE_WRITE` events.
- **Trace:** (a) `NOTE_RUN_SKIPPED reason=unchanged`; (b) `NOTE_RUN_STARTED`, `MODEL_CALL_SENT`, `CLAIMS_HANDED`,
  SPEC-070's `WITHDRAWN` or `WITHDRAWAL_SKIPPED`, `NOTE_RUN_FINISHED`.

### AC-13 · The log tells each note run's story and correlates it with what it wrote, and holds no text, name, key or path

- **Verified by:** the Verifier takes three `process` commands (one with several contents) and reads the module's
  stderr, the server's `sync.sqlite` (events and their `client`), and over MCP the assertions of the note runs; then
  searches the logs for every name and quote of the persona's notes, the key's first characters, the key file's name
  and the models file's path.
- **Passes when:** every event carries the command's `run_id`, and every event of this specification about one note its
  `run`; each note run's events lie between its `NOTE_RUN_STARTED` and `NOTE_RUN_FINISHED`, and no two note runs
  overlap; every Lake ID of the command's `LAKE_WRITE` events of a creating tool (`create_object`, `create_type`,
  `create_property`) has its `ObjectCreated` event with `client` `kos-graph/<run_id>`, and every Lake event with that
  client lies between the command's `RUN_STARTED` and `RUN_FINISHED` (the Lake's own objects of a write, such as
  relations, text values, numbers, dates and a property's partner and links, are not compared one by one); every assertion
  created by a note run carries that note run as its Run, and its Lake ID is in that run's `run_writes`; the search
  finds nothing.
- **Trace:** each command from `RUN_STARTED` to `RUN_FINISHED`; inside it each note run from `NOTE_RUN_STARTED` to
  `NOTE_RUN_FINISHED`, in order.

### AC-14 · The enriched notes of the invented persona are processed end to end with real calls and meet the measurement's bar

- **Verified by:** slice 5, once on `openai/gpt-6.1-terra` through OpenRouter (amendment 26 as revised, `DEC-341` as
  revised; about $0.26 for the 17 notes; amendment 22's two fresh stands were the OpenAI account's) *[amendment 26, revised]*: `process` over the N contents the measurement froze as enriched (its list of notes; N is 17
  when all were described), in the measurement's order (document date, then path), with the filled slot and real
  calls; `export` of the N runs scored by the measurement's scorer, or counted by hand as its AC-7 does if the scorer
  refuses the folder; `get_object` on the objects.
- **Passes when:** in the pass, N runs `done` *[amendment 26]*, and each of the 17 contents not enriched ends `skipped` `not_enriched`; found core
  objects at or above the bar of the measurement's report, computed over the same N notes, 0 wrong merges, 0 duplicate
  persons (the owner included); every object and link of the N runs passes AC-11's reading on the Verifier's sample;
  the calls are one a note (two where a retry is counted), plus at most one `second_look` request in a note run that
  holds refused picks, reported apart, and the estimate is then about $0.32 (amendment 28, revision 2, "Requests and
  estimates") *[amendment 28, revision 2, reading]*; every call's cost is recorded and the run's output line
  gives `cost_usd`, at most twice amendment 26's estimate *[amendment 26]*; a person in the app's web page of a meeting sees its
  participants (the repository's check in a real browser).
- **Trace:** `NOTE_RUN_FINISHED result=done` ×N, `MODEL_CALL_SENT` per call.

### AC-15 · A follow-up meeting note naming a known person in another spelling and changing a task's state enriches what exists

*[amendment 28]* The task's pick now merges only when the follow-up's quote names the task by a stored form, or the
item's name has a key of one (amendment 28); a follow-up that words the task differently ~~makes a new task with a pair~~
goes to the second look, and makes a new task with a pair unless the second look restores the merge *[amendment 28, revision 2]*.
When the live second look does not restore the task's pick, AC-15 does not fail on "the Task count by 0" and the
task's state: the new task, its pair and its state are reported as the guard's cost, and every other clause still
holds *[amendment 28, revision 2, reading]*.

- **Verified by:** slice 5: the Verifier places a new invented note of a follow-up meeting in the stand's watched folder
  (outside the repository): it names a person the 17 notes write in Cyrillic, in Latin letters with one consonant
  spelled another common way, and says that a task promised at an earlier meeting is now done. After the pipeline's
  enrichment, `process` on its content; `list_objects` of Person and Task before and after; `get_object` on the person
  and the task; SPEC-070's projection of the task's state.
- **Passes when:** the follow-up's stored `candidates` block holds the known task (offered by its stems, amendment 21)
  and the known person; the Person count grows by 0 for that person and the Task count by 0 for that task; the person
  has the new spelling as an alias; both notes' reference dates resolved to days (the follow-up's later than the
  earlier meeting's); the known task's current state is the new one, its assertion's source the follow-up note's
  content with its epoch and unit, and an earlier state, where the earlier notes gave one, stays in history; one new
  Meeting with a `records` link from the follow-up content when Enrich typed the follow-up `meeting_notes` (open
  question 11), else none.
- **Trace:** `MATCHES_DECIDED` with the person `by_rule` or `by_model`, `CLAIMS_HANDED`, `NOTE_RUN_FINISHED result=done`.

### AC-16 · The server starts, feeds and restarts the graph child when it is enabled, and starts nothing when it is not

Week 51 (slice 6), outside product task `T-315`'s acceptance; AC-17 likewise.

- **Verified by:** slice 6: the stand started with `GRAPH_ENABLED=true`, then a new invented note placed in the watched
  folder; `kill -9` of the child during a run; the stand without the variable.
- **Passes when:** `READY_VALIDATED child=graph` within 30 s of its `SPAWN`; the new note's run is `done` with no
  command typed; after the kill the supervisor starts the child again within its backoff and the interrupted note's run
  completes with no object created twice (SPEC-070's refs and the index, step 12); without the variable no child is spawned and
  `GRAPH_DISABLED` is logged; search and the pipeline behave as before.
- **Trace:** `SPAWN`, `READY_VALIDATED`, `SERVICE_READY`, `GRAPH_NOTE_SENT`, `NOTE_QUEUED`, `NOTE_RUN_FINISHED`, `CHILD_EXIT`,
  `GRAPH_RECONCILE_STARTED`, `GRAPH_RECONCILE_FINISHED`.

### AC-17 · The child gets nothing of the server but its listed environment and answers only its token on loopback

- **Verified by:** slice 6: the server's `STEP_ENVIRONMENT` lines and the child's process environment (`ps eww`); a
  request to the child without the token and one to its port on another address.
- **Passes when:** the child's environment holds exactly the names of "Fed by the server"; the request without the token
  is 401; nothing listens on an address other than `127.0.0.1`.
- **Trace:** `STEP_ENVIRONMENT` names for the graph child's steps.

### AC-18 · A cross-script alias of another name is refused, a real transliteration is kept, and a note without a document date is ordered by its file's date *[amendment 25]* *[amendments 25–26, reading]*

*[amendment 28]* Run again under AC-20 (v): note C names the client in full ("Ерлан Сатпаев"); its surname-only form
is shown there as amendment 28's first known limit, with and without a second look's "same" *[amendment 28, revision 2]*.
Its injected runs (i), (ii) now run with a stand models file naming the `extract_graph` job and a `text` egress rule
with `sources = "all"`, and keep their outcomes; (iii) is a real run on a file without the job and keeps
`model_not_configured` *[amendment 28, revision 2, reading]*. SPEC-074 AC-19, which takes AC-18 (i), reads it the same way.

- **Verified by:** with checking on, on a stand with the owner recorded, invented notes in the shape of the meetings
  stand's, enriched by the stand's pipeline on `z-ai/glm-5.3` (SPEC-069 amendment 26): note A, a meeting with the
  client "Ерлан Сатпаев", with no date anywhere in its text or title, its file's modification time set to 2026-11-24
  before the pipeline reads it; note B, dated 1 December 2026, naming the client "Erlan Satpaev", the accountant
  "Ерлан Сатбаев" and "Асель Кенжебаева"; note C, dated 2 December 2026, naming "Сатпаев"; note D, any later note.
  (i) `process --content-id` B, then A, then C, in that order, with injected answers: B's declares the new person
  "Ерлан Сатбаев" with the aliases "Erlan Satpaev", "Yerlan Satbaev", "Yerlan Satbayev" and "E. Satbaev", and the new
  person "Асель Кенжебаева" with the aliases "Asel Kenjebaeva" and "Asel Kenzhebayeva"; A's names "Ерлан Сатпаев" new;
  C's picks A's person for "Сатпаев". (ii) Then note D, whose injected answer has an item "Erlan Satpaev" picking
  Сатбаев's label. (iii) On a new stand of its own holding only A, B and C, with a models file without the
  `extract_graph` job: `process --all`. (iv) `index check` on a copy of the first stand's store into which the Verifier
  wrote, with SQL, the alias "Erlan Satpaev" on Сатбаев. Then `list_objects` of Person and `get_object` on each.
- **Passes when:** (i) exactly two Persons hold these names, Ерлан Сатпаев and Ерлан Сатбаев, with no pair and no form
  of the other; Сатбаев's aliases are "Yerlan Satbaev", "Yerlan Satbayev" and "E. Satbaev", never "Erlan Satpaev",
  which B's draft keeps under `alias_refused` as `{form, reason: script_mismatch}`, counted
  `aliases_script_refused=1`; Асель Кенжебаева has both her aliases; C enriches A's person; (ii) the pick of Сатбаев
  is not taken and the item enriches Ерлан Сатпаев by the rule (its Latin key equals his), who gains the alias
  "Erlan Satpaev"; the Person count is unchanged, no pair is made and no form is added to Сатбаев; (iii) every run
  ends `not_done` `model_not_configured` with no call, and `NOTE_RUN_STARTED` runs A (by its file's date, 24
  November), then B, then C; (iv) the check's line lists that one alias, it exits 0 and leaves the copy's SHA-256
  unchanged. **Real half:** in the next real round the persona bar holds with the guard built (SPEC-074 AC-13: at
  least 40 of 45, 0 wrong merges, 0 duplicate persons).
- **Trace:** `MATCHES_DECIDED aliases_script_refused=1`, `NOTE_RUN_STARTED` in the order above, `INDEX_CHECKED`.

### AC-19 · A note is sent only when the models file's egress rule allows its source *[amendment 27]*

*[amendment 28, revision 2, reading]* Unchanged: its runs drive the real request code with a scripted transport. An injected run is now judged by
the same rule (amendment 28, revision 2), which AC-20 (i-d) and (i-e) show.

- **Verified by:** with the model transport scripted (the module's real request code, a stand-in for the HTTP
  transport, no network), on two invented notes N1 and N2: a models file whose egress rule for the job's provider
  has `sources = "listed"` and lists only N1's source digest; then the same file with `sources = "all"`; then, on the
  owner's layer, an owner rule (with `models` and `recorded`) listing only N1, and the same with `sources = "all"`;
  a listed entry for N1 limited to `pages = [1]`; `process --again --content-id N1 --content-id N2` for each file
  after the first (the model and the egress decision are not part of the shortcut) *[amendment 27, reading]*, and a `types apply` whose
  backfill would read N2 under the listed file. Then the leak case *[amendment 27, reading]*: on a fresh store, N2 processed under
  `sources = "all"` (its answer naming a person found only in N2), the file then narrowed to list only N1, and
  `process --again --content-id N1`, whose scripted answer names that person as new; and a backfill of N1 under the
  narrowed file. `extract_graph_allows` is also called directly
  with an invalid file and with a job no longer configured.
- **Passes when:** under the listed rule N1's run sends its request and is `done`, N2's run is `not_done`
  `egress_not_allowed` with no request (the transport records none) and no Lake event, and the command exits 7; under
  `sources = "all"` both are `done`; the owner's layer gives the same two results; the page-limited entry gives N1
  `egress_not_allowed`; the backfill of N2 under the listed rule ends `not_done` `egress_not_allowed` with no request;
  the direct calls answer `refused` with the file's first reason and `model_not_configured`, and never raise. Direct
  calls *[amendment 27, models-file review]*: a `text` rule with `sources = "all"` asked with `material="transcripts"` gives `egress_not_allowed`;
  a `transcripts` rule listing the digest gives `allowed`, on a local provider too; a malformed digest (uppercase, or
  63 characters) gives `refused: field_type_invalid`; a content ID valid in form but not listed gives
  `egress_not_allowed`; ~~a speech note processed by `process` ends `skipped reader_not_supported` with no egress call
  (no `EGRESS_REFUSED`, the models file not consulted for it)~~ a speech note processed by `process` under a file with no
  `transcripts` rule ends `skipped` `transcripts_not_allowed` with `EGRESS_REFUSED material=transcripts` and no request
  (amendment 34, AC-27) *[amendment 34]*. No log
  line holds a source digest other than the content IDs already logged. In the leak case, N1's stored candidate block
  and the request body hold no name or alias whose form came from N2, `BLOCKS_FILTERED objects_withheld` is at least 1,
  and N1's item enriches N2's person by the rule after the call (the Person count unchanged); N1's backfill `known`
  block holds nothing from N2 either *[amendment 27, reading]*. Also in the leak case: an open model entry proposed
  only from N2 (in N2's run under `all`) and a rejected entry whose forms all came from N2 are absent from N1's staged
  `pending` and `do_not_propose` blocks under the narrowed file, a pack entry is present, and `BLOCKS_FILTERED
  entries_withheld` is at least 2 *[amendment 27, second look]*.
- **Trace:** `NOTE_RUN_STARTED`, `EGRESS_REFUSED reason=egress_not_allowed`, `NOTE_RUN_FINISHED result=not_done
  reason=egress_not_allowed`, no `MODEL_CALL_SENT` for N2.

### AC-20 · A model's merge into a known object is taken only when the item's quote names that object or the second look confirms it with a quote found in the note, persons in an inflected quote still merge (*[amendment 33]*: by code where the store holds the fuller name, else through the second look), and the bar holds *[amendment 28]* *[amendment 28, revision 2]* *[amendment 28, revision 3]*, and a form a second look stored never lets code merge *[amendment 28, revision 4]*

*[amendment 28, revision 2]* Revised in place for revision 2. Cases (i)–(vi) are injected; (vii) replays the
recorded answers with the second look live; (viii) is the real half. Pair IDs are `P1`, `P2`, … in answer order, so a
`second_look:` answer can be written before the run. Every injected case runs with `KOS_MODELS_CONFIG` naming the
stand's models file, whose `extract_graph` job has a `text` egress rule for the `synthetic` layer with `sources =
"all"` unless the case says otherwise, so each run logs `EGRESS_DECIDED injected=1` and its blocks and passages go
through the egress path a real run takes *[amendment 28, revision 2, reading]*.

*[amendment 28, revision 3]* Revised in place for revision 3: a merge the second look restored records its forms as a
direct merge does. (ii-b), (iv-b), (v-b) and (vi-b) now expect that; (ii-c) is new; (vii) and (viii) run again with
revision 3 built, on fresh stands.

*[amendment 28, revision 4]* Revised in place for revision 4: a form a second-look merge stored is a hint. (ii-c) now expects history B's B2
to go to the second look; (ii-d), (ii-e), (ii-f), (iv-c) and (iv-d) are new; (ii-b), (iv-b) and (v-b) also check that
their stored form is a hint row; (v) runs again; (vii) and (viii) run again on fresh stands with revision 4 built, the
Flash ones on the models file with temperature 0 and the provider order Wafer then DeepInfra.

- **Verified by:** (i)–(v) with checking on, on a stand with the owner recorded, invented notes enriched by the
  stand's pipeline and processed with `--content-id` in the order given, with injected answers. Before each pick the
  Verifier reads the note's stored candidate block and confirms that the picked object is offered under the label
  used (by a probe, an empty answer file that ends `schema_failed`, or after the run). A variant marked "on a copy"
  runs on a copy of the stand as it stood before that note.
  (i) **The Grok case.** Note G1 says "Grok-бот дайджеста рынка присылает сводку каждое утро."; its answer makes
  the new product "Grok-бот дайджеста рынка". Note G2 holds the line "Grok-бот дайджеста рынка опять молчит с утра."
  (so the block offers the known product) and, apart from it, the chat lines "Grok: у этого ноутбука нет
  вентилятора, он тихий." and "Grok: держи его на подставке."; its answer has two product items named "Grok", one
  quoting each chat line, both with `match` the known product's label. (i-a) G2's `second_look:` answer is
  `{"pairs":[{"id":"P1","same":false},{"id":"P2","same":false}]}`. (i-b) On a copy, it is
  `{"pairs":[{"id":"P1","same":true,"quote":"Grok-бот дайджеста рынка присылает сводку каждое утро."},{"id":"P2","same":true}]}`
  (P1's quote is G1's text, not G2's; P2 has no quote). *[amendment 28, revision 2, reading]* (i-c) **A conflict.** On a copy, it is
  `{"pairs":[{"id":"P1","same":false},{"id":"P2","same":true,"quote":"Grok: держи его на подставке."}]}`.
  (i-d) **Egress on passages.** On a copy: note G0 says "Grok-бот дайджеста рынка снова прислал сводку с
  опозданием."; its answer names the product "Grok-бот дайджеста рынка" with `match: new` (a rule hit by name). Then
  the stand's models file is narrowed to list only G1's and G2's sources, and G2 runs as in (i-a). (i-e) **No silent
  pass.** On a copy, G2 as in (i-a) with `KOS_MODELS_CONFIG` unset, and again with a models file without the
  `extract_graph` job. (i-f) **No credit in the second look.** On a copy, `KOS_GRAPH_FAULT=quota_at:2` and
  `process --passes single --content-id G2` with G2's answer as one single-run answer and (i-a)'s `second_look:` file.
  (i-g) **A failed call.** On a copy, with the model transport scripted as in AC-19 (the real request code, a
  stand-in for the HTTP transport), G2 with (i-a)'s extraction answers and `--live-pass second_look`, the transport
  answering the second-look request with 403; on another copy, timing out on every attempt. Then, after (i-a), note
  G3 says "Grok снова советует подставку"; its answer names the product "Grok" with `match: new`.
  (ii) **Merges that must stay.** Note P1 makes the new person "Динара"; note P2 says "Веду вместе с Динарой
  Сапаровой."; its answer's person "Динара Сапарова" picks her label. Note O1 makes the new organization "Атлас
  Логистик"; note O2 says "Перевели склад в Атлас Логистик."; its answer's organization "Атлас" picks that label.
  Neither has a `second_look:` file. (ii-b) **A paraphrased task the second look restores.** Note K1 says "Подготовить
  квартальный отчёт для банка — до конца месяца."; its answer makes the new task "Подготовить квартальный отчёт для
  банка". Note K2 says "Квартальный отчёт для банка — за мной. Отчёт для банка соберу к пятнице, цифры возьму у
  бухгалтерии."; its answer's task "Собрать отчёт для банка", quoting "Отчёт для банка соберу к пятнице", picks that
  task's label. Its `second_look:` answer is
  `{"pairs":[{"id":"P1","same":true,"quote":"Квартальный отчёт для банка — за мной."}]}`.
  (ii-c) **One history, whichever path merged** *[amendment 28, revision 3]*. Note B0 says "Сетью в офисе занимается
  Бекзат Омаров."; its answer makes the new person "Бекзат Омаров" (`match: new`, no alias). The stand is then copied:
  history A runs on the stand, history B on the copy. Note B1 says "Бекзат Омаров прислал схему стойки. Бекзат: схему
  выложил в папку."; its answer has the person "Бекзат" (no alias) picking his label. In A the item quotes "Бекзат
  Омаров прислал схему стойки.": his name stands in the quote, so the pick is a direct model merge. In B it quotes
  "Бекзат: схему выложил в папку.", which holds no form of him, and B1's `second_look:` answer is
  `{"pairs":[{"id":"P1","same":true,"quote":"Бекзат Омаров прислал схему стойки."}]}`. Then, in both histories, note B2
  says "Бекзат: роутер перезагрузил, всё работает."; its answer, the same file in both, has the person "Бекзат",
  quoting that line and picking his label, with no `second_look:` file. After each history's B1 is handed off, the
  Verifier reads Бекзат Омаров over MCP with `get_object`, and his `mentioned_in` assertion of B1's run, as AC-11 does.
  Before each later note the Verifier confirms by a probe that its block offers Бекзат Омаров, and under which label
  *[amendment 28, revision 4]*.
  (ii-d) **A hint, asked again** *[amendment 28, revision 4]*. On two copies of history B as it stands after B1, B2 runs as
  in (ii-c) but with a `second_look:` answer: (ii-d-1) `{"pairs":[{"id":"P1","same":false}]}`; (ii-d-2)
  `{"pairs":[{"id":"P1","same":true,"quote":"Бекзат: роутер перезагрузил, всё работает."}]}`.
  (ii-e) **Mixed provenance: a hint backed by code** *[amendment 28, revision 4]*. On a copy of history B after B1, note
  B3 says "Бекзат Омаров приедет в субботу."; its answer has the person "Бекзат" (no alias), quoting that sentence and
  picking his label: his name stands in the quote, so it is a direct model merge. Then B2 runs as in (ii-c), with no
  `second_look:` file.
  (ii-f) **A hint-only rule hit with no pick** *[amendment 28, revision 4]*. Note B4 says "Бекзат: кабель в серверной
  заменил."; its answer has the person "Бекзат" (no alias), quoting that sentence, with `match: new`; no `second_look:`
  file. It runs on a copy of history A after B1 and on a copy of history B after B1. (ii-f-2) *[amendment 28, revision 4, reading]* On another copy of
  history B after B1, B4 with `{"pairs":[{"id":"P1","same":true,"quote":"Бекзат: кабель в серверной заменил."}]}`.
  (iii) **The rule layer's evidence.** Note T1 makes the new person "Тимур Ахметов" with the alias "Тимур"; note T2
  says "Тимур звонил утром. Он обещал прислать отчёт до пятницы."; its answer's person "Тимур", quoting only the
  second sentence, picks his label.
  (iv) **The owner.** Note Q1 says "Напишите мне до пятницы, что решили. Руководитель проекта утвердил план."; its
  answer has the person "мне" picking `K-0000`, and the person "Руководитель проекта" with the owner's name among its
  aliases, quoting the second sentence, picking `K-0000`; no `second_look:` file. (iv-b) On a copy, Q1 again with
  `{"pairs":[{"id":"P1","same":true,"quote":"Руководитель проекта утвердил план."}]}`.
  (iv-c) **The owner's hint form** *[amendment 28, revision 4]*. On a copy of the stand after (iv-b), note Q2 says
  "Руководитель проекта согласовал бюджет."; its answer has the person "Руководитель проекта" (no alias), quoting that
  sentence and picking `K-0000`; no `second_look:` file. (iv-d) On another such copy, Q2 with
  `{"pairs":[{"id":"P1","same":true,"quote":"Руководитель проекта согласовал бюджет."}]}`.
  (v) AC-8 and AC-18 run again in full with revision 2 built (and again with revision 4 built *[amendment 28, revision 4]*). AC-18's note C is written so that it names the client
  in full ("Ерлан Сатпаев") and its item quotes that, its role unchanged. Then, once more, on a copy of that stand,
  C's surname-only form as AC-18 first wrote it ("Сатпаев"), with no `second_look:` file. (v-b) On another copy, the
  surname-only C with a `second_look:` answer whose "same" quotes C's sentence that holds "Сатпаев".
  (vi) **The backfill.** On a stand where a new type `concept` was applied (as in SPEC-074 AC-13), the known concept
  "Удержание клиентов по когортам" exists. A backfill note says "Санжар обещал прислать когорты удержания за 3 месяца
  до 14 ноября."; its backfill answer (`types apply --answer-dir`) has the concept "когорты удержания", quoting that
  sentence, picking the known concept's label. (vi-a) The folder has no `<content hex>.second_look.json`. (vi-b) On a
  copy, it holds `{"pairs":[{"id":"P1","same":true,"quote":"прислать когорты удержания за 3 месяца"}]}`.
  (vii) **The measurement on recorded answers, with the second look live.**
  1. *The counterfactual, no model call*, as revision 1 had it: over the stores of the three stands of the
     measurement (Terra staged round 3 `stand-a3`, Terra single round 3 `stand-c3`, Flash staged without reasoning
     `T-322`'s stand), read-only. Every draft item `enriched` with layer `model` into an object that has forms from
     earlier runs is taken. Its forms are the `idx_keys` rows whose run started before the item's run
     (`run_runs.started_at`), and those of no note run (the owner's). Its quote is `quote_at_range`, else `quote`.
     The Verifier applies the built module's own `mergeguard.refuses` and the owner's guard (exemption (b)), not a
     script of its own. Per stand it reports the merges, the exempt ones by reason, the judged ones, and the refused
     ones by type and by run kind (full run or backfill), item by item. This is the list of code-refused merges
     (9 / 12 / 11).
  2. *The replay.* For each of the three stands, a fresh stand is built from the same 17 note content IDs as AC-14's
     (the pipeline store seeded from the same frozen instance, since Enrich is not deterministic). Each is set up with
     that stand's own models file: Terra through OpenRouter with the provider `openai` pinned for a3 and c3, `T-322`'s
     Flash file for Flash. Checking is on. Each recorded full run of the 17 contents is run again in its started order
     with `process --content-id C --passes <its mode> --answer-file … --live-pass second_look` (`--again` for a content
     already processed). Its answers are the message contents of the stored answer bodies (`draft_calls`; a staged
     run's per pass, `STAGE:FILE`, by `draft_calls.stage`).
     - Labels are translated as revision 1 set out *[amendment 28, reading N-5]*. Before a replayed run, each recorded
       label other than `K-0000` and `M-REC` is rewritten to the label the replay's block gives the object of the same
       type and name as the object it named in the recorded run (`given.labels`, then `idx_objects`; a name never
       changes, `DEC-332`). The block comes from a probe, a run with an empty answer file. The probe ends
       `schema_failed` before the second look, so it makes no call. A label with no such object, or with two, is left
       as it was, and that note is reported **divergent**; so is a note whose answer then fails the schema check.
     - Fills and backfills are not replayed. The one backfill refusal of a3 (the concept) is named as not covered.
       Each replay runs at the registry of its recorded run (`run_runs.registry_version` and `registry_release`). The
       three stands' full runs all ran before any apply, at release 0, so the fresh stands need no release, and no
       replayed answer names an applied type; a recorded run at another release makes its note divergent *[amendment 28, revision 2, reading]*.
     - Before the run the Verifier states the cost estimate per stand. After it, the actual cost from `stages_json`'s
       `second_look` passes. The Architect's estimate is about $0.04 for a3, $0.06 for c3 and $0.002 for Flash, at
       most $0.20 in all *[amendment 28, revision 2, reading]*.
  3. *[amendment 28, revision 4]* *With revision 4 built*, step 2 runs again on three fresh stands built by the same
     recipe (frozen instance, 17 notes, 0 Enrich calls, the Lake marked while empty, the owner recorded). a3 and c3 run
     on Terra as above. The Flash replay runs on `T-322`'s models file as the product session set it on 2026-12-04
     (`models-flash-wafer-t0.toml`: DeepSeek V4.1 Flash, reasoning off, temperature 0, provider order Wafer then
     DeepInfra, no fallbacks), so its second look is live on that provider. Step 1's counterfactual is not run again:
     its stores predate revision 2 and hold no hint row. A Flash replay whose second-look calls fail as
     `rate_limited` after the transport's retries is rebuilt and run once more; if it still cannot measure the second
     look, it is reported as not measured, with the rest of its figures. *[amendment 28, revision 4, reading]* A replay not measured leaves this criterion open, neither passed nor failed; the task does not close on it without the owner's word.
     - Cost estimate before the run: about $0.012 for a3, $0.016 for c3 and $0.002 for Flash, at most $0.10 in all.
  (viii) **The real half** (not the Architect's or the Verifier's to skip): three runs on
  `deepseek/deepseek-v4.1-flash` with reasoning off (`T-322`'s models file ~~)~~, since revision 4 the file of (vii) 3:
  temperature 0, provider order Wafer then DeepInfra *[amendment 28, revision 4]*), with the second look live as in any
  real run. Each runs on a fresh stand ~~or with `--again`~~ with revision 4 built *[amendment 28, revision 4]*, over the 17 persona notes, and is scored with the same
  scorer. The extraction's cost is estimated before (about $0.009 a run at `T-322`'s recorded spend) and stays under
  $0.05 in all; the second look's calls come on top and are estimated and reported apart. *[amendment 28, revision 4]* A
  run in which any note run ends `not_done` `model_unavailable` is not scored: it is run again on a freshly built stand,
  at most three attempts per run within the $0.05, and otherwise reported as not measured. *[amendment 28, revision 4, reading]* A run not measured leaves (viii) open, neither passed nor failed; the task does not close on it without the owner's word.
- **Passes when:**
  - (i) In both variants, G2's first item is `unsure`: a new product "Grok" with exactly one `possibly_same_as`, to
    "Grok-бот дайджеста рынка". Its second item is `enriched` layer `rule` into that new "Grok", with no second pair.
    Both items keep `merge_refused` with the known product's object ID and `second_look` with outcome `refused`: the
    reasons are `not_same` and `not_same` in (i-a), and `quote_not_found` and `no_quote` in (i-b).
    `merges_unquoted=2`, `second_look_asked=2`, `second_look_same=0`, `second_look_refused=2`, `by_second_look=0`.
    The stored `pairs` block shows two pairs, both under the known product's label, each with G1's sentence as its
    `known from` passage. The Product count grows by exactly 1. "Grok-бот дайджеста рынка" has no alias "Grok", and its
    forms are unchanged. G3's item enriches the new "Grok" by the rule, not the known product. *[amendment 28, revision 2, reading]*
  - (i-c) G2's first item is as in (i-a). Its second is `unsure`: a new product with pairs to the known product and
    to the first item's new "Grok". Its `second_look` has `same: true`, `quote_found: true` and outcome `conflict`, and
    it keeps no `merge_refused`. `merges_unquoted=2`, `second_look_same=1`, `second_look_refused=1`,
    `by_second_look=0`. The Product count grows by 2, and the known product's forms are unchanged.
  - (i-d) G2's run logs `EGRESS_DECIDED scope=listed injected=1`. Its `pairs` block shows G1's sentence as the known
    product's only passage, and not G0's, with `SECOND_LOOK_ASKED passages_withheld=1`. The outcomes are (i-a)'s.
  - (i-e) G2's note run ends `not_done` `model_not_configured` both times, with no complete draft, no index change,
    no `EGRESS_DECIDED` and no `SECOND_LOOK_ASKED`.
  - (i-f) G2's note run ends `not_done` `quota_exhausted`, with no complete draft and no new product. Its
    `draft_calls` hold two rows, the second with `stage=second_look`. The command exits 8 with one
    `MODEL_QUOTA_EXHAUSTED`.
  - (i-g) Both pairs are `refused` with reason `call_failed`, and the outcomes are (i-a)'s. The note run is `done`, the
    log holds `MODEL_CALL_FAILED stage=second_look`. The stop after two refused runs (amendment 26) is shown by a named automated test with two contents whose second looks both get 403, not by this one-content case *[amendment 28, revision 2, second reading]*.
  - (ii) P2's item is `enriched` layer `model` into "Динара" (the Person count unchanged, "Динара Сапарова" now her
    alias) and O2's into "Атлас Логистик". Both have `merges_unquoted=0` and `second_look_asked=0`, and there is no
    `SECOND_LOOK_ASKED`. An automated test shows P2's case refused with `MERGE_ENDING = 0`. *[amendment 33]* Since
    amendment 33, P2's case goes to the second look ("Динара" is a one-word form anchored in no fuller name): with no
    `second_look:` file it is `unsure`, a new Person with one pair to "Динара", cause `form_weak`, `no_answer`; O2's
    outcome is unchanged ("Атлас Логистик" stands whole).
  - (ii-b) K2's item is `enriched` layer `second_look` into K1's task, with no `merge_refused`. Its `second_look` has
    `same: true`, `quote_found: true`, `inside_item_quote: false` and outcome `merged`. The Task count is unchanged,
    ~~and the task's forms are unchanged (no alias "Собрать отчёт для банка").~~ and the task gains exactly one form,
    the alias "Собрать отчёт для банка", as a direct merge's name would be added: K2's item's `alias_forms` holds it,
    and its `idx_keys` row names K2's run *[amendment 28, revision 3]*. `merges_unquoted=1`,
    `second_look_asked=1`, `second_look_same=1`, `by_second_look=1`. The stored `pairs` block shows K1's sentence as
    the task's passage. The export's `merged_by` is `second_look`. That `idx_keys` row is a hint row (`hint_rows`) *[amendment 28, revision 4]*.
  - (ii-c) *[amendment 28, revision 3]* B1's item is `enriched` into Бекзат Омаров in both histories: in A with layer
    `model`, `merges_unquoted=0` and `second_look_asked=0`; in B with layer `second_look`, `second_look` outcome
    `merged`, `inside_item_quote: false`, `merges_unquoted=1`, `second_look_same=1` and `by_second_look=1`. In both:
    - B1's item has `alias_forms` `["Бекзат"]`; Бекзат Омаров's forms after B1 are his name and the alias "Бекзат",
      whose `idx_keys` row names B1's run; `get_object` shows the alias "Бекзат";
    - his `mentioned_in` assertion of B1's run names B1's content, note content ID, epoch and unit, and carries the
      item's quote as that history's answer gave it; in B the draft item also keeps the "same" quote in `second_look`.
    ~~B2's item is, in both histories, `enriched` layer `model` into Бекзат Омаров and not judged (exemption (a), as
    (iii)'s T2), with `merges_unquoted=0`, `second_look_asked=0` and no `SECOND_LOOK_ASKED`. B2's decision, layer,
    object ID and `alias_forms` are the same in A and B, and in both the Person count after B2 equals the count after
    B0.~~ *[amendment 28, revision 4]* The alias row "Бекзат" is strong in A and a hint row in B. B2's `HINT_FORMS_READ` in B counts one
    more form and one more object than in A (the stand may hold other cases' hint rows).
    - In A, B2's item is `enriched` layer `model` into Бекзат Омаров and not judged (exemption (a), as (iii)'s T2), with
      `merges_unquoted=0`, `merges_hint_only=0`, `second_look_asked=0` and no `SECOND_LOOK_ASKED`. The Person count after
      B2 equals the count after B0.
    - In B, B2's pick is refused by code with the cause `alias_hint` and asked as `P1` (`SECOND_LOOK_ASKED pairs=1
      hint_pairs=1`). The stored `pairs` block shows Бекзат Омаров with the alias "Бекзат" and B0's sentence as his only
      passage (B1's item, of layer `second_look`, is not shown). B2's item is `unsure`: a new Person "Бекзат" with exactly
      one `possibly_same_as`, to Бекзат Омаров. It keeps `merge_refused` `{object_id: his, reason: "alias_hint"}` and
      `second_look` with cause `alias_hint`, outcome `refused` and reason `no_answer`. `merges_unquoted=1`,
      `merges_hint_only=1`, `second_look_asked=1`, `second_look_refused=1`, `by_rule=0`. The Person count after B2 is one
      more than after B0. His forms are unchanged.
  - (ii-d) *[amendment 28, revision 4]* In (ii-d-1) B2's item is as in (ii-c)'s history B, with reason `not_same`. In (ii-d-2) it is `enriched`
    layer `second_look` into Бекзат Омаров, with no `merge_refused`. Its `second_look` has cause `alias_hint`, `same:
    true`, `quote_found: true`, `inside_item_quote: true` and outcome `merged`. Its `alias_forms` is empty (he has
    "Бекзат" in a row). `merges_unquoted=1`, `merges_hint_only=1`, `second_look_same=1`, `by_second_look=1`. The Person
    count and his forms are unchanged.
  - (ii-e) *[amendment 28, revision 4]* B3's item is `enriched` layer `model` into Бекзат Омаров, `merges_unquoted=0`, with `alias_forms`
    `["Бекзат"]`. After B3's hand-off he has two `idx_keys` rows of the key "бекзат": B1's (a hint row) and one naming
    B3's run (strong). `get_object` shows the alias "Бекзат" once, and B3's hand-off logs no `ALIAS_ADDED` for him. *[amendment 28, revision 4, reading]* The batch
    declares no alias for him and B3's `aliases=0`; B2's stored block lists "Бекзат" once among his aliases. Then
    B2's `HINT_FORMS_READ` counts the same `forms` as (ii-c)'s B2 in history B and one `objects` fewer. B2's item is `enriched` layer `model` and not judged (exemption
    (a)), with `merges_unquoted=0`, `merges_hint_only=0`, `second_look_asked=0` and no `SECOND_LOOK_ASKED`.
  - (ii-f) *[amendment 28, revision 4]* In A, B4's item is `enriched` layer `rule` into Бекзат Омаров, with `merges_unquoted=0`. In B, B4's
    stored block offers him (by the hint form in the text), and the item is asked as `P1` under that label
    (`hint_pairs=1`). It is `unsure`: a new Person "Бекзат" with exactly one `possibly_same_as` to him, `merge_refused`
    with reason `alias_hint`, `second_look` cause `alias_hint` and reason `no_answer`. `by_rule=0`, `merges_unquoted=1`,
    `merges_hint_only=1`, `second_look_asked=1`.
    (ii-f-2) *[amendment 28, revision 4, reading]* B4's item is `enriched` layer `second_look` into Бекзат Омаров, never layer `rule`, with cause
    `alias_hint`, outcome `merged`, no `merge_refused` and no pair. Its `alias_forms` is empty, his `idx_keys` rows
    and `hint_rows` are unchanged (no second row of "Бекзат"), and the Person count is unchanged. `by_rule=0`,
    `by_second_look=1`, `merges_hint_only=1`.
  - (iii) T2's item is `enriched` layer `model`, not judged, with `merges_unquoted=0`.
  - (iv) "мне" enriches `K-0000`. "Руководитель проекта" is `unsure`: a new Person with one `possibly_same_as` to the
    owner, the owner's name kept out of its aliases, and the owner's forms unchanged by this item (the first item, "мне", is
    exempt by name and adds its form as before amendment 28) *[amendment 28, acceptance N1]*. `merges_unquoted=1`,
    `second_look_asked=1`, `second_look_refused=1`, reason ~~`answer_invalid` (the empty injected answer)~~ `no_answer`
    (no second-look answer was given; no request was made) *[amendment 28, revision 2, reading]*.
  - (iv-b) "Руководитель проекта" is `enriched` layer `second_look` into `K-0000`, not `owner_guard`. The Person count
    ~~and the owner's forms are~~ is unchanged. The owner's forms after Q1 are those case (iv) leaves plus "Руководитель
    проекта" (one script with his name, held by no other object), whose `idx_keys` row names Q1's run; the owner's name
    among the item's aliases is already his and is not added again, and the item keeps no `aliases_dropped`. No other
    object of the stand holds an owner form (his name, his recorded pronoun, or a form Q1 added), and no item of Q1
    decided into another object keeps one in its `alias_forms` *[amendment 28, revision 3]*. The row of "Руководитель
    проекта" is a hint row *[amendment 28, revision 4]*.
  - (iv-c) *[amendment 28, revision 4]* Q2's pick is not admitted by name (the owner's guard reads his strong forms), so the owner's guard
    refuses it. The item reaches the owner only through his hint form, so it is asked as `P1` under `K-0000`
    (`hint_pairs=1`). It is `unsure`: a new Person "Руководитель проекта", layer `owner_guard`, with one
    `possibly_same_as` to the owner, `merge_refused` `{object_id: the owner, reason: "alias_hint"}`, and `second_look`
    with cause `alias_hint` and reason `no_answer`. `owner_guard=1`, `merges_unquoted=1`, `merges_hint_only=1`,
    `second_look_asked=1`, `second_look_refused=1`. The owner's forms are unchanged. Under revision 3 the same item was
    admitted by name and merged into the owner with no question.
  - (iv-d) *[amendment 28, revision 4]* Q2's item is `enriched` layer `second_look` into `K-0000`, with cause `alias_hint` and outcome `merged`.
    `owner_guard=0`, `merges_hint_only=1`, `by_second_look=1`. The Person count and the owner's forms are unchanged.
  - (v) AC-8 and AC-18 pass as written, with `merges_unquoted=0` in every run of theirs. Any AC-8 case whose outcome
    the guard changes is reported item by item and must be what amendment 28 says; such a run is exempt from the
    `merges_unquoted=0` above *[amendment 28, reading N-6]*. In the copy, C's surname-only item is `unsure`: a new
    Person "Сатпаев" with one `possibly_same_as` to Ерлан Сатпаев, with `merges_unquoted=1` and
    `second_look_refused=1`, reason `no_answer` *[amendment 28, revision 2, reading]* (amendment 28's first known limit, shown, not hidden).
    With revision 4 built the outcomes are the same, with `merges_hint_only=0` in every run: these cases store no form by a
    second look before a later note uses it *[amendment 28, revision 4]*.
  - (v-b) C's surname-only item is `enriched` layer `second_look` into Ерлан Сатпаев, ~~and no form "Сатпаев" is added.~~
    and he gains the alias "Сатпаев" (one script with his name, held by no other object, Сатбаев included), as a direct
    merge would add it *[amendment 28, revision 3]*. That row is a hint row *[amendment 28, revision 4]*.
  - (vi) In (vi-a) the backfill's item is `unsure` with one pair to the known concept, `merge_refused` kept, reason
    `no_answer` *[amendment 28, revision 2, reading]*, and `NOTE_RUN_FINISHED` and the run's counts (revision 2's "Counts") carry
    `merges_unquoted=1`, `second_look_asked=1`, `second_look_refused=1`.
    In (vi-b) it is `enriched` layer `second_look` into the known concept, with `second_look_same=1`. Like any
    backfill merge into an object that existed before the apply, it adds no form: its `alias_forms` is empty and the
    concept's forms are unchanged (SPEC-074, `aliases_not_added`) *[amendment 28, revision 3]*.
  - (vii) Step 1's counts match the Architect's (refused 9 / 12 / 11, no Person, the Flash "Grok" among them), or
    each difference is explained item by item. On each replay the Verifier reports:
    1. the replay's code-refused picks, each matched to step 1's list by note and item name, or named as new or
       missing with its cause (an earlier restoration, or a divergent note);
    2. for each, the second look's answer: same or not, the quote found, `inside_item_quote`, the outcome;
    3. the gold's verdict on each pick: correct merges restored, correct merges still apart, wrong merges kept apart,
       wrong merges restored;
    4. the scorer's figures over the replay's latest full runs, divergent notes listed. The scorer counts wrong merges
       by `resolved_to`, whatever the layer; its `merges_by_model` column counts layer `model` only, so `by_second_look`
       is reported beside it;
    5. the second look's calls, tokens and cost per stand and per note.

    It passes when, on the Flash replay, neither "Grok" item is merged into "Grok-бот дайджеста рынка" (each is
    `refused` or a `conflict`). No replay has a wrong merge: the scorer's wrong merges are 0, and no restored pick is
    one the gold calls wrong. Each replay holds at least 40 of 45 core objects and 0 duplicate persons, the owner
    included. A miss or a duplicate person in a divergent note is traced to its label *[amendment 28, revision 2, reading]*: it fails this criterion
    when it comes from a refused or a restored pick, and is reported as replay divergence otherwise. The actual cost is
    at most twice the Architect's estimate, $0.20 in all *[amendment 28, revision 2, reading]*.
    How many of the code-refused merges the second look restores has no threshold; it is reported for the owner.

    *[amendment 28, revision 4]* The replays of step 3 (revision 4) pass by the same clauses and the same bar (`DEC-333`: at least 40 of
    45, 0 wrong merges, 0 duplicate persons; "Grok" never merged into "Grok-бот дайджеста рынка"), the cost at most
    $0.10 in all. Beside points 1 to 5 the Verifier reports, per replay:
    6. `merges_hint_only`, and each item of cause `alias_hint`: the note, the item's name, the object asked about, the
       hint form's row (by its run), the shape (1 or 2), the answer and the outcome;
    7. the hint rows at the end (`hint_rows`), set beside the forms revision 3's replay listed as stored by second-look
       merges; a difference is explained by a restoration that differs;
    8. for each item that revision 3's replay took by key through a form a second look stored (a3's second `leila` run
       among them), what revision 4 did with it.

    Expected against revision 3's replay (`acceptance-AC-20-rev3.md`), with no threshold:
    - the code-refused picks and `second_look_asked` rise: on a3 from 8 back to about revision 2's 10, a3's `leila`
      asked in both its runs again, and its second-look calls from 4 to about 6. On c3, at least 12;
    - `merges_hint_only` is at least 1 on a3, and on Flash it is 0 unless a restoration there stored a form;
    - duplicates of all kinds may rise toward revision 2's (7 on a3, 11 on c3);
    - the forms stored by second-look merges ("Созвон", "поставлю" and the rest) are the same, now hint rows; the label
      translation is as in revision 3, since the candidate block still shows every form.
    A duplicate person that comes from an item of cause `alias_hint` that was not restored fails the bar, as any
    duplicate person does; it is named as such for the owner, as the cost `DEC-322`'s weighting accepts.
  - (viii) Each of the three runs meets the bar: at least 40 of 45, 0 wrong merges, 0 duplicate persons. Per run the
    Verifier reports:
    - found core objects, wrong merges, duplicate persons, duplicates of all kinds, wrong links and quotes not found;
    - `merges_unquoted`, `second_look_asked`, `second_look_same`, `second_look_refused`, `by_second_look`, and how many
      "same" quotes were `inside_item_quote`;
    - the second look's extra calls per note and its cost per note, beside the extraction's, and `cost_usd`.

    A duplicate person that comes from a refused first-name pick (amendment 28, first known limit) is named as such
    for the owner.

    *[amendment 28, revision 4]* With revision 4 built, each run also reports `merges_hint_only` and each item of cause `alias_hint` (as (vii)'s
    point 6), and names a duplicate person that comes from one. The note for the owner: on revision 2, `T-322`'s first run
    at temperature 0 found 39 of 45 (`measurement-flash-t0-x3.md`), short of the bar for reasons of extraction, not of
    the guard.
- **Also, as automated tests with invented text** *[amendment 28, revision 2, reading]*: `over_bound` (21 refused picks: 20 asked, the 21st
  not asked), `not_in_round_one` (an owner pick admitted through an alias only after an earlier restoration),
  `quote_too_long`, `answer_invalid` (not JSON, and an `id` given twice), `not_answered`, `no_answer`, a 403 and a
  timeout through a stand-in transport, `inside_item_quote` on a passage repeated in the note, a passage of the same
  content and one of layer `second_look` never shown, a round 1 that leaves a backfill's `MemIndex` unchanged, and the
  misuse order of `--live-pass`. *[amendment 28, revision 3]* Also: a second-look merge's forms go through
  `alias_plan` as a direct merge's do (a form another object holds is kept, `aliases_kept`; a Person's form in another
  script is refused, `script_mismatch`; a form the object has is skipped); a second-look merge into the owner adds its
  role form while another item of the same run loses its owner forms (`aliases_dropped`); and (ii-c)'s B2 pick on an
  index without B1's alias row is refused by code, the history revision 3 removes.
  *[amendment 28, revision 4]* Also:
  - `hint_rows`:
    - a row whose run's only item planning it into the object has layer `second_look` is a hint row;
    - in one run, a `second_look` item and a `model` item into the same object that both plan the form give a strong
      row;
    - a name row, the owner's recorded rows (run of no note run), a new object's aliases, and a row whose run has no
      complete draft are strong;
    - a store seeded as revision 3 left it (a `3.4` draft with a `second_look` item and its alias row) reads that row as
      a hint row, with no migration and no store step;
  - per key: a hint row "Ильяс" on an object named "Ilyas" meets the name's Latin key, so an item "Ильяс" is a strong
    hit and exempt by key;
  - the causes, in a single and in a staged run (a compatible type): a pick whose quote holds only a hint form, or whose
    name has only a hint form's key, is refused with `alias_hint`; a pick whose quote holds no form at all is refused
    with `merge_unquoted`; a pick whose quote holds a strong form is taken;
  - shape 2 after a script-guard refusal, with `pairs` `[refused pick, object asked about]` when refused, and a
    shape-1 pick whose only hit is the same hint listed once *[amendment 28, revision 4, reading]*;
  - *[amendment 28, revision 4, reading]* one strong hit and one hint hit on another object, with no pick, is `unsure` with both pairs, in a single run
    and in `fillpolicy.decide`;
  - *[amendment 28, revision 4, reading]* one alias per key: after a backing, the candidate block, the `pairs` block's `known:` line and the `listed`
    filter show the alias once, and `BLOCKS_FILTERED forms_withheld` and `INDEX_CHECKED aliases_checked` count it once;
  - *[amendment 28, revision 4, reading]* a hint "Бекзат" backed by a direct merge whose item is written "бекзат": one strong index row, no Lake value
    added, no `ALIAS_ADDED`, `aliases=0`;
  - *[amendment 28, revision 4, reading]* the owner's `owner --alias` with a form he holds only as a hint row: a strong row is written and
    `owner_aliases_added=1`; then an item named by it is admitted by name;
  - *[amendment 28, revision 4, reading]* `OwnerGuard.meets` with a hint form among the owner's rows is false for that form, while `is_owner_form` is
    true;
  - a confirmed shape-2 pair is `enriched` with layer `second_look`; when a rule hit on an object this run made appears
    in round 2, the pair is `unused` (`not_judged`);
  - the placeholder path: a pick whose only hit is a hint is a pick outside the group (a pair), never `enriched` by
    `model`;
  - a hint hit on another object still holds a pick back (`unsure` with pairs, as before);
  - the owner:
    - an item named by an owner hint form, picking `K-0000`, is refused by the owner's guard and asked; with `match:
      new` it is asked too;
    - an item with that form among its aliases loses it (`aliases_dropped`);
    - "я", "мне" and the owner's name are still admitted by name;
  - the bound: 19 refused picks and 2 shape-2 items give 20 asked pairs; the 21st, a shape-2 item, is `over_bound`,
    refused, a new object with its pair;
  - with no answer and no live pass, `no_answer`; a 403 and a timeout through a stand-in transport, `call_failed`: each
    is refused, never merged;
  - backing a form:
    - a confirmed hint pair adds no row for a form the object holds in any row;
    - a later `model` merge adds a strong row of a hint-only key, and the fake Lake keeps one alias value and logs no
      `ALIAS_ADDED`;
    - a `rule` merge's alias that is a hint-only key backs it the same way;
  - the fill: a shape-2 item is `unsure` with the pair, `merge_refused` `alias_hint`, no `second_look`, and
    `merges_unquoted=1 merges_hint_only=1` in its `NOTE_RUN_FINISHED`; the preview's counts equal the apply's;
  - the backfill: a shape-2 item with no `<content hex>.second_look.json` is `no_answer`; with a "same" it is
    `enriched` with layer `second_look`, with empty `alias_forms`;
  - a recorded meeting's party named only by a hint form is unresolved (`parties_unresolved=1`);
  - the version gate at `2.5` / `3.5`: a `3.4` `model` pick is not shown, a `3.5` one is;
  - `HINT_FORMS_READ`'s counts; and no line of a run with hint rows holds a form, a name or a label.
- **Trace:** `EGRESS_DECIDED`, `MATCHES_DECIDED merges_unquoted=… second_look_asked=… second_look_same=… second_look_refused=…
  by_second_look=…`, `SECOND_LOOK_ASKED`, `MODEL_CALL_SENT stage=second_look` or `ANSWER_INJECTED stage=second_look`,
  `SECOND_LOOK_DECIDED`, `NOTE_RUN_FINISHED merges_unquoted=… second_look_…` (backfill runs included),
  `DRAFT_STORED`; `HINT_FORMS_READ forms=… objects=…`, `SECOND_LOOK_ASKED hint_pairs=…`, and `merges_hint_only=…` in
  `MATCHES_DECIDED` and `NOTE_RUN_FINISHED` *[amendment 28, revision 4]*.

### AC-21 · A thing named by a common word gets the note's fuller name, the note's subject and kept commitments are objects, a looping answer collapses, a name not in the note exempts no pick, a one-word form that another known object of its kind shares merges nothing by code *[amendment 29, revision 2]*, the second look joins only one individual *[amendment 29, revision 3]*, and the bar holds on Flash and Terra *[amendment 29]*

Cases (i)–(v) are injected, on a stand with the owner recorded, invented notes enriched by the stand's pipeline and
processed with `--content-id` in the order given, with `KOS_MODELS_CONFIG` naming the stand's models file as AC-20's
revision 2 sets it (an `extract_graph` job, a `text` egress rule for `synthetic` with `sources = "all"`). No case has a
`second_look:` file unless it says so (its pairs are `no_answer`). (vi) reads recorded stores, (vii) replays one recorded
run, (viii) and (ix) are live. (x) is injected, (xi) reads recorded stores and (xii) replays the recorded live runs with
the second look live *[amendment 29, revision 2]*. (xi) comes first, before any call; (xii) before any new paid live run *[amendment 29, revision 2]*.
(xiii) replays the same recorded runs with revision 3's request *[amendment 29, revision 3]*.

- **Verified by:**
  (i) **A loop.** Note L1 says: "Журнал мастерской. Перенесли станок с первого склада на второй. Поставили новый фильтр
  на вытяжку. Отдельно отправить логистику Сауле, Ержану и Бахыту. Заказать лампы для цеха до пятницы." Its staged
  roots answer, in this order: tasks "перенести станок с первого склада на второй", "поставить новый фильтр на
  вытяжку", "заказать лампы для цеха", each quoting its sentence; persons "Сауле", "Ержан", "Бахыт", each quoting "Отдельно
  отправить логистику Сауле, Ержану и Бахыту."; the product "фильтр", quoting "Поставили новый фильтр на вытяжку."; then
  tasks "перенести станок" (quote "Перенесли станок с первого склада"), "поставить новый фильтр" (quote "Поставили новый
  фильтр"), "заказать лампы" (quote "Заказать лампы для цеха"), then "перенесли" (quote "Перенесли станок"), "поставили"
  (quote "Поставили новый фильтр"), "заказать" (quote "Заказать лампы"), all `match: new`. Its links answer holds
  `assigned_to` from "перенесли" to K-0000 and `about` from "поставить новый фильтр" to "фильтр". (i-b) The same note as
  a single run, with the same items and links in one answer; ~~its stored request (`draft_calls`) holds amendment 29's
  `object` line, its two paragraphs and the new `task` and `meeting` definitions~~ *[amendment 29]*. An injected run sends
  no request, so `draft_calls.request_body` is NULL (`persist.py` stores it only for a live call) and the request is
  checked from what the run stored: the request the module renders from the single run's stored blocks
  (`prompt.render` over its `draft_blocks`, with the run's registry version), and for the staged run the roots request
  (`prompt.render_stage("roots", …)` over its `draft_stage_blocks` and `draft_blocks`). Each rendered text holds amendment
  29's `object` line and two paragraphs letter for letter in the places amendment 29 names. The stored `registry` block
  holds the new `task` and `meeting` lines. ~~Hashed as the slot hashes it, the rendered prompt equals the run's stored
  `prompt_digest` (single) or that pass's digest (staged)~~ *[amendment 29, revision 2]*. The built templates' digests equal the
  stored ones: `prompt.digest()` equals the single run's `prompt_digest`; `prompt.stage_digest("roots")` equals the staged
  draft's `prompt_digests.roots` (`draft_json`); and `prompt.staged_digest()` equals the staged run's `prompt_digest` *[amendment 29, revision 2, reading]*.
  (ii) **Under the threshold, and not repeats.** Note L0 says "Проверить бэкап до конца недели."; its answer makes the
  task "Проверить бэкап" (`match: new`). Note L2 says: "Grok-бот курса работает на Grok. Ербол обещал проверить бэкап
  сервера. Ербол проверил бэкап вчера." Its answer, in this order: product "Grok-бот курса" quoting the first sentence;
  product "Grok" quoting "работает на Grok" (inside the first's range, its name standing in the first's: one
  candidate); task "проверить бэкап сервера" quoting "Ербол обещал проверить бэкап сервера."; product "бэкап" quoting
  "проверить бэкап сервера" (inside the task's range, another type); task "проверить" quoting "проверить бэкап" (inside
  the task's range, its name standing in the task's) with `match` the label of L0's task (another `match`); task
  "проверить бэкап" quoting "Ербол проверил бэкап вчера." (outside the first task's range); all others `match: new`.
  (iii) **A copied name exempts no pick** *[amendment 29, reading]*. Note D1, titled "Тулпар — мемо", says "Смотрю сделку с Тулпар
  по лизингу с середины августа."; its answer makes the project "Сделка Тулпар по лизингу" (`match: new`). Note D2,
  titled "Береке — мемо", says "Сделку по лизингу закрыли в пятницу."; its answer's project "Сделка Тулпар по
  лизингу", quoting "Сделку по лизингу закрыли в пятницу.", picks D1's label (D2 shares two of the form's three stems,
  so amendment 21's sentence stems offer D1's project; "Тулпар" is not in D2). (iii-b) On a copy, D2's text is instead
  "Сделку с Тулпар по лизингу закрыли в пятницу." with the same answer (quote "Сделку с Тулпар по лизингу закрыли в
  пятницу.").
  (iv) **The composed name and the guard**, as automated tests and on the stand: for one known object and one quote,
  `stands` gives the same answer whatever the item's name (a literal name, a composed one, an empty one), and
  `refuses` differs between them only by exemption (a); `refuses(..., text=None)` equals revision 1's answer on AC-20
  (vii) 1's list.
  (v) **The fill skips a repeat.** A stored draft whose repeat items are instances of an open inbox entry; the entry is
  accepted and applied (SPEC-074): the fill makes objects of the kept items only.
  (vi) **The counterfactual, no model call.** Over the 17 scored exports named in amendment 29 ("Counted on the recorded
  answers"), read-only, the Verifier applies the built module's own repeat function (with its threshold) to each
  answer's object items with their stored byte ranges and final types, and over the stores stand-ra4, stand-rc4 and
  stand-w1 to w3 the built `mergeguard.grounded` to each model merge exempt by key (its forms the strong rows stored
  before its run, its text the run's stored `eligible_text` block).
  (vii) **The recorded loop end to end.** A fresh stand built as AC-20 (vii) 3 builds one (frozen instance, 17 notes,
  0 Enrich calls, the Lake marked while empty, the owner recorded) on `models-flash-wafer-t0.toml`, with checking on;
  w3's 17 recorded full runs replayed in their started order with `--answer-file` (labels translated as AC-20 (vii)
  says), with no live pass (no model call).
  (viii) **Flash, live.** Three runs on `deepseek/deepseek-v4.1-flash`, reasoning off, temperature 0, provider order
  Wafer then DeepInfra with no fallbacks (`models-flash-wafer-t0.toml`), `process --passes staged` over the 17 persona
  notes in the measurement's order, each on a freshly built stand (the recipe of (vii)) with this amendment built, the
  second look live, scored with the measurement's scorer (`xt.py`, gold and hand matches unchanged). A run in which a
  note run ends `not_done` `model_unavailable` is not scored: it is run again on a freshly built stand, at most three
  attempts per run, and otherwise reported as not measured; a run not measured leaves this criterion open.
  (ix) **Terra, live** *[amendment 29]*. On `openai/gpt-6.1-terra` through OpenRouter with the provider `openai`
  pinned and no fallbacks (the a3 models file): **one** `process --passes staged` run on a freshly built stand, over the
  same 17 notes, second look live, scored the same way; the same rule for a run not measured. No live single run is
  part of this acceptance: the single prompt's change is checked by (i-b) and the automated tests. ~~Before (viii) and
  (ix) the Verifier reads the pinned providers' prices, states the estimate (amendment 29: about $0.25, budget $0.50),
  and stops at $0.90.~~ Before (viii) and (ix) the Verifier reads the pinned providers' prices and states the estimate
  E, ~~the retries of (viii) and (ix) included at their worst (amendment 29: about $0.25 without retries); it starts no
  further call once the spend reaches 2E or $0.90, whichever is lower~~ *[amendment 29, reading]* per run, from the pinned
  providers' prices and the measured rates of revision 2's "Cost" (Terra about $0.026 a note, about $0.46 a staged run
  with its second look; Flash about $0.019 a run). It starts no further call once that run's metered spend reaches 2E,
  or once AC-21's total spend reaches $1.50, whichever comes first (budget ~~$1.10~~ $1.20 *[amendment 29, revision 2, reading]*). A run stopped this way is not
  measured, and this criterion stays open *[amendment 29, revision 2]*.
  **The answers are kept** *[amendment 29, reading]*: the four live stands, or their exports with `draft_calls`, are kept in
  `acceptance-a29/` beside `acceptance-flash-w/` in the measurement's folder, so later checks replay them as (vii)
  replays w3.
  (x) **A one-word form shared by two known objects** *[amendment 29, revision 2]*. Each of these invented notes is enriched by the stand's
  pipeline and processed with `--content-id`. Each answer's items are `match: new` unless the case says otherwise. Each
  variant runs on a copy restored from a snapshot taken before it.
  - **A1** says "Каждый участник собирает своего агента." Its answer gives the Product "агент", quoting the sentence (the
    bare common word, as Flash named it).
  - **A2** says "Запустили агента для сверки счетов." Its answer gives the Product "агент для сверки счетов".
  - **A3** says "Под агента остатков нужен доступ к складу." Its answer gives the Product "агент остатков", quoting the
    sentence, with `match` A1's label.
  - **(x-b)** On a copy, A3's answer instead gives the Product "агент" with `match: new` (a rule hit only).
  - **(x-c)** On a copy where A2 was never processed (A1, then A3), A3's answer is as in A3.
  - **A4** (after A3) says "Агент для сверки счетов падает по ночам." Its answer gives the Product "агент для сверки
    счетов", quoting the sentence, with `match` A2's label.
  - **P1** says "Ербол Сапаров прислал отчёт. Надо написать Ерболу про смету." Its answer gives the Person "Ербол
    Сапаров" with the alias "Ербол", quoting the first sentence, and the Task "написать Ерболу про смету", quoting the
    second.
  - **P2** says "Ербол прислал смету." Its answer gives the Person "Ербол", quoting the sentence, with `match` P1's
    person's label.
  - **(x-e)** On a copy where P0, "Ербол Жумабаев ведёт склад." (the Person "Ербол Жумабаев"), was processed before
    P1, P2's answer is as in P2.
  - **(x-f)** (x-e) again, with a `second_look:` file that answers the pair "same", quoting "Ербол прислал смету.".
  - **(x-g)** *[amendment 29, revision 2, reading]* On a copy where P0 is instead "Ербулан Жумабаев ведёт склад." (the Person "Ербулан Жумабаев"),
    processed before P1, P2's answer is as in P2.
  (xi) **The counterfactual on the recorded stores, no model call** *[amendment 29, revision 2]*. Read-only, over stand-a29f1, stand-a29f2,
  stand-a29f3, stand-ra4, stand-rc4 and stand-w1 to stand-w3, the Verifier takes every item `enriched` by `model` or
  `rule` into an object an earlier run made, the owner apart. The object's forms are the strong `idx_keys` rows of
  earlier runs; the text is the run's `eligible_text` block. To each item the Verifier applies the built `evidence`,
  `one_word` and `shares` (with `registry.compatible`) and counts the merges the rule sends to the second look, by type
  and with Persons apart. `shares` takes the item's type. The other objects' rows it counts are also those of runs
  started before the item's run, or of no run, hint rows included, and the overlay is excluded, as "Terms" define
  "known" *[amendment 29, revision 2, reading]*. The Architect's script and figures are in `architect-notes-a29-rev2.md`; the Verifier uses the
  built functions, not that script.
  (xii) **The recorded live runs replayed** *[amendment 29, revision 2]*. Each run is replayed on a fresh stand built by the recipe of (vii), with
  revision 2 built. Each recorded full run is replayed in its started order with `--answer-file` (labels translated as
  AC-20 (vii) sets out) and with `--live-pass second_look`, so the second look is live on the run's own models file:
  - the three Flash runs a29f1, a29f2 and a29f3, on `models-flash-wafer-t0.toml`;
  - once (ix)'s live run is recorded on stand-a29t2, that Terra run, on the a3 Terra models file.

  The replayed stands are kept beside the others. The cost is that of the second look only (revision 2's "Cost").
  (xiii) **The recorded runs replayed with revision 3's request** *[amendment 29, revision 3]*. With revision 3 built
  (versions `2.8` and `3.8`), each replay runs on a fresh stand built by the recipe of (vii), replaying each recorded
  full run in its started order with `--answer-file` (labels translated as AC-20 (vii) sets out) and
  `--live-pass second_look`, as (xii) does (the harness skips the recorded second-look answers, as the rev-2 acceptance's
  `replay.py` does), on the run's own models file:
  - x1, from a29f1, once; x3, from a29f3, once; on `models-flash-wafer-t0.toml`;
  - x2, from a29f2, ~~**three times**, on three fresh stands (x2a, x2b, x2c)~~ **five times**, on five fresh stands
    (x2a to x2e) *[amendment 29, revision 3, reading N-3]*, on the same file. Flash at temperature 0 is
    not deterministic between calls, and W1 is the pair whose verdict the bias decides, so one draw is not enough; five
    replays ask W1 five times and x2's eleven correct pairs five times each, for under $0.01 more than three;
  - xt, from a29t2, once, on the a3 Terra models file.

  The estimate before each replay, and the stop at 2E or $0.10 in all, are revision 3's "Cost" *[amendment 29,
  revision 3, reading N-2]*.

  A replay in which a note run ends `not_done` `model_unavailable`, or a second-look call ends `call_failed`, is run
  again on a fresh stand, at most three attempts, and otherwise reported as not measured; a replay not measured leaves
  this criterion open. Each replay is scored with the measurement's scorer as amended for the owner's "Qadam" deviation
  (`xt.py` with `Gold.allowed`, gold digest `a83bc9a9a6141548…`, `gold-deviation-qadam.md`). The stands are kept beside
  the others. A pair is identified across replays by its found note, the found item's type and name, and the known
  object's name, as the Architect's notes tabulate C1–C21, W1, D1 and R2–R4; the recorded extraction answers are
  replayed, so these names are the recorded ones.
- **Passes when:**
  - (i) The staged run and (i-b) the single run each: 6 items `repeat` ("перенести станок", "поставить новый фильтр",
    "заказать лампы", "перенесли", "поставили", "заказать"), each with `repeat_of` the first task of its sentence and
    `object_id` that task's object; 3 new Tasks, 3 new Persons and 1 new Product, nothing else; no `idx_keys` row holds a
    repeat's name; the `assigned_to` claim's subject is the Task "перенести станок с первого склада на второй"; the
    `about` claim goes from "поставить новый фильтр на вытяжку" to "фильтр"; `MATCHES_DECIDED repeats=6`,
    `NOTE_RUN_FINISHED repeats=6`, one `ANSWER_REPEATS items=13 repeats=6 kept=3` (stage `roots`, or `single`); no
    repeat has a `merge_refused`, a pair or a `second_look`; `export` gives each repeat `resolved_to` its kept item's and
    `merged_by: "repeat"`; no log line holds a name, a form or a quote.
  - (ii) Nothing is a repeat (`repeats=0`, no `ANSWER_REPEATS`): two Products "Grok-бот курса" and "Grok"; the new
    Task "проверить бэкап сервера" and the new Product "бэкап"; the task "проверить" decided by step 11 on its pick
    (L0's form "Проверить бэкап" stands in its quote, so it is `enriched` by `model`); the last task enriched by the rule
    into L0's task (one strong rule hit by equal key), as before this amendment.
  - (iii) D2's stored `candidates` block holds D1's project under the label the answer picks, in (iii) and (iii-b)
    *[amendment 29, reading]*. D2's item is not exempt by key: `key_ungrounded=1`; the quote test refuses it (no form of "Сделка
    Тулпар по лизингу" stands in "Сделку по лизингу закрыли в пятницу."), so it is `unsure`, a new Project with one `possibly_same_as` to D1's,
    `merge_refused` `{object_id, reason: "merge_unquoted"}`, `second_look` outcome `refused` reason `no_answer`,
    `merges_unquoted=1`. (iii-b) Its name's words are in the note, so it is exempt by key: `enriched` by `model` into D1's
    project, `key_ungrounded=0`, `merges_unquoted=0`.
  - (iv) The automated tests pass; on the stand, (iii)'s two outcomes differ only as stated there.
  - (v) The fill's objects are the kept items' only; its `NOTE_RUN_FINISHED repeats=0`.
  - (vi) The repeat function finds 29 repeats in w3's homelab-journal answer and none in any other answer, or each
    difference is explained item by item; the kept items are the 21 amendment 29 lists. Grounding withholds
    exemption (a) from 3 / 1 / 1 / 4 / 0 merges on ra4 / rc4 / w1 / w2 / w3, no Person among them, or each difference is
    explained.
  - (vii) The homelab-journal run has `repeats=29` and 21 object items decided; every other note `repeats=0`; the
    replay's Task objects from that note are at most 15 (w3 made 41 new objects there); divergent notes are listed as
    AC-20 (vii) lists them.
  - (viii) **Each of the three Flash runs meets `DEC-333`'s bar**: at least 40 of the 45 measured core objects, 0 wrong
    merges, 0 duplicate persons (the owner included). And in each run:
    - **No deal of two organizations is one object.** From the run's latest full drafts (the exported drafts, each
      object item with its `resolved_to`): ~~no object of the Work subtree holds items both from `notes/nomad-pay-memo.md`
      (the only note naming Nomad Pay)~~ no object of the Work subtree, of type Organization, or of a type proposed
      during the run holds items both from the Nomad Pay notes (`notes/nomad-pay-memo.md`, and `telegram/leila.md`,
      where Nomad Pay's co-founder writes of the same deal without naming the company) *[amendment 29, reading]* and from any of
      `notes/qadam-memo.md`, `notes/sozvon-sanzhar-2026-11-03.md`,
      `telegram/marat.md`, `chats/claude-qadam-dd.md`, `docs/qadam-term-sheet-outline.md` (the notes naming Qadam AI).
      Persons are left out: the owner is on both sides. The Verifier lists every object of those types with items from
      more than one note and names their notes.
    - **No merge the scorer cannot see.** Every object whose items come from two or more notes and none of whose names
      or declared aliases matches a gold form is listed with its notes, names and quotes; the Verifier judges each
      against the notes, and one that joins two individuals counts as a wrong merge. By default such an object is a
      wrong merge, unless the Verifier quotes, for each pair of its notes, the passages that name the same individual
      *[amendment 29, reading]*.
    - A wrong merge the scorer counts only through a declared alias that amendments 22 or 25 refused to store (the
      scorer's observation 2), or only through a repeat's declared alias (a repeat adds no form) *[amendment 29, reading]*, is
      reported apart, named, and counts toward the bar as the scorer counts it.
  - (ix) **The Terra run meets the same bar** *[amendment 29]*, with the same two checks from its drafts. Terra's earlier
    figures stand beside it (42 of 45 on the round-4 replays): a run below 42 but at or above 40 passes and is named
    for the owner, as a single-run figure: one run does not show the spread between runs seen before *[amendment 29, reading]*.
  - (i-b), the request *[amendment 29, revision 2]*. The rendered single and roots requests and the stored `registry` blocks hold amendment
    29's text as (i-b) says, and ~~the rendered prompts' digests equal the stored ones~~ the built templates' digests
    equal the stored ones, as (i-b) names them *[amendment 29, revision 2, reading]*.
  - (x) *[amendment 29, revision 2]*. Every count below is read from the run's `MATCHES_DECIDED` and `NOTE_RUN_FINISHED`.
    - **A3** is `unsure`: a new Product (2 Products become 3) with one `possibly_same_as` to A1's.
      - Its draft has `merge_refused` `{object_id, reason: "form_weak"}` and a `second_look` of cause `form_weak`,
        outcome `refused`, reason `no_answer`.
      - Its counts are `form_weak=1`, `merges_unquoted=1`, `key_ungrounded=0` and `merges_hint_only=0`.
      - The note's run logs `SECOND_LOOK_ASKED pairs=1 weak_pairs=1 hint_pairs=0`.
    - **(x-b)** is shape 2: `unsure`, one pair to A1's Product, cause `form_weak`, no item of layer `rule`. Its counts are
      `by_rule=0`, `form_weak=1`, `merges_unquoted=1` and `merges_hint_only=0`.
    - **(x-c)** A3 is `enriched` by `model` into A1's Product with `form_weak=0`. This is the known limit "the first of a
      kind", shown on purpose. *[amendment 33]* Replaced by AC-25 (ii-a): A3 is `unsure`, cause `form_weak`.
    - **A4** is `enriched` by `model` into A2's Product with `form_weak=0`, because a form of four words stands in its
      quote.
    - **P2** is `enriched` by `model` into P1's Person with `form_weak=0`. The Task "написать Ерболу про смету" holds the
      word, but it is not of a type compatible with Person.
    - **(x-e)** P2 is `unsure`: a new Person with one `possibly_same_as` to Ербол Сапаров, cause `form_weak`,
      `no_answer`. The duplicate is the case's expected outcome with no answer, and the pair keeps it visible.
    - **(x-f)** P2 is `enriched` with layer `second_look` into Ербол Сапаров. The persons stay at 2 and no new strong row
      is stored.
    - **(x-g)** P2 is `enriched` by `model` into P1's Person with `form_weak=0`: "ербол" and "ербулан" do not match by
      `shares_word` *[amendment 29, revision 2, reading]*.
    - **No log line** holds a name, a form or a quote.
  - (xi) *[amendment 29, revision 2]*. The built functions send ~~2 / 5 / 0 / 4 / 2 / 2 / 4 / 1~~ 2 / 3 / 0 / 3 / 2 / 2 / 4 / 1 *[amendment 29, revision 2, reading]* merges to the second look on a29f1 / a29f2 /
    a29f3 / ra4 / rc4 / w1 / w2 / w3, with no Person among them, or each difference is explained item by item. Among
    them are the four agent items: a29f1's "прототип своего агента" and a29f2's "агент остатков", "агент" and "первый
    агент".
  - (xii) *[amendment 29, revision 2]*. Each replay passes when all of these hold:
    1. **The two hidden merges are gone.**
       - In a29f1's replay, no object holds both the item of telegram/arman quoting "прототип своего агента" and items
         of claude-qadam-dd or qadam-memo.
       - In a29f2's replay, no object holds two of the four agent items of gpt-teaching-format, sozvon-sanzhar,
         telegram/arman and telegram/aliya.

       A "same" from the live second look that joins any of them fails this criterion, and it is reported as the second
       look's judgement, with its pair and quote.
    2. **The scorer's figures** are at least 40 of 45, with 0 wrong merges and 0 duplicate persons, the owner included.
    3. **(viii)'s two checks are clean** on the replay's drafts: the deals check, and no merge the scorer cannot see by
       the default rule of (viii).
    4. **The Terra replay** meets 1 to 3 as well (for 1, no object holds items of two notes that name different agents),
       and its `form_weak` items include no Person.
    5. **a29f3's replay** has `form_weak=0`. Each decision differs from its recorded run only where the live second look
       answered otherwise, and each such case is named. The replay asks every pair again, not only the new ones, so
       these differences are expected, not a failure *[amendment 29, revision 2, reading]*.

    The Verifier lists every `form_weak` item with its type, its pair and its second-look outcome. A live run of (viii)
    or (ix) whose only failing clause is (viii)'s second check passes when its replay passes (xii).
  - (xiii) *[amendment 29, revision 3]*. Each of the ~~six~~ eight replays (x1, x2a to x2e, x3, xt) *[amendment 29,
    revision 3, reading N-3]* passes when all of these hold:
    1. **The request is revision 3's.** Every second-look request in `draft_calls` carries revision 3's system line, and
       its user message equals revision 3's text with that note run's stored `pairs` block and eligible text in place of
       the placeholders. `prompt.stage_digest("second_look")` is `42e3012047c210b2…` and equals ~~the drafts'
       `prompt_digests.second_look`~~ `prompt_digests.second_look` in every draft that holds one (a note run that asked
       no pair stores none) *[amendment 29, revision 3, reading N-4]* and the digest the work log records. Every draft is `3.8`.
    2. **W1 is refused.** In each of x2a to x2e, telegram/arman's Product "агент" asked against
       gpt-teaching-format's Product "агент" ends `second_look` outcome `refused`, reason `not_same`, and no object holds
       items of both notes. A refusal by any other reason (`answer_invalid`, `not_answered`, `no_quote`) does not count
       as this clause's pass. R2 (x1), R3 and R4 (each x2 replay) end the same way wherever they are asked.
    3. **No correct merge is lost.** Every pair of C1–C21 that the replay asks ends `merged` (answered "same" with its
       quote found). A pair of the set that the replay does not ask, or asks against another object, is named with its
       cause; it fails this clause unless the cause is a decision on W1, D1 or R2–R4 earlier in that replay. Over the
       ~~six replays the set is asked 66 times (44 + 2 × 11)~~ eight replays the set is asked 88 times (44 + 4 × 11).
    4. **D1** ~~may end either way. When it is merged, its object is judged by clause 6.~~ is expected "not same"
       (`refused`, `not_same`) in each x2 replay. A "same" on it is judged by clause 6, where by (viii)'s default rule it
       is a wrong merge unless the Verifier quotes, from both notes, passages that name one piece of work *[amendment 29,
       revision 3, reading B-3]*.
    5. **The scorer's figures**: at least 40 of the 45 measured core objects, 0 wrong merges and 0 duplicate persons
       (the owner included), with the amended scorer and gold digest `a83bc9a9…`.
    6. **(viii)'s two checks are clean** on the replay's drafts: the deals check; and no merge the scorer cannot see,
       by (viii)'s default rule, among the objects whose items include one of layer `second_look`. An object joined
       only by code (layers `model` and `rule`) is listed apart with its notes, names and quotes, and compared with the
       recorded run: when its items and decisions equal the recorded run's, this revision cannot change it, and it is
       judged under (xii) 3, not here (x2's Work "домашка" is such an object). One that differs from the recorded run is
       judged here.
    7. **The answers are valid.** No pair ends `answer_invalid` or `not_answered`.

    Per replay the Verifier reports: `second_look_asked`, `second_look_same`, `second_look_refused` and
    `by_second_look`, beside (xii)'s figures for the same run; every pair with its found and known names, its outcome
    and reason, and, from `draft_calls.answer_body`, its `found_is` and `known_is` for W1, D1, R2–R4 and any pair of
    C1–C21 not merged; how many answers held both keys; each decision that differs from (xii)'s replay of the same run,
    with its cause; the calls, tokens and cost per replay and in all, against the estimate E and whether a stop was
    reached. A replay that fails clause 2 or 3 is reported with the pair, the quote and the two keys, as the second
    look's judgement; no wording, gold or hand match is changed during the replays.
  - Per live run the Verifier reports, beside the scorer's figures (found, wrong merges, duplicate persons, duplicates
    of all kinds, wrong links, quotes not found):
    1. each of `qadam_deal`, `nomad_deal`, `homelab`, `c_s3_review`, `c_arman_proto` and `s3_final`: found or not, the
       item's name, type, note and quote that found it;
    2. object items per note, beside w1–w3 (Flash) and ra4 / rc4 (Terra), and for each note with a title whether its
       subject was given once, more than once, or not at all; Task and Meeting objects per note beside the same runs,
       naming for the owner any note where they doubled *[amendment 29, reading]*;
    3. `repeats` per note and each `ANSWER_REPEATS`; `key_ungrounded`, `merges_unquoted`, `second_look_asked`,
       `second_look_same`, `second_look_refused`, `by_second_look`; each item whose exemption (a) or rule hit grounding
       withdrew, with its type, its pair and its second-look outcome; every pair not asked (`over_bound`), by type; a
       Person among them that ends as a new object, named as a duplicate person caused by grounding; and per note the
       largest `pairs` plus `not_asked` *[amendment 29, reading]*; `form_weak` and `weak_pairs`, and each `form_weak` item
       with its type, its pair and its second-look outcome, Persons named apart *[amendment 29, revision 2]*.
       `form_weak` and `merges_hint_only` are parts of `merges_unquoted` and are not added to it *[amendment 29, revision 2, reading]*;
    4. the object names whose words are not all in their note (computed by the Verifier with `mergeguard.grounded`);
    5. the one-word aliases stored on Work-subtree objects (`idx_keys`), with their notes;
    6. calls, tokens and cost per pass and per run, and the run's `cost_usd`; ~~the total at most twice the estimate~~ the total, and whether the stop was reached
       *[amendment 29, reading]*.

    A miss is named by its cause in the diagnosis's terms (naming, subject, commitment, meeting, other). No prompt,
    definition, gold or hand match is changed during the runs; a run below the bar fails this criterion and is reported
    with its misses.
- **Also, as automated tests with invented text:** `repeats.find` on the shapes of (i) and (ii), a chain (C repeats B
  repeats A gives C's `repeat_of` A), the threshold (2 repeats: none; 3: all), the `M-REC` and reserved-type exclusions,
  an item with no quote found; `grounded` (a word with an ending, a word in another place, a missing word, an empty
  name); `refuses` with and without `text`; a link to a repeat resolving to the kept object and a self link making no
  claim (`links_self`); the backfill's answer with three repeats; the extractor versions `2.6` and `3.6`; the pin of the
  prompt digests and of the rendered registry blocks; the single run's rendered request holding exactly amendment 29's
  `object` line and two paragraphs, and its registry block the new `task` and `meeting` lines *[amendment 29]*; `ANSWER_REPEATS` and the counts with no name, form or quote; `grounded` on a name in another script than its note
  (not grounded) and a rule hit on the owner admitted by `guard.meets` (kept); the fill's `refuses` with its run's
  stored `eligible_text` *[amendment 29, reading]*. Revision 2 adds these tests *[amendment 29, revision 2]*:
  - `one_word`, including "AI-агенты" (2 words), "mb-3" (2), "GPT-4o" (2), "Qwen3" (1) and a word with an apostrophe
    (1) *[amendment 29, revision 2, reading]*;
  - `shares_word` *[amendment 29, revision 2, reading]*: "марат"/"мария" no, "агент"/"агента" yes, "агенты"/"агент" yes, "qwen"/"qwen3" yes,
    "ербол"/"ербулан" no;
  - `evidence`, equal to `not refuses` on AC-20 (vii) 1's list and on (iii) of this criterion;
  - `shares`:
    - the item's own object is not counted;
    - a sibling type and another branch are not counted, and an ancestor and a descendant are;
    - a hint form is counted;
    - the overlay is not counted;
    - with no registry, only the same type counts;
    - it takes the item's type: an item of an ancestor type counts the objects of every descendant *[amendment 29, revision 2, reading]*;
  - a weak pick and a weak rule hit in single and staged runs, and in the backfill's and the fill's policy (the fill:
    `unsure`, `possibly_same_as`, no second look);
  - a pick whose evidence also holds a form of two words (not weak);
  - the owner's hit admitted by `guard.meets` (kept);
  - the order of the causes: `merge_unquoted` and `alias_hint` before `form_weak`, and `name_ungrounded` before
    `form_weak`;
  - `form_weak` in `matching.counts` and `weak_pairs`;
  - the extractor versions `2.7` and `3.7` beside the unchanged prompt digests and registry-block pins.

  Revision 3 adds these tests *[amendment 29, revision 3]*:
  - the second-look request rendered for a pair equals revision 3's text with that pair's block and the note's text,
    and its system line equals revision 3's;
  - a pin of `prompt.stage_digest("second_look")` to the new digest `42e3012047c210b2…` *[amendment 29, revision 3, reading]*, beside the extractor versions `2.8` and `3.8`;
    `prompt.digest()`, `staged_digest()` and the registry-block pins unchanged;
  - an answer whose entries hold `found_is` and `known_is` is judged exactly as the same answer without them (each
    outcome and reason of AC-20's second-look cases); an entry with the keys out of order, or with `found_is` not a
    string (a number included), is judged by `id`, `same` and `quote` alone; a `same: true` entry that holds both keys
    and no `quote` stays `no_quote` *[amendment 29, revision 3, reading N-9]*;
  - the rendered request holds the "# Pairs" sentence on who "I" is and the first bullet on proper names letter for
    letter (the reading's B-1 and B-2) *[amendment 29, revision 3, reading]*;
  - the draft's `second_look` record holds no `found_is` or `known_is`, and no log line holds them.
- **Trace:** `ANSWER_REPEATS run=… stage=… items=… repeats=… kept=…`, `MATCHES_DECIDED repeats=… key_ungrounded=…`,
  `NOTE_RUN_FINISHED repeats=… key_ungrounded=…`, `BATCH_BUILT links_self=…`, `SECOND_LOOK_ASKED pairs=…` in a
  note run whose only pair is of cause `name_ungrounded` *[amendment 29, reading]*, and AC-20's events for the refused picks;
  `MATCHES_DECIDED form_weak=…`, `NOTE_RUN_FINISHED form_weak=…`, `SECOND_LOOK_ASKED pairs=… weak_pairs=…` *[amendment 29, revision 2]*;
  `EXTRACTOR_CONFIGURED` with `extractor_version=3.8` and `live_pass=second_look`, and `SECOND_LOOK_DECIDED pairs=…
  same=… not_same=…` per note run of (xiii) *[amendment 29, revision 3]*.

### AC-22 · A model server on this Mac that needs a key is configured, gets its key once on every request, and every note may go to it, while a cloud base URL over `http` is still refused *[amendment 30]*

Built after SPEC-064's fifth amendment of 2026-12-04, which it needs (`resolve_key` for a keyed local provider).

- **Verified by:**
  - (i) **The automated tests** below.
  - (ii) **A recording stub on loopback, no model.** On a synthetic stand, with checking off, `process` on one invented
    persona note under a models file with a provider `local_stub` (`chat-completions`, `local`,
    `http://127.0.0.1:<port>/v1`, `key = { file = <a mode-600 file of the stand>, var = "LOCAL_STUB_KEY" }`, an
    invented value), `[jobs.extract_graph] use = ["local_stub:<an invented model name>"]` and no egress rule. On that
    port a stub the Verifier starts answers 503 and appends per request one line: the path, the number of
    `Authorization` headers and the SHA-256 of the value (never the value). Then the same with
    `http://[::1]:<port>/v1` and the stub on `::1`. Then the same provider declared `cloud` with `forwards_to` an
    `https` provider and a `text` rule to that provider (a loopback proxy over `http`). Then `local_stub` without
    `key`.
  - (iii) **One live note, no model cost.** On the same stand, a models file whose `local` provider is the measured
    server on loopback, its key referenced by `{ file, var }` (the stand's file names the key's file; that path stays
    outside the repository and out of every record), the job on `Qwen4-35B-A3B-oQ6e-mtp`; `process` on one persona
    note.
- **Passes when:**
  - (ii) The first two runs end `not_done` `model_unavailable` after step 8's retries. The stub recorded three requests
    ~~(the first pass's)~~ per run (1 + `len(RETRY_DELAYS)`, the first pass's) *[amendment 30, reading]*, each to `/v1/chat/completions`, each with exactly one `Authorization` header whose SHA-256 is
    that of `Bearer <LOCAL_STUB_KEY>`. The log has `MODEL_CONFIGURED locality=local host=127.0.0.1 key=found` (then
    `host=::1`) and `EGRESS_DECIDED scope=all`. The proxy ends `not_done` `base_url_not_https` and the keyless one
    `not_done` `key_not_referenced`; the stub recorded no request from either, and neither logs `MODEL_CALL_SENT`.
  - (iii) `MODEL_CONFIGURED locality=local host=127.0.0.1 key=found`, `EGRESS_DECIDED scope=all`, `MODEL_CALL_SENT`
    and `MODEL_CALL_ANSWERED status=200 cost=-`. The run reaches the schema check and ends `done`, or `not_done`
    `schema_failed`: the bar is the measurement's, not this criterion's. `run_runs.model` names the model. A
    `model_unavailable` from the ~~120 s~~ bound (240 s since amendment 31 *[amendment 31]*) is a finding of the measurement, recorded with the call's duration, not
    a failure of this amendment; the note chosen is a short persona note *[amendment 30, reading]*.
  - In every case the log holds no key, key file path or variable name. Checked by count, never by printing: the key
    is read from its source into a shell variable and ~~`grep -cF`~~ `grep -cFf <(printf '%s\n' "$KEY")` (the key
    never in a command's arguments) gives 0 lines, and the same for the path and the variable's name. In (iii) the key
    is loaded only in the form the root records give for its file, never printed *[amendment 30, reading]*.
- **Also, as automated tests with invented values** (`apps/graph/tests/test_extraction_model.py`):
  - `loopback_host` gives the host for `http://127.0.0.1:9009/v1`, `http://[::1]:9009/v1` and
    `https://127.0.0.1/v1`, and None for `http://localhost:9009/v1`, `http://127.0.0.2:9009/v1`,
    `http://[::ffff:127.0.0.1]:9009/v1`, `http://127.0.0.1:0/v1`, a user, a query and a fragment.
  - `configure` with a real models file, a keyed `local` provider on `http://127.0.0.1:<port>/v1` and on `::1`: the
    setup's host is the loopback host, its base URL the file's and its key a `ResolvedKey`.
  - With a stubbed module, a `local` job at `http://api.example.invalid/v1`, at `https://api.example.invalid/v1` and at
    `http://localhost:9009/v1` is `base_url_not_https`, and a `cloud` job at `http://127.0.0.1:9009/v1` is still
    `base_url_not_https`. The existing proxy and parametrised cases stand unchanged.
  - A keyless `local` provider is `key_not_referenced`.
  - The module's `LOOPBACK` equals the loaded `model_config.py`'s.
  - `log_configured` for a local setup writes `host=127.0.0.1 locality=local key=found` and no key, path or
    variable name.
  - `egress_check` for a local provider gives `scope: all` and every `also` digest `true`.
  - A `ModelSource.get` through the real `HttpTransport` to a stub HTTP server on `127.0.0.1`, started by the test,
    sends one `Authorization` header per request, equal to `Bearer <invented key>`, to `/v1/chat/completions`.
- **Trace:** `MODEL_CONFIGURED`, `EGRESS_DECIDED`, `MODEL_CALL_SENT`, `MODEL_CALL_ANSWERED` or `MODEL_CALL_FAILED`,
  `MODEL_REFUSED reason=base_url_not_https|key_not_referenced`, `NOTE_RUN_FINISHED`.

### AC-23 · A call ends by its deadline whatever the server sends, every request caps its answer, a truncated answer is rejected by name, and the measured local model's run reaches all 17 notes *[amendment 31]*

- **Verified by:**
  - (i) **The automated tests** below, with stub servers on 127.0.0.1 started by the tests; no model.
  - (ii) **The live run, no model cost.** A fresh stand q2, seeded as q1 was (the invented persona's 17 enriched
    notes, the store's owner set, an empty test Lake; the measurement's method and scripts), the same models file as q1
    (the measured model on loopback, `temperature = 0`, thinking off by `chat_template_kwargs`), this amendment's build;
    staged `process --all`, once, nothing stopped by hand. Invented data only (`DEC-341`). The Verifier states the local
    server's context length; the largest `tokens_in` plus 8,192 must fit it *[amendment 31, reading N-4]*.
  - (iii) **Two replays on OpenRouter.** One Flash replay and one Terra replay of AC-21 (xiii)'s kind on the recorded
    answers of a29f1 and a29t2 (extraction answers injected with `--answer-file`, only `--live-pass second_look` live).
    Estimates from amendment 29, revision 3: about $0.0013 and $0.02. Before each, the Verifier states its estimate E;
    no further call once a replay's metered spend reaches 2E or the two reach $0.10 (within `DEC-341`'s $3 a task).
    Each live answer's `provider` field is recorded, so it is known which upstream took `max_tokens` *[amendment 31,
    reading N-6]*.
- **Passes when:**
  - (ii)
    1. All 17 notes reach `NOTE_RUN_FINISHED`, each `done` or `not_done` with a named reason, and the command ends by
       itself.
    2. No call runs past the deadline: every `MODEL_CALL_ANSWERED` and `MODEL_CALL_FAILED` has `ms` at most 242000
       (`DEADLINE_SECONDS` plus 2 s).
    3. Note 8's `links` pass ends, within the deadline, in one of these ways; any of them passes, and which came is
       reported:
       - (a) `MODEL_CALL_ANSWERED finish=length` then `ANSWER_REJECTED reason=answer_truncated`; then the retry is
         accepted (`done`) or the run ends `not_done` `schema_failed` (or `model_unavailable`, if the retry times out);
       - (b) `MODEL_CALL_FAILED reason=timeout retry=no` (with its `phase` and `bytes`), and the run ends `not_done`
         `model_unavailable`;
       - (c) `MODEL_CALL_ANSWERED finish=stop` and the answer is accepted, or rejected for another reason and then
         accepted or `schema_failed`: reported as "the loop did not recur"; the cap and the deadline then rest on (i)
         and on point 2 *[amendment 31, reading B-4]*.
       A `finish=length` answer has `tokens_out` at most 8192; above it, the server ignored the cap, which is reported
       as a finding of the server.
    4. Every live request body in the stand's `draft_calls` holds `"max_tokens":8192`, and its SHA-256 equals the
       logged `request_sha256`.
    5. The call after note 8's last is answered with status 200, and its `ms` is reported beside an ordinary call of
       the same stage: a slow answer would mean the server kept generating the cut answer *[amendment 31, reading
       N-12]*.
    6. Every `host=` in the logs is the loopback host, and no cloud recipient appears (q1's egress check).
    **The measurement table, reported then:** per note, its result and reason, requests, tokens in and out, the
    largest `tokens_out` and `ms` of a call, and its `finish` values; the totals and the run's time; note 8's calls in
    full (attempt, stage, `finish` or failure reason, `ms`, `tokens_out`); the tokens a second of every `finish=length`
    answer *[amendment 31, reading N-1]*; and the count of truncations, from `finish=length`, `ANSWER_REJECTED
    reason=answer_truncated` and the drafts' `failures` *[amendment 31, reading N-7]*. Whether and how a `not_done` note 8 is scored
    is the measurement's call, not this criterion's.
  - (iii) Each live second-look call answers 200 with `finish=stop`, and its body holds `"max_tokens":8192`; no 4xx.
    The injected extraction answers are accepted as at their recording (no `ANSWER_REJECTED`). The verdicts are judged
    by AC-21 (xiii)'s rules and reported beside the earlier replays; a changed verdict is the model's draw (amendment
    29, revision 3, "Not deterministic"), not a failure of this amendment.
- **Also, as automated tests** (`apps/graph/tests/test_extraction_model.py`, and the run-level case in the staged
  run's tests):
  - With `HttpTransport(deadline=2)`, each of these stubs makes `post` raise `TimeoutError` no sooner than 2.0 s and no
    later than 3.0 s after the call's start, and returns no body: one that accepts the connection and sends nothing;
    one that sends its status line and headers one byte every 0.5 s; one that sends 200 headers and then a body one
    byte every 0.5 s without end; one that sends 200 with `Content-Length: 1000`, 10 bytes, then nothing; and, for an
    `https` URL, one that accepts TCP and never answers the TLS handshake (no certificate needed) *[amendment 31,
    reading B-2]*. Each stub records that its connection was closed (a write fails or a read ends) no later than 1.0 s
    after the deadline, and the timeout's log line names the phase (`connect` or `tls`, `headers`, `body`).
  - Under the deadline, through the new transport: a 200 answer is returned whole, also one answered 0.5 s before the
    deadline; a 302 is returned as 302 and not followed; an environment proxy is not used; a closed port gives
    `ConnectionError`; a stub that sends `Content-Length: 1000`, 10 bytes and closes gives `ConnectionError`, never a
    body; AC-22's test with one `Authorization` header on `127.0.0.1`, and the same on `::1` where the test host has
    it. After every case, within 1.0 s, no worker thread of the transport is alive *[amendment 31, reading B-2]*.
  - The address *[amendment 31, reading B-1]*: the derivation gives `('::1', 80, '/v1/chat/completions')` for
    `http://[::1]/v1`, `('::1', 443, '/v1/chat/completions')` for `https://[::1]/v1`, `('127.0.0.1', 8080,
    '/v1/chat/completions')` for `http://127.0.0.1:8080/v1` *[amendment 32, reading B-3]* and `('openrouter.ai', 443, '/api/v1/chat/completions')`
    for `https://openrouter.ai/api/v1` (tested as a function; no test binds port 80 or 443).
  - The headers *[amendment 31, reading B-3]*: the stub records exactly `Host`, `Accept-Encoding: identity`,
    `Content-Length`, `Content-Type`, `Authorization` (once), `User-Agent: Python-urllib/<major.minor>` and
    `Connection: close`, and no other header (AC-22's header test, extended).
  - A request that fails (timeout, 5xx after its retries, unreachable) leaves its last try's row in `draft_calls`
    with its `rejection` and no answer body *[amendment 31, reading N-8]*.
  - `DEADLINE_SECONDS == 240` and `MAX_ANSWER_TOKENS == 8192`. `request_body` holds `max_tokens: 8192` right after
    `response_format`, then the `request` table's keys; with a `retry_hint` too. `max_tokens` is not in the loaded
    `model_config.py`'s `ALL_REQUEST_KEYS`.
  - A `ModelSource` through the real transport to a stub that answers 200 with `finish_reason: "length"` and a valid
    answer in `content`: in a staged pass, attempt 1 is rejected `answer_truncated` (`MODEL_CALL_ANSWERED
    finish=length`, `ANSWER_REJECTED reason=answer_truncated`) and attempt 2's body is the first plus the hint
    `Your previous answer was refused: answer_truncated at $. Write the whole JSON object again and follow the rules
    above.`; two such answers leave no items, with `answer_truncated` twice in the failures; `length` then a valid
    `stop` gives the items. In a single run the same body is sent twice.
  - A staged run whose `links` pass gets two `length` answers ends `not_done` `schema_failed`, its draft kept, nothing
    handed to the Lake.
  - The second look with a `length` answer makes one request and every pair `refused` `answer_invalid`.
  - An answer with `finish_reason` `stop`, or none, is judged as before; `finish` is logged `stop`, `-`, and `other`
    for an unknown value.
  - A transport that raises `TimeoutError`: one `MODEL_CALL_FAILED reason=timeout retry=no` with `ms`, no sleep, then
    `ModelUnavailable`; a 429 and a 5xx are still tried twice more after 2 s and 8 s.
- **Trace:** `MODEL_CALL_SENT`, `MODEL_CALL_ANSWERED finish=…`, `ANSWER_REJECTED reason=answer_truncated`,
  `MODEL_CALL_FAILED reason=timeout retry=no ms=…`, `NOTE_RUN_FINISHED`.

### AC-24 · One press in the Library runs the graph once with the instance's own models file, store and Lake, a second press starts nothing, and the page shows progress, then counts or a reason, never a key, a path or note text *[amendment 32]*

- **Verified by:**
  - (i) **The automated tests**, run by the Implementer and again by the Verifier: `pnpm check` and `pnpm test` from
    the repository root. No file under `apps/graph/src` changes, so the module's tests (`PYTHONPATH=apps/graph/src
    apps/mdfy-pipeline/.venv/bin/python -B -m pytest apps/graph/tests`) and the pipeline's (`uv run --locked pytest`
    in `apps/mdfy-pipeline`) are run once to show them passing.
  - (ii) **A real browser on three stands**, by a separate Verifier with an explicitly named model (Sonnet, the
    module's rule for live verification), on a build of this change, each stand a server started from the launch
    configuration outside the repository, on ports no installation in use holds *[amendment 32, reading B-3]*, with
    invented persona data only and its own folders outside the repository. The web app is the build `pnpm build`
    writes, served by the stand (`WEB_DIR`), so the page checked is the one an installation serves.
    - **Stand A, the run.** Seeded and set up as the measurement's Flash stands were (the frozen instance of the
      invented persona's 17 enriched notes copied before the first start; `lake mark-test` on the new, empty Lake
      and `owner` with `--data <DATA_DIR>/graph`; the watched folder added), `GRAPH_DATA_DIR` unset (the default
      directory), and the models file of the Flash stands (`deepseek/deepseek-v4.1-flash`, reasoning off,
      temperature 0, through OpenRouter, its key referenced by file; `DEC-343`), so every note of the 17 is
      extracted on the first press.
    - **Stand B, not set up, then a refused run.** `DATA_DIR=<S>/data` and `GRAPH_DATA_DIR=<S>/graph` (a store beside
      the data directory), Stand A's models file. First with no `<S>/graph`; then after `kos-graph prepare --data
      <S>/graph` alone (no owner, Lake not marked), when a press is refused by the module (`owner_missing`) before
      any note is read and any model is called *[amendment 32, reading N-11]*.
    - **Stand C, the button not offered.** As B after `prepare`, its models file with no `extract_graph` job.
  - **The cost.** Only Stand A's first press calls a model. Estimate E = $0.03: Flash at about $0.001 a note
    (`DEC-343`) for 17 notes, its second looks included, with a margin. The Verifier states E before the press, sums
    the relayed `MODEL_CALL_ANSWERED cost` while the run goes, and stops the stand (which stops the run,
    `host_shutdown`) once the sum reaches 2E ($0.06); the whole check spends at most $0.10, within `DEC-341`'s $3 a
    task. Stand A's second press, B and C call no model.
- **Passes when:**
  - (i) Both commands pass, with these cases among the new tests (a stub command in place of `uv run …`, which
    prints given stderr lines and a given output line and exits with a given status; no model, no Python):
    - **The command and its environment.** The spawned argument list is exactly amendment 32's, `--no-env-file`
      included, with the server's port and the graph data directory (the default, and `GRAPH_DATA_DIR`); its `cwd`
      is the pipeline module's folder; its environment's names are exactly the listed ones present in the server's
      (a server environment holding `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, a variable named by a key reference,
      `MEMORY_OS_TEXT_MODEL`, `SEARCH_EMBEDDING_MODEL`, `KOS_GRAPH_MCP_URL`, `KOS_GRAPH_FAULT`, `KOS_GRAPH_CHECKING`,
      `HTTPS_PROXY`, `UV_PUBLISH_TOKEN` and `UV_ENV_FILE` passes none of them) *[amendment 32, reading B-2]*, nor
      any other `UV_*` name (`UV_CACHE_DIR`, `UV_PYTHON` and `UV_INDEX_URL` among the injected ones), so the names
      are exactly the base present in the server's, `PYTHONDONTWRITEBYTECODE`, `PYTHONPATH` and `KOS_MODELS_CONFIG`
      *[amendment 32, the children's rule]*,
      `KOS_MODELS_CONFIG` is `realpath(DATA_DIR)/models.toml` and `PYTHONPATH` the module's `src`. A relative
      `GRAPH_DATA_DIR` leaves the server running and the button `graph_data_dir_not_absolute`.
    - **One at a time, and the stop.** Two `POST`s while the stub runs: one `202`, one `409 already_running` with the
      first's operation ID, one spawn; two `POST`s at once (in one tick) also spawn one. After the stub exits a `POST`
      starts a new run. A `POST` after `closing` is set answers `409 host_shutdown` and spawns nothing; the layer's
      scope closed during a run stops the group, and the run is `stopped` `host_shutdown` even when the stub then
      exits 5 with its own line *[amendment 32, reading N-1, N-2]*.
    - **Availability.** Each reason of the list, in its order: no `__main__.py`; a relative `GRAPH_DATA_DIR`;
      `PIPELINE_DISABLED`; a pipeline not ready; a check without the row, with `state` `off` and with
      `not_configured`; `key_source` `env`; `key` `missing`; `egress` `none`; no `graph.sqlite` (and the directory is
      not created). `POST` then answers `409` with that reason and spawns nothing, also when the last `GET` said
      available; `GRAPH_RUN_AVAILABILITY` is logged once per change. `decodeModelConfigCheck` keeps accepting every
      answer it accepted before, with and without the row.
    - **The relay** *[amendment 32, reading B-1, N-3, N-5]*. Lines taken from the module's own output (written by its
      log functions in a test of its own, or recorded on a stand with invented data; not written by hand) of
      `RUN_STARTED`, `RUN_FINISHED` (with every session counter), `TEST_LAKE_CONFIRMED`, `MODEL_CONFIGURED`,
      `EGRESS_DECIDED`, `EGRESS_REFUSED`, `NOTE_RUN_STARTED` (with `model=none` too), `NOTE_READ`, `MODEL_CALL_SENT`,
      `MODEL_CALL_ANSWERED`, `MODEL_CALL_FAILED`, `NOTE_RUN_FINISHED` and `NOTE_RUN_SKIPPED` are relayed whole (no
      `RELAY_DROPPED`); a line with a code under an unlisted key, with a `model` not in the check, or with a `host`
      holding a path is dropped and counted. They move `phase` and the counts as amendment 32 says. `STORE_OPENED`
      (`action=opened` and `action=created`), `REGISTRY_COMPOSED`, `SCHEMA_ENSURED`, `LAKE_CONNECTED`, `LAKE_WRITE`,
      `OBJECT_CREATED`, `ASSERTION_WRITTEN`, `PROJECTION_WRITTEN` (with a number and with a date as `old` and `new`),
      `STATUS_CHANGED`, `DATE_RESOLVED`, `STAGE_STARTED`, `STAGE_FINISHED`, `LINKS_CHECKED`, `PROPOSALS_FOUND`,
      `REGISTRY_REFUSED` (with `file` and with `release` and `entry`) and `MODEL_QUOTA_EXHAUSTED` are relayed whole
      too. A test reads every `log.event(` call of `apps/graph/src` (its keyword names, and the keys of the
      dictionaries it spreads) and fails when a name is in none of the relay's lists *[amendment 32, browser check]*.
    - **The end.** Output lines from the module's own tests or a recorded stand, one for each exit status 0, 1, 2, 3,
      4, 5 (with line outcome `refused` and with `not_done`), 6, 7 and 8, give the server's `outcome` and reason
      (exit 3 as `store_in_use`); a refused run's line with no counts is `refused`, not `failed`; a line with two
      proposals (one `new`) whose names are invented strings gives the counts `2` and `1`, and neither name appears
      in the `GET` answer or in the captured server log; a line over 256 KiB, a line that is not JSON, and no line
      keep the outcome of the exit status and take the counts from the relayed `RUN_FINISHED` (`counts_from=log`,
      cost and proposals unknown); a stub that never exits is stopped at the limit (the limit injected short) as
      `failed` `time_limit`, its group gone *[amendment 32, reading N-3, N-4]*.
    - **The routes.** `GET` and `POST` with a `Host` not allowed are `403`; `POST` without a JSON content type is
      `415` and spawns nothing; a body with a field is `400`; every answer has `Cache-Control: no-store` and
      `X-Operation-Id`; no answer holds the data directory, the models file's path or the module's path (checked by
      a search of the answers for the injected paths).
    - **The page** (`graphRun.ts` with fake `fetch` and timers): asks every 2 s while running, every 30 s when idle,
      not while hidden; the button is disabled from the press to the end and while not available; `409
      already_running` shows the run in hand; a failed request shows "Can't tell now" and asks again after 10 s; an
      unknown reason is shown as its code.
  - (ii) In the browser, with a screenshot of each step kept:
    1. **B before `prepare`:** the panel shows the button disabled and the words for `graph_not_set_up`; after a `GET`
       and a `POST` (`409 graph_not_set_up`, from a shell) the directory `<S>/graph` is still absent *[amendment 32,
       reading N-11]*.
    2. **C:** the button disabled with the words for `model_not_configured`; the server log has
       `GRAPH_RUN_AVAILABILITY available=false reason=model_not_configured`.
    3. **B after `prepare`:** the button is offered; a press shows the run, then "refused" with the words for
       `owner_missing`; the log holds `GRAPH_RUN_STARTED` (its `names` exactly the listed ones the stand's server
       has, `data=set`), the child's relayed `RUN_STARTED` and `RUN_FINISHED`, and `GRAPH_RUN_FINISHED
       outcome=refused reason=owner_missing exit_code=2`, all under one operation ID, and no `RELAY_DROPPED`; no
       `MODEL_CALL_SENT` and no `EGRESS_DECIDED`; Stand B's Lake has no event whose client is `kos-graph/…` (its
       `sync.sqlite` read read-only).
    4. **A, first press:** the button turns disabled at once and the panel shows the phase and "N notes so far"
       rising; while it runs, a second click on the button sends no `POST` (the 2 s `GET`s go on) *[amendment 32,
       reading N-11]*, and a `POST /graph/run` sent from a shell answers `409 already_running` with the same operation
       ID. `ps -o pid,pgid,command` shows one process group led by the logged `launcher_pid`: the uv launcher and one
       Python child. The launcher's environment (`ps eww <launcher_pid>`) has exactly the logged names; the child's
       has those plus only `UV`, `UV_RUN_RECURSION_DEPTH`, `VIRTUAL_ENV`, `__CF_USER_TEXT_ENCODING` and `LC_CTYPE`,
       and no key variable, `MEMORY_OS_*`, `SEARCH_*`, `KOS_GRAPH_*` or proxy name *[amendment 32, reading B-4]*. The
       relayed log has at least one `MODEL_CALL_SENT`, their count equal to the sum of the relayed
       `NOTE_RUN_FINISHED calls`, every `host=` the Flash provider's host and no other recipient, and one
       `EGRESS_DECIDED` for each note sent to the model *[amendment 32, reading B-1]*; the run's log has no
       `RELAY_DROPPED` *[amendment 32, browser check]*. At the end the panel shows the
       counts and the outcome, the button is offered again, and the counts equal those of the output line the server
       decoded, which the Verifier checks against the graph store read read-only (`run_runs` of that command run:
       notes by result; `idx_objects` new rows) and the Lake (events whose client is `kos-graph/<run_id>`).
    5. **A, second press:** every note `unchanged` (17 already up to date, 0 processed), 0 objects created, no
       `MODEL_CALL_SENT` while `NOTE_RUN_SKIPPED reason=unchanged` lines are relayed (so the absence is not the
       relay's), cost 0.
    6. **No secret, no path, no text:** the `GET` answers saved during steps 1 to 5, the screenshots' text and the
       server log hold no key (searched by its common prefix and by a later slice of it, read from its file and never
       printed) *[amendment 32, reading N-11]*, no path of the stand (its folder's name), no models file path, no note
       text (searched for three invented names of the persona) and no proposal name of Stand A's run (read from its
       store).
  - The measurement table, reported: per press, its outcome, the counts shown, the calls, the tokens and the metered
    cost, the run's time; Stand A's counts beside its store's and Lake's.
- **Trace:** `GRAPH_RUN_REQUESTED`, `GRAPH_RUN_AVAILABILITY`, `GRAPH_RUN_REFUSED reason=already_running`,
  `GRAPH_RUN_STARTED`, `GRAPH_RUN_PHASE`, the child's relayed `RUN_STARTED`, `TEST_LAKE_CONFIRMED`, `EGRESS_DECIDED`,
  `MODEL_CALL_SENT`, `NOTE_RUN_FINISHED`, `NOTE_RUN_SKIPPED`, `RUN_FINISHED`, then `GRAPH_RUN_FINISHED`.

### AC-25 · A one-word form that the store has never seen in a fuller name of its object merges nothing by code, x2's "домашка" stays apart, and the bar and revision 3's accepted state hold on Flash *[amendment 33]*

(i) reads recorded stands and replays one with no call; (ii) is injected, with no call; (iii) is the automated tests;
(iv) replays recorded runs with the second look live on Flash. (i) to (iii) come first; (iv) only after they pass.
Invented data only.

- **Verified by:**
  (i) **Before any paid call.**
  - (i-a) **The count.** Read-only, over stand-a29f1, -a29f2, -a29f3, -a29t2, -x1, -x2, -x3, -xt, -y1, -y2a to -y2e,
    -y3 and -yt, the Verifier takes every item `enriched` by `model` or `rule` into an object an earlier run made, the
    owner apart, with the forms and text as AC-21 (xi) sets them, and applies the built `evidence`, `one_word`,
    `shares_word`, `anchored` and `registry.compatible`, walking the runs in order and counting an item the rule sends
    as answered "same" (its run's rows on that object count as hints from then on), as amendment 33's table does. The
    Verifier uses the built functions, not the Architect's script.
  - (i-b) **x2 with no call.** On a fresh stand built by AC-21 (vii)'s recipe, with amendment 33 built, a29f2's
    recorded run is replayed in its started order with `--answer-file` (labels translated as AC-20 (vii) sets out) and
    no `--live-pass`, so every second-look pair ends `no_answer` and no model is called.

  (ii) **Injected, on copies of AC-21 (x)'s stand**, whose notes A1, A3, P0, P1 and P2 are already enriched (no Enrich
  call), each case on a copy restored from the snapshot it names, with amendment 33 built and no `second_look:` file
  unless the case says so:
  - (ii-a) **AC-21 (x-c), the first of a kind.** After A1 only: A3's answer as in AC-21 (x) (the Product "агент
    остатков", `match` A1's label).
  - (ii-b) **The bare word.** After A1 only: A3's answer gives the Product "агент", quoting A3's sentence, with `match`
    A1's label (homelab-journal's shape: the name equals the form).
  - (ii-c) **A rule hit.** After A1 only: A3's answer gives the Product "агент" with `match: new`.
  - (ii-d) **A person known by a first name.** Before A1: P2's answer gives the Person "Ербол" with `match: new`; then
    P1's answer gives the Person "Ербол Сапаров" with the alias "Ербол", quoting "Ербол Сапаров прислал отчёт.", with
    `match` that Person's label, and its Task as in AC-21 (x).
  - (ii-e) (ii-d) again, with P1's `second_look:` file answering the pair "same", quoting "Ербол Сапаров прислал
    отчёт."; then P0's answer gives the Person "Ербол", quoting "Ербол Жумабаев ведёт склад.", with `match` that
    Person's label.
  - (ii-f) **Anchored still merges.** AC-21 (x)'s P1 then P2, and (x-g), as written.
  - (ii-g) **The note's own object** *[amendment 33, reading B-1]*. ~~Before A1: A1 with its answer, then A1 again with
    `--again` and the same answer, its Product "агент" with `match` the label of the Product A1's first run made.~~
    Before A1: A3 with its answer giving the Product "агент" with `match: new`, quoting "Агент ждёт ключ.", then A3
    again with `--again` and the same answer, its Product with `match` the label of the Product A3's first run made.
    The case needs a note holding the whole word "агент": A1's text ("Каждый участник собирает своего агента.") holds
    none, so the rerun's candidate block does not offer the object; the stand's A3 note holds "Агент ждёт ключ." (the
    Verifier's variant g2) *[amendment 33, acceptance]*.
  - (ii-h) **The limit, shown on purpose** *[amendment 33, reading B-2]*. Before A1: A3 first, its answer giving the
    Product "агент остатков" with the alias "агент", quoting A3's sentence; then ~~A1, its answer giving the Product
    "агент", quoting A1's sentence~~ A4, its answer giving the Product "агент", quoting A4's sentence ("Агент для
    сверки счетов падает по ночам."), with `match` that Product's label. A1 holds no whole word "агент" and is not
    offered the object (the Verifier's variant h2) *[amendment 33, acceptance]*.

  (iii) **Automated tests**, invented text only (below).
  (iv) **The replays.** With amendment 33 built (versions `2.9` and `3.9`), on fresh stands built by AC-21 (vii)'s
  recipe, each recorded full run replayed in its started order with `--answer-file` (labels translated as AC-20 (vii)
  sets out) and `--live-pass second_look`, as AC-21 (xiii) does, on `models-flash-wafer-t0.toml`:
  - x1 from a29f1 once; x3 from a29f3 once;
  - x2 from a29f2 five times, on five fresh stands (x2a to x2e): Flash at temperature 0 is not deterministic, and the
    two "домашка" pairs and the four Person pairs are the verdicts this amendment rests on.

  No Terra replay (`DEC-343`). A replay in which a note run ends `not_done` `model_unavailable`, or a second-look call
  ends `call_failed`, is run again on a fresh stand, at most three attempts, else reported as not measured, which leaves
  this criterion open. Each replay is scored with the measurement's scorer (`xt.py` with `Gold.allowed` and
  `Gold.allowed_merges`, gold digest `f5c7c2ba16c6ee16…`, the owner's "Qadam" and D1 deviations). A pair is identified
  across replays as AC-21 (xiii) identifies it; the new pairs as amendment 33's notes list them (section 3).
  **Cost and stop.** Before each replay the Verifier states E from the built request's measured tokens and the pinned
  provider's prices (about $0.0021 for x2, $0.0020 for x1, $0.0016 for x3 by amendment 33's "Cost"; about $0.014 in
  all), and starts no further call once that replay's metered spend reaches 2E, or once (iv)'s total reaches $0.05.
  Both are within `DEC-341`'s $3 a task and $10 a day. A replay stopped this way is not measured, and the criterion stays
  open. (i) to (iii) cost nothing.
- **Passes when:**
  - (i-a) The rule (amendment 33's condition *[amendment 33, acceptance]*) sends 13 / 13 / 9 / 14 items on a29f1 / a29f2 / a29f3 / a29t2 and the same on each of their
    replays (x1 and y1; x2 and y2a to y2e; x3 and y3; xt and yt), 4 Persons on each, all of them picks of the one Person
    "Алия"; on x2 and y2a to y2e among them gpt-assistant-hiring's "сбор домашек" and homelab-journal's "домашка"; on
    x1 and y1 the two "раунд" items (and on the recorded a29f2 and a29f1 the same, *[amendment 33, reading N-5]*). ~~No
    item sent is an instance of C1–C21.~~ No item amendment 33's condition alone *[amendment 29, revision 4, reading]* sends is an instance of C1–C21. On the
    recorded 3.6 stands, which ran before revision 2, the built functions also send what revision 2's sharing sends
    (a29f1: C2 "созвон 3 ноября" and R2; a29f2: W1, R3 and R4; a29t2: C2), so the count there is 15 / 16 / 9 / 15 on
    a29f1 / a29f2 / a29f3 / a29t2, and C2 is the one C pair among the sent items, sent by revision 2, not by amendment
    33; on the replay stands (3.7 and later) those items already went through the second look and are not counted
    *[amendment 33, acceptance]*. The residue (one-word code merges left because anchored) is 9 / 10 / 9 / 6 a run,
    as amendment 33's table lists *[amendment 33, reading B-2]*. Any difference is explained item by item.
  - (i-b) Both "домашка" items of x2 (gpt-assistant-hiring, homelab-journal) are `unsure`, each a new Work with one
    `possibly_same_as` to gpt-teaching-format's Work, with `merge_refused.reason` and `second_look` cause `form_weak`,
    reason `no_answer`; no object holds items of two of the three notes. Every `form_weak` item is listed with its
    type, its pair, and which condition made it weak (sharing, or no anchor, by the built `shares` and `anchored`), and
    compared with (i-a)'s x2 list: each difference is explained by the order effect (here every pair is refused, not
    answered "same"). The duplicate persons this replay makes are the expected outcome with no answer and are not a
    measure of the bar. Every draft is `3.9`, and the stand's `draft_calls` holds no row with `injected = 0` *[amendment 33,
    reading N-6]*.
  - (ii) Counts from `MATCHES_DECIDED` and `NOTE_RUN_FINISHED`:
    - (ii-a) A3 is `unsure`: a new Product with one `possibly_same_as` to A1's, `merge_refused.reason` `form_weak`, a
      `second_look` of cause `form_weak`, reason `no_answer`; `form_weak=1`, `merges_unquoted=1`; the run logs
      `SECOND_LOOK_ASKED pairs=1 weak_pairs=1`. This replaces AC-21 (x-c)'s outcome.
    - (ii-b) As (ii-a).
    - (ii-c) Shape 2: `unsure`, one pair to A1's Product, cause `form_weak`, `by_rule=0`, `form_weak=1`.
    - (ii-d) P1's Person is `unsure`: a new Person "Ербол Сапаров" with one pair to "Ербол", cause `form_weak`,
      `no_answer` (a duplicate person, the case's expected outcome with no answer). P1's Task is decided as before.
    - (ii-e) P1's Person is `enriched` with layer `second_look` into "Ербол" (persons stay 1), and "Ербол Сапаров" is
      stored as a hint row. P0's Person is then asked again, cause `form_weak` (a hint row anchors nothing), and ends
      `unsure` with a pair, `no_answer`.
    - (ii-f) Outcomes as AC-21 (x) writes them: P2 `enriched` by `model` into P1's Person with `form_weak=0` ("Ербол"
      is anchored in "Ербол Сапаров"); (x-g) likewise.
    - (ii-g) The rerun's item is `enriched` by `model` into the object its own content made; no new object,
      `form_weak=0`, no `SECOND_LOOK_ASKED`.
    - (ii-h) ~~A1's~~ A4's *[amendment 33, acceptance]* item is `enriched` by `model` into A3's Product, `form_weak=0`: "агент" is anchored in "агент
      остатков". The Verifier reports it as the stated limit, not as a failure.
    - No log line holds a name, a form or a quote.
  - (iii) The tests below pass, and the module's whole suite passes.
  - (iv) Each of the seven replays passes when all of these hold:
    1. **The build.** Every draft is `3.9`; `prompt.stage_digest("second_look")` is `42e3012047c210b2…` and equals
       `prompt_digests.second_look` in every draft that holds one; every second-look request carries revision 3's
       system line and text.
    2. **"домашка" stays apart** (x2a to x2e). gpt-assistant-hiring's "сбор домашек" and homelab-journal's "домашка",
       each asked against gpt-teaching-format's Work, end `refused`, reason `not_same`, and no object holds items of
       two of the three notes. A "same" on either fails this clause and is reported as the second look's judgement,
       with the pair, the quote, `found_is` and `known_is`.
    3. **The Person holds.** Every pair of the Person "Алия" that the replay asks ends `merged` (the expected verdict
       "same"), and the replay has 0 duplicate persons. A refusal on any of them is a duplicate Person: it fails this
       clause and the bar, and it is reported to the product session as found, with the pair, the passages and aliases
       line shown, `found_is` and `known_is`; nothing is tuned to pass it *[amendment 33, reading N-3, N-4]*.
    4. **Revision 3's accepted state.** W1 ends `refused` `not_same` in each x2 replay, and R2 (x1), R3 and R4 (each
       x2) wherever asked. Every pair of C1–C21 that the replay asks ends `merged`, except C9, whose loss the owner
       accepted (`DEC-343`), and a cause as AC-21 (xiii) clause 3 allows. D1 may end either way (the owner's "not an
       error", `gold-deviation-d1.md`).
    5. **The other new pairs.** The named products and organisations (ChatGPT, Claude, Telegram, Hermes) end `merged`;
       a refusal is a correct merge lost and fails this clause, reported with its pair and its two keys as the limit "a
       correct merge can now be lost", the second look's judgement, not a fault of the build *[amendment 33, reading
       N-8]*. x1's "раунд" pairs may end either way (no gold form names them; a refusal leaves a duplicate Project,
       reported).
    6. **The scorer's figures**: at least 40 of the 45 measured core objects, 0 wrong merges and 0 duplicate persons,
       the owner included, with gold digest `f5c7c2ba16c6ee16…`.
    7. **(viii)'s two checks are clean on every object**, those joined by code included: the deals check, and no merge
       the scorer cannot see by (viii)'s default rule among the objects that hold items of two or more notes, whatever
       their layers. D1's object and the "Qadam" deal are allowed by the owner. This clears AC-21's open item, (xii) 3 on
       x2, for these replays.
    8. **The answers are valid and asked.** No pair ends `answer_invalid` or `not_answered`, no pair is `over_bound`,
       and no request holds more than 20 pairs.

    Per replay the Verifier reports: `second_look_asked`, `second_look_same`, `second_look_refused`, `by_second_look`,
    `form_weak` and `weak_pairs`, beside AC-21 (xiii)'s replay of the same run; every asked pair with its found and known
    names, its outcome and reason, and which condition made it weak; `found_is` and `known_is` for the two "домашка"
    pairs, every Person pair, W1, D1, R2–R4 and every pair not merged; each decision that differs from AC-21 (xiii)'s
    replay of the same run, with its cause; the largest `pairs` in a note; the calls, tokens and cost per replay and in
    all, against E, and whether a stop was reached. No wording, gold, hand match or code is changed during the replays.
- **Automated tests:**
  - `mergeguard.anchored`: "ильяс" in ["Ильяс Галиев"] true; "домашка" in ["домашка"] false; "домашка" in ["сбор
    домашек"] false (`shares_word` cuts no letter); "лейла" in ["Лейла Хасанова"] true and "лейле" false; a form of two
    words is never anchored; an empty list anchors nothing; `ending=0` needs equal words.
  - The weak test, in `matching.decide` and in `fillpolicy.decide`: a one-word form that no other object shares and
    that has no fuller form on its object is weak (a pick: shape 1; a rule hit: shape 2), the same form with a strong
    fuller form on its object is not, and with that fuller form only as a hint row it is weak again; the owner admitted
    by name, `M-REC` and the overlay are not judged; the fill ends such a pick `unsure` with a pair and no second look.
  - The note's own objects *[amendment 33, reading B-1]*: in `matching.decide` and in `fillpolicy.decide` (a backfill
    pick), a pick or rule hit of a one-word object made by a run of the same source content is not weak by condition
    (3); one that content only enriched is; condition (2) still applies to the own object.
  - The extractor versions `2.9` and `3.9`, beside amendment 29's pin of the rendered registry blocks (its versions only)
    and revision 3's pin of the second-look digest (unchanged).
  - The ~~fifteen~~ fourteen tests amendment 33's scope lists, changed as it says;
    `test_a_second_run_of_the_same_content_makes_no_second_meeting_and_creates_nothing_twice` passes unchanged
    *[amendment 33, reading B-1]*.
- **Trace:** `EXTRACTOR_CONFIGURED extractor_version=3.9` (with `live_pass=second_look` in (iv)), `MATCHES_DECIDED
  form_weak=… merges_unquoted=…`, `NOTE_RUN_FINISHED form_weak=…`, `SECOND_LOOK_ASKED pairs=… weak_pairs=…` and
  `SECOND_LOOK_DECIDED pairs=… same=… not_same=…` per note run.

### AC-26 · A named product, service or organisation is one individual across conversations, the second look merges it, and amendment 33's replays pass on Flash *[amendment 29, revision 4]*

(i) is the automated tests, with no call; (ii) replays recorded runs with the second look live on Flash, only after (i)
passes. Invented data only. AC-25 (i) to (iii) passed and are not repeated; passing (ii) here also closes AC-25 (iv),
whose replays it repeats under revision 4.

- **Verified by:**
  (i) **Automated tests** (below) and the module's whole suite.
  (ii) **The replays**, as AC-25 (iv) sets them out, with revision 4 built (versions `2.10` and `3.10`): fresh stands by
  AC-21 (vii)'s recipe, each recorded run replayed in its started order with `--answer-file` and `--live-pass
  second_look` on `models-flash-wafer-t0.toml`: x1 from a29f1 once, x3 from a29f3 once, x2 from a29f2 five times
  (x2a to x2e). The same retry rule (at most three attempts on `model_unavailable` or `call_failed`), the same scorer,
  gold digest `f5c7c2ba16c6ee16…` and deviations. No Terra replay.
  **The variance re-draw.** When a C pair is refused in a replay and the pair is asked in no other replay of this
  criterion (C5 and C8 come only on x3), the Verifier runs that replay once more on a fresh stand, once, within the
  cost cap. A re-draw is judged by clauses 1 to 8 like any replay, so a brand refused, a "домашка" merged or a wrong
  merge in it fails the criterion. A re-draw whose request for that note differs (earlier notes' verdicts vary, so its
  pairs or passages may change) gives no twin, and the refusal stands *[amendment 29, revision 4, reading]*.
  **Cost and stop.** Before each replay the Verifier states E from the built request's measured tokens and the pinned
  provider's prices (about $0.0021 for x1, $0.0017 for x3, $0.0022 for each x2, revision 4's "Cost"), and starts no
  further call once that replay's metered spend reaches 2E, or once this criterion's total, re-draws and retries
  included, reaches **$0.05**. A replay stopped this way is not measured, and the criterion stays open.
- **Passes when:**
  - (i) The tests below pass, and the module's whole suite passes.
  - (ii) Each replay passes AC-25 (iv)'s clauses 1 to 8, read with these changes:
    1. **The build**: every draft is `3.10`; `prompt.stage_digest("second_look")` is the digest the Implementer
       recorded, equal to the Verifier's own SHA-256 of revision 4's text and to `prompt_digests.second_look` in every
       draft that holds one; every second-look request carries revision 3's system line and revision 4's text.
    2. "домашка": both pairs end `refused` `not_same` in each x2 replay, as written.
    3. The Person: every "Алия" pair asked ends `merged`; 0 duplicate persons. As written; a refusal is never variance.
    4. **Revision 3's accepted state**: W1 refused in each x2 replay, R2 (x1), R3 and R4 (each x2) refused wherever
       asked; every C pair asked ends `merged`, except C9 (`DEC-343`), D1 either way. One exception, for Flash's
       variance only: a C pair refused in a replay does not alone fail this clause when all of these hold: it is not a
       Person; the same pair ends `merged` in another replay or re-draw of this criterion whose second-look request
       for that note has a byte-identical system line and user message (equal SHA-256); and it is refused at most once
       across the criterion. The Verifier reports it as Flash's variance, with both requests' SHA-256, `found_is` and
       `known_is`. A refusal whose request differs from every merged one, or a pair refused twice, fails the clause.
       At most two C pairs may use this exception across the criterion *[amendment 29, revision 4, reading]*.
    5. **The named products and organisations** (ChatGPT, Claude, Telegram, Hermes, and WhatsApp wherever asked):
       every pair asked ends `merged`. A refusal fails this clause; no variance exception applies. x1's "раунд" pairs
       may end either way, as written.
    6. **The scorer**: at least 40 of 45, 0 wrong merges, 0 duplicate persons, the owner included.
    7. (viii)'s two checks clean on every object, as written; the deals check also shows no organisation merged into a
       deal of the same name ~~(no Nomad and Qadam items in one object)~~ (no object holds both the deal's items and an
       item typed Organization or Product named "Qadam" or "Nomad …"; the scorer's allowed match counts only the
       Project-typed "Qadam" of telegram/marat for the deal, so such a merge also shows as a wrong merge in clause 6) *[amendment 29, revision 4, reading]*.
    8. The answers valid and asked, as written.

    Per replay the Verifier reports what AC-25 (iv) asks, and beside it `found_is` and `known_is` of every pair of
    clause 5 and of every C pair refused, each decision that differs from AC-25 (iv)'s replay of the same run with its
    cause, and the calls, tokens and cost per replay and in all, against E and the $0.05 cap. No wording, gold, hand
    match or code is changed during the replays.
- **Automated tests:**
  - The second-look prompt pin: `stage_digest("second_look")` equals the new digest (replacing revision 3's pin of
    `42e3012047c210b2…`); the text holds revision 4's new bullet and third example, and still holds revision 3's
    guards: the first bullet (a common word is no evidence), "Being of one kind is not evidence", the kind-in-general
    bullet, "So when you are unsure, answer false" and the "I" sentence of "# Pairs"; the system line is unchanged.
  - The extractor versions `2.10` and `3.10` in the tests that pin them (amendment 29's and amendment 33's version
    pins, their versions only), and a draft of `3.9` is extracted again.
  - `secondlook`'s version gate takes `3.10` and `2.10` as above its floor.
- **Trace:** `EXTRACTOR_CONFIGURED extractor_version=3.10 live_pass=second_look`, and AC-25's events per note run.

### AC-27 · A speech note is read, sent only under transcript consent, quoted from its transcript, and a recorded call gets its meeting; the text notes keep their requests and the bar *[amendment 34]*

(i) is the automated tests, with no call; (ii) and (iii) are live, on one stand, only after (i) passes. Invented data
only. A separate Verifier runs them and names its model in its report.

- **Verified by:**
  (i) **Automated tests** (below) on `speech_persona.py notes`' five notes, with a scripted transport and fixture
  models files, and the module's whole suite.
  (ii) **The recordings, live.** One stand from the launch configuration on a port from 8950 to 8999 (the Verifier's entry,
  outside the repository), built by AC-21 (vii)'s recipe with the 17 notes (AC-26's d1 shape), whose pipeline has the
  speech route configured: local recognition, the description and its type request on Flash through OpenRouter
  (`DEC-343`), and a `transcripts` egress rule for the synthetic layer. After (iii) on the same stand.
  **If the recipe's stand cannot take the speech route** *[amendment 34, reading]*, the Verifier copies that stand's
  instance after (iii) (its data, Lake and the graph's store), stops the first server and starts the copy under a
  second entry whose environment adds the speech route; (ii) runs on the copy, whose store and Lake hold the 17 text
  notes' objects. One server at a time.
  1. `speech_persona.py audio`; the two recordings go into the stand's watched folder and the stand's pipeline makes
     their notes. The Verifier reads each note with the pipeline's reader (verdict ~~ok~~ `read`, guide version 5)
     *[amendment 34, reading]* and records its `doc_type`, and reads the recognized transcripts (invented text).
     **When a description does not finish** *[amendment 34, reading]* (no final, `ready` note of guide version 5; the
     pipeline's `T-099` measured Flash finishing fewer than half): it is described again on Flash (`again`), at most
     three Flash descriptions per recording in all; if none finishes, the description jobs of the stand's models file
     are switched to Terra through OpenRouter (synthetic layer only: `DEC-341` allows Terra for invented text; the
     `transcripts` rule then names Terra too), the recording is described once more, and the file is switched back;
     both files' SHA-256 are recorded. If still no final `ready` note exists, (ii) is **not measured** and the
     criterion stays open. If the call's note is not `meeting_notes`, it is described again (`again`) within the same
     tries; if it never is, the meeting half of 3 (b) is unverified and the Verifier says so, and (i)'s meeting cases
     stand (as open question 11 did for AC-10). The extraction stays on Flash throughout.
  2. **Consent off:** `process` over the two speech contents with a copy of the stand's models file ~~whose
     `extract_graph` rule names `text` only~~ in which no egress rule that could match the `extract_graph` job's
     provider, layer and model names `transcripts`, passed to the graph's `process` only (`KOS_MODELS_CONFIG`); the
     stand's pipeline keeps its own file, under which step 1 has already described the recordings. Both files'
     SHA-256 are recorded *[amendment 34, reading]*.
  3. **Consent on:** ~~`process` over the two (staged, `--live-pass second_look`, as the stand's runs)~~ `process
     --passes staged` over the two speech contents, live, with no answer file and no `--live-pass` (in a live run the
     second look is live by itself whenever round 1 refuses a pick; `--live-pass` is for checking runs only)
     *[amendment 34, reading]*, with the file whose rule names `text` and `transcripts` with `sources = "all"`.
  (iii) **The bar on the text notes.** Before (ii), on the same fresh stand, AC-26 (ii)'s replay x1 (a29f1's recorded
  answers, `--answer-file`, `--live-pass second_look`, `models-flash-wafer-t0.toml`), read against AC-26's stand d1,
  read-only.
  **Cost and stop.** Before each step the Verifier states E from the built requests' tokens and the provider's prices
  (amendment 34, "Cost": about $0.002 for (iii), ~~$0.005 to $0.01~~ $0.004 to $0.012 on Flash and at most $0.05 on
  Terra for (ii) 1, $0.01 for (ii) 3) *[amendment 34, reading]*; no further call once the criterion's metered total
  reaches ~~**$0.06**~~ **$0.08** *[amendment 34, reading]*. A step stopped this way is not measured, and the criterion
  stays open.
- **Passes when:**
  - (i) The tests below pass, and the module's whole suite passes.
  - (ii) 2: both note runs end `skipped` `transcripts_not_allowed`, each with `EGRESS_REFUSED material=transcripts`;
    no `MODEL_CALL_SENT`, no draft, no Lake event for them; the command exits 0.
  - (ii) 3: both end `done`, each with `NOTE_READ material=transcripts` whose `eligible_sha256` equals the note
    header's `transcript_sha256`, and `EGRESS_DECIDED material=transcripts scope=all`; and
    - (a) every written object's and link's quote equals the transcript's bytes at its byte range, which the
      Verifier cuts from the transcript the pipeline's reader gives, and its unit is `segment:<n>` of the row whose
      range holds the range's start;
    - (b) the call: one Person for each of Даурен Альжанов (the owner, enriched; no new Person), Ильяс Галиев
      (enriched into the Person of the text notes) and Тимур Касенов (new); a Task assigned to Тимур Касенов; the
      agreement as an object with its quote; and, when the call is `meeting_notes`, one Meeting with a `records` link
      from the call's content and the call's objects `mentioned_in` it;
    - (c) the voice message: Алия Нурланова enriched into the Person of the text notes, or `unsure` with a
      `possibly_same_as` pair, never a plain new Person; her Task; no Meeting;
    - (d) over the stand: 0 duplicate persons and 0 wrong merges (the scorer for the 17, the script's expectations
      judged by the Verifier for the two recordings).
    A name that recognition garbled is judged in the form the transcript holds; (b) and (c) apply to the names the
    transcript holds in some form, and each garbled form is reported.
  - (iii): AC-26 (ii)'s clauses 1, 3, 5, 6 and 8 as written for x1 (17 of 17 `done`, every draft `3.10`, at least 40 of
    45, 0 wrong merges, 0 duplicate persons); and every `NOTE_READ` says `material=text`, every `EGRESS_DECIDED` says
    `material=text scope=all also_refused=0`, no `BLOCKS_FILTERED` is logged, and each draft's `eligible_sha256` and
    `prompt_digest` equal d1's draft of the same note.
  Per step the Verifier reports calls, tokens and cost against E and the cap, and the recognized names against the
  script's.
- **Automated tests:**
  - **Reading.** `call.md`: `NOTE_READ material=transcripts doc_type=meeting_notes records_meeting=true`,
    `eligible_sha256` = `transcript_sha256`; the eligible text is the transcript exactly; the seeds hold the people,
    the identity date and parties and the outcomes of the header items, and each identity passage's byte range cuts,
    from the transcript, the text the pipeline reader's `resolve` gives for its span; no stored block holds a byte of
    the header, the guide region, the Time Contents, a row label, a timecode or an entity form. `call-base.md`, ~~and `call.md`
    with its header's guide version changed to 3,~~ and the pipeline's `speech_v2/brief_typed.md` and
    `speech_v3/brief_typed.md` (read by its reader, stopped by the graph's version check) *[amendment 34, reading]*
    end `skipped` `reader_not_supported`; `long.md` ends `not_done`
    `note_too_long`; none of them sends a request.
  - **Quotes.** Injected answers quoting inside one row, across two rows, and with a timecode or an entity form: the
    first two are found with unit `segment:<n>` of the row holding the start, anchor `speech-s<n>` (staged) and the
    range in the transcript; the third is not found.
  - **The meeting.** `call.md` makes one Meeting with a `records` link from its content and its objects
    `mentioned_in` it, on the module's fake Lake; `call-as-note.md` and `voice.md` make none, their objects attach to
    the content.
  - **Consent**, with the scripted transport: a file ~~whose rule names `text` only~~ in which no rule that could
    match the job's provider, layer and model names `transcripts` *[amendment 34, reading]*: `call.md` and `voice.md` end
    `skipped` `transcripts_not_allowed` with `EGRESS_REFUSED material=transcripts` and no request, a text note in the
    same command ends `done`, and the command exits 0; a `transcripts` rule listing only `call.md`'s source: the call
    `done` with `EGRESS_DECIDED scope=listed`, the voice message skipped; `sources = "all"`: both `done`; the same on a
    `local` provider (a rule is still needed); a backfill of a speech note under that file ends `skipped`
    `transcripts_not_allowed` with no request; a speech note under a step-1 refusal ends `not_done` with that refusal;
    a speech note's run with no egress question asked ends `skipped` `transcripts_not_allowed` before any answer is
    used.
  - **Other sources.** A store holding a text note's run and a speech note's run: the next note's call passes `also`
    as `{text digest: "text", speech digest: "transcripts"}` (a scripted models module records the arguments); under a
    file whose `text` rule has `sources = "all"` and which names no `transcripts`, a text note's blocks hold no form
    that came only from the speech note, `BLOCKS_FILTERED scope=all objects_withheld` is at least 1, and a second-look
    passage from the speech note is withheld (`passages_withheld` at least 1); with the speech source allowed, nothing
    is filtered. A store of text runs only makes the same call as before the change, and its runs' blocks are
    unchanged.
  - **The store.** The step `0005_run_material` runs once; an earlier row reads as `text`; the tests that pin the
    store's schema version change in that number only.
  - **The relay.** `test_graph_run_lines.py` finds `material` among `GraphRun.ts`'s code keys; a line with
    `material=transcripts` passes the relay whole.
  - **Pins kept.** The extractor versions `2.10` and `3.10`, every prompt digest, and amendment 29's pin of the
    rendered registry blocks, unchanged.
- **Trace:** `NOTE_READ material=transcripts`, `EGRESS_DECIDED material=transcripts`, `EGRESS_REFUSED
  material=transcripts reason=egress_not_allowed`, `NOTE_RUN_SKIPPED reason=transcripts_not_allowed`,
  `BLOCKS_FILTERED scope=all`, and AC-10's and AC-26's events per note run.

### AC-28 · A task has a definite doer and real tasks stay, the source node is named by its file and keeps its content ID, and an old one is renamed while it bears its ID *[amendment 35]* *[amendment 35, reading]*

- **Verified by:** injected and command tests on invented data (`apps/graph/tests/test_amendment35.py`), cases (i) to (ix)
  below; and the live run recorded in `apps/graph/scenarios/task-doers-and-source-names.md`, its steps 1 to 5, lines (a)
  and (b) below *[2026-12-10: labels added to match the specification's format; the criterion is unchanged]*.
- **Passes when:** each case (i) to (ix) holds, and the live lines (a) and (b) hold as that scenario's "Passes when"
  lists them: each case file gives its tasks in the counts of `expected.json` with each named doer among `assigned_to`;
  each Content object is named by its file's name with its content ID as an alias; and the persona bar of `DEC-333`.

Injected and command tests, invented data (`apps/graph/tests/test_amendment35.py`):

- (i) `DEFINITIONS["task"]` is amendment 35's text exactly; the single registry block, the staged roots block and the Harness
  `REGISTRY.md` each show it; the two block digests are re-pinned (`test_amendment29.py`); the versions are `2.11`, `3.11`
  and `3.11.5`. *[2026-12-11, SPEC-096 Amendment (g)]* The Harness version is now `3.11.6`.
  *[2026-12-11, SPEC-096 Amendment (h)]* It is now `3.11.7`.
- (ii) A new content whose run is given a file name is declared and created with that name and the content ID as its only
  alias; its `mentioned_in` still points to `content:<content ID>`.
- (iii) With no file name it is named by the note's title (alias: the content ID); with neither, by the content ID, with no
  alias.
- (iv) A content whose object was named by its content ID is renamed on its note's next run by one `rename` write, keeps one
  object (the same Lake ID) and gains the content ID as an alias; the same note again commits no Lake event.
- (v) A content renamed in the app since keeps that name; no `rename` is written; the content ID is still added as an alias.
- (vi) `OBJECT_RENAMED` carries the Lake ID and no name or text.
- (vii) SPEC-070's parse takes a `lake_id` declaration with both `name` and `rename_from`, and refuses one with only one of
  them, an empty `name` or an empty `rename_from`, a `name` over 1,000 characters, or `rename_from` on a `ref` declaration
  *[amendment 35, reading]*.
- (viii) `process` on the direct route and `process --route harness` name the content's object by the file's name the app
  gives.
- (ix) A fill or backfill batch (`header=False`) of a content named by its ID declares no rename and the Lake writes none;
  a content such a batch would make is named by its content ID, whatever file name or title it is given; a file name over
  1,000 characters is cut to 1,000 *[amendment 35, reading]*.

Live (the product session's, not the Implementer's), recorded in `apps/graph/scenarios/task-doers-and-source-names.md`
*[amendment 35, reading]*:

- (a) ~~one graph run on an invented philosophical note, in a workspace on invented data, gives no task made of the text's
  calls to its readers, and a source node named by the file's name~~ The invented case notes of
  `apps/graph/scenarios/task-doers/` (`expected.json` lists what each must give), in a workspace on invented data, after
  Enrich and one graph run under `3.11` (or `3.11.5`):
  - tasks still come where the doer is definite: a promise made in a meeting by a named person, and an action the meeting
    agreed for a named person (`meeting-promise.md`, 2); an action asked of a named person (`asked-of-named.md`, 1); the
    owner's own to-dos (`owner-todo.md`, 2); a real, named person's request that the note quotes (`quoted-request.md`, 1:
    the "retells or quotes" clause excludes only figures of a story, a scripture or an example) *[amendment 35, round 2]*;
    ~~each doer among the task's `assigned_to`, the owner for the to-dos~~ each named doer among the task's `assigned_to`;
    the owner's to-dos need no `assigned_to` link, since amendment 35 changes no `assigned_to` behaviour *[amendment 35,
    round 2]*;
  - no task comes from a named teacher instructing a named disciple inside a retold text (`retold-dialogue.md`) nor from a
    book's calls to every reader (`calls-to-readers.md`);
  - every Content object is named by its file's name, with the content ID as an alias; an old hash-named one, where the
    instance has one, is renamed on its note's run.
- (b) `DEC-333`'s bar on the 17 persona notes under `3.11`: at least 40 of 45, 0 wrong merges, 0 duplicate persons, with
  the scorer's task count recorded beside it.
- **Spend** (estimated before the run): the case notes' graph runs below USD 0.30 and their Enrich below USD 0.50; the
  persona notes about USD 0.9 (USD 0.054 a note on the Harness route, less on the direct staged route). **Stop at USD
  1.90**, inside the USD 3 limit for a task.

The Concept half of the live check waits for Concept.

### AC-29 · An object whose every assertion is withdrawn goes to the trash, logged and restorable, and never the owner, a source node or an object touched in the app *[amendment 37]*

- **Verified by:**
  - injected and command tests on invented data (`apps/graph/tests/test_amendment37.py`), with a stub Lake that records
    each write and answers `trash`, `restore` and `get_object` as the app's tools do;
  - live, recorded in `apps/graph/scenarios/concept-release.md`, part 1, step 9: a second version of the gold note
    without its section "On Evenings", run once;
  - in part 2, the counts of trashed objects in the deployed instance, recorded after its press.
- **Passes when:**
  - (i) `DEFINITIONS["product"]` is amendment 37's text exactly. The single block, the staged roots block and the Harness
    `REGISTRY.md` each show it, and the pinned digests are pinned again.
  - (ii) File F's first complete batch makes the Task "Rest before you answer" with its `mentioned_in` assertion, and its
    second complete batch leaves it out. After the withdrawal and the projection:
    - one `trash` write, one `asrt_emptied` row with `assertions` 1;
    - `OBJECT_TRASHED` with the Lake ID and the count;
    - `objects_trashed` 1 in the output line;
    - `history` still reads its withdrawn assertion with its source.
  - (iii) These are kept (`EMPTY_KEPT`, no `trash`):
    - the owner with every assertion withdrawn (`owner`);
    - the Content object of the file's earlier version (`made_by_code`);
    - an object the stub shows renamed, one holding a value no assertion accounts for, one with an alias the index
      does not hold, and *[amendment 37, reading S-8]* one that another object links to by a value the owner made,
      shown as a partner value by `get_object` (each `touched`).

    These are never candidates: an object with one current assertion from another file, and an object no withdrawn
    assertion names.
  - (iv) A batch with `complete: false`, one with a refused claim other than `object_in_trash`, and `kos-graph project` trash nothing.
    *[amendment 37, after round 2 of the reading]* The hold:
    - a batch whose run has the same `extractor_version` and `prompt_digest` as the file's previous complete batch,
      and that would trash 3 of the 4 objects it supported, trashes nothing. It logs `EMPTY_HELD would=3
      supported=4`, and writes three rows with `held_at`. A batch of the same build that would trash 21 does the same;
    - **a new version trashes freely:** a batch under a new extractor version that would trash 22 of the 32 objects
      it supported (the deployed instance's shape: 22 tasks of 32 objects) trashes all 22, with no `EMPTY_HELD`;
    - a claims file entered by `kos-graph enter` never holds;
    - after a hold, the file's next complete batch of the same build, which claims 2 of the 3 held objects again,
      releases those 2 (`released_by: claim`) and trashes the third (1 of 4 supported, so no hold).
  - (v) `emptied restore --object ID --by WHO --basis TEXT`:
    - one `restore` write, the row's `restored_by: command`, with `restored_who`, `restored_basis` and `restore_run`
      *[amendment 37, reading S-1]*, `OBJECT_RESTORED reason=command`;
    - `history --object ID --json` gives one `trash_changes` row with its trash and its restore *[amendment 37, reading
      S-1]*;
    - the same second batch entered again trashes nothing;
    - without `--by`, for an unknown object or for one not in the trash, it is refused (exit 6, no write).
  - (vi) When the stub shows the trashed object restored in the app, `emptied list --mcp URL` records `restored_by: app`,
    and code never trashes it again.
  - (vii) A later batch of another file that declares the trashed object by its Lake ID restores it first
    (`OBJECT_RESTORED reason=claimed`, with `restore_run` and `restore_content_id`). Its claims are entered, and none is
    refused `object_not_found`. *[amendment 37, reading S-2]* When the same declaration also retypes it (SPEC-074
    Amendment 6), the restore comes first, then the retype.
  - (viii) No event holds a name, a quote or note text. The same note again commits no Lake event and trashes nothing
    (AC-12).
  - **Live, step 9:**
    - "Letters on Quietwork" (named only in that section) is trashed;
    - every trashed object has each of its assertions withdrawn, read from the store;
    - no Person, Organization, Content object or the owner is trashed;
    - `emptied restore` brings the book back with its Lake ID and its type.
- **Trace:** `WITHDRAWN`, `OBJECT_TRASHED`, `EMPTY_KEPT`, `OBJECT_RESTORED`, `NOTE_RUN_FINISHED trashed`.

### AC-30 · A task is named by its action without its doer, and code warns, never rewrites *[amendment 37]*

- **Verified by:**
  - injected tests (`apps/graph/tests/test_amendment37.py`);
  - live (the product session's), recorded in `apps/graph/scenarios/task-doers-and-source-names.md` as a follow-up: 4
    runs of the 17 persona notes under the setup of its follow-up 1, and the case notes of its step 3.
- **Passes when:**
  - (i) The "Names." paragraph holds item 3's sentence on the single prompt, the staged roots prompt and the Harness
    `NAMES`, and the digests are pinned again.
  - (ii) An injected answer gives the Task "Даурен покажет архитектуру Hermes" with `assigned_to` K-0000 (the owner,
    known as "Dauren Alzhanov", "Даурен Альжанов" and "Даурен"):
    - `TASK_NAME_HAS_DOER count=1`, `task_names_with_doer` 1, and the draft item has `name_has_doer: true`;
    - the Lake object is named exactly "Даурен покажет архитектуру Hermes", unchanged.
  - (iii) "показать архитектуру Hermes" with the same link gives no event and count 0. "send the venue contract to Mira",
    with `assigned_to` the Person "Tobin Vale", gives count 0: the name holds no form of Tobin Vale. A Task with no
    `assigned_to` is not checked.
  - **Live:**
    - `c_show_hermes` is found in at least 3 of 4 runs;
    - *[amendment 37, reading]* the direct measure: `task_names_with_doer`, summed over the 4 runs, is at most 2;
    - the mean of gold tasks found is at least 7.0 of 11;
    - wrong merges stay 0;
    - the case notes keep their task counts (2, 1, 2, 1, 0, 0).

    *[amendment 37, reading]* **The rerun rule.** When the mean lands in [6.5, 7.0) while `c_show_hermes` and the direct
    measure pass, 4 more runs are made, and the mean is judged on all 8. Before scoring, the Verifier checks the
    scorer's match of `c_guest_topic` against the name the run gave ("согласовать тему лекции с Эмре" was credited in C1
    and not in A3). A scorer miss is recorded as such and goes to open question 23, not against this criterion.
- **Trace:** `TASK_NAME_HAS_DOER`, `NOTE_RUN_FINISHED task_names_with_doer`.

### AC-31 · A deadline is a Due date value, and a retry names the field, the value sent and the allowed values *[amendment 37]*

- **Verified by:**
  - injected tests (`apps/graph/tests/test_amendment37.py`);
  - live, recorded in `task-doers-and-source-names.md`: `owner-todo.md` run 3 times, each on a fresh copy of the empty
    store.
- **Passes when:**
  - (i) Item 4(a)'s sentences stand in the single prompt, the staged links prompt, the backfill prompt, and the Harness
    `DATE_LINE` and `BACKFILL_DATE_LINE`.
  - (ii) Staged route, `owner-todo.md`'s fixture. The links stage's first injected answer gives a `date` item with
    `"date_kind": "due"`, and the second gives the same deadline as a `value` item of class Due date:
    - attempt 1 is `ANSWER_REJECTED reason=field_type`;
    - the retry's request body ends with one user message that holds `items[N].date_kind`, `you gave "due"` and
      `allowed: "starts", "ends", "holds at"`;
    - the note run ends `done`, with the Due date value written.
  - (iii) A rejection with no closed list (an unknown `about` label) gives the value sent and no `allowed`.
  - (iv) `ANSWER_REJECTED` carries no `given` or `allowed`.
  - (v) A Harness remark row for a `field_type` on `date_kind` carries `field: "date_kind"` and `allowed`
    *[amendment 37, reading S-5]*. A staged pass's `allowed` for a type field lists only the types its request shows.
  - (vi) The single route's retry body equals its first body, as before.
  - **Live:**
    - each of the 3 runs ends `done` at its first press, with no `schema_failed`;
    - the two deadlines are Due date values;
    - no `date` item has a `date_kind` outside the list.
- **Trace:** `ANSWER_REJECTED`, `MODEL_CALL_SENT`, `NOTE_RUN_FINISHED`.

### AC-32 · A given name alone joins the one known person whose full name holds it, and two people who could share it stay apart *[amendment 38]*

*Revised after round 2 of the reading and `DEC-384`'s third round (2026-12-10).*

- **Verified by:**
  - injected tests on invented data (`apps/graph/tests/test_amendment38.py`), on the staged route, the Harness route and
    the fill;
  - live, recorded in `apps/graph/scenarios/task-doers-and-source-names.md` as a follow-up: 4 runs of the 17 persona
    notes under the setup of its follow-up 1, with "Даурен" recorded as the owner's alias. After each run, a copy of its
    store takes four invented case notes, which the Implementer writes in `apps/graph/scenarios/task-doers/` with their
    lines in `expected.json`:
    - `shared-name-saparova.md`: "Алия Сапарова", an invented notary, who sends a contract draft. Another person than
      the persona's "Алия Нурланова".
    - `shared-name-alone.md`: a message that names "Алия" alone, in a context that fits neither of the two Алия (for
      example, she will send the photos from the evening).
    - `shared-name-aleksandra.md`: "Александр Петров", an invented landlord, in one paragraph, and "Александра"
      alone, his invented daughter, in another, not next to "Петров".
    - *[after round 3 of the reading R3-B1]* `shared-name-surname-first.md`: a list of attendees written surname
      first, holding "Сапарова Алия" and the invented "Бекова Динара". A later paragraph names "Бекова" alone (a
      relative, in a context that fits Динара no better than anyone).

    *[after round 3 of the reading R3-S1]* **The order is fixed.** On each copy the notes run one by one, each with its
    own `process --content-id`, in this order: saparova, alone, aleksandra, surname-first. In the other order the bare
    "Алия" would join "Алия Нурланова", the only full Алия then known, as the rule intends. A second copy run in the
    reverse order is optional, and measures that accepted risk.
- **Passes when:**
  - **Injected.** In each case, a known person carries the `given_key` that the item which made it gave, unless the
    case says otherwise.
    - **Merges, in both directions.**
      - (i) With "Алия Нурланова" known, an item "Алия" with `"match": "new"` is `enriched` onto her, layer `given_name`.
        "Алия" is added as an alias, and no new person or pair is made. The same item with a model's pick of her label is
        taken by the rule, and no second look is asked.
      - (ii) With only the bare "Айгерим" known, an item "Айгерим Жумабаева", with `"match": "new"` and again with a pick
        of her label, is `enriched` by rule. No second look is asked, and no `form_weak` is recorded. "Айгерим Жумабаева"
        is added as an alias, and the Lake name stays "Айгерим".
      - (iii) "Aliya" (Latin) against "Алия Нурланова" joins through the script guard.
    - **Keys.**
      - (iv) An inflected "Алию" is not joined by this rule; it is decided as today.
      - (v) "Александра" with "Александр Петров" known makes no given-name hit.
    - **Each refusal, recorded in `given_name_refused`:**
      - (vi) `second_full_name_in_store`, in both directions:
        - "Алия" with "Алия Нурланова" and "Алия Сапарова" known;
        - "Алия" with "Алия Нурланова" and "Сапарова Алия" (surname first) known;
        - "Айгерим Жумабаева" with the bare "Айгерим" and "Айгерим Сейтова" known.
      - (vii) `second_full_name_in_note`, in both directions:
        - "Алия", with "Алия Нурланова" known, from a note whose text holds "Алия Сапарова";
        - the same, with "Сапарова Алия" in the text (a word before the name);
        - the same, when the same answer gives an item "Алия Сапарова";
        - "Айгерим Жумабаева", with the bare "Айгерим" known, from a note whose text holds "Айгерим Сейтова".

        And not refused: "Вчера Алия написала" in a note that also has "вчера" in lower case.
      - (viii) `bare_forms`: "Алия" with "Алия Нурланова" and two bare "Алия" objects known.
      - (ix) `script`: a Latin "Alia" that the script guard refuses against "Алия Нурланова".
      - (x) `surname`: an item "Нурланова" with "Алия Нурланова" known makes no hit. A bare surname never joins.
    - **The given name** *[after round 3 of the reading R3-B1]*:
      - (xvi) "Сапарова Алия" is stored with `given_key` "алия". A bare "Сапарова" makes no hit (`given_mismatch`), and
        a bare "Алия" joins her (layer `given_name`).
      - (xvii) A bare "Жумабаева" is known with no `given_key`. An item "Жумабаева Айгерим" with `given` "Айгерим" does
        not join it (`given_mismatch`).
      - (xviii) An item "Алия Нурланова" whose `given` is "Алина", not a word of the name, has `given` dropped and
        `given_invalid` recorded, forms no pair, and sets no `given_key`. On the Harness route a remark row names it.
      - (xix) "Алия Нурланова" known with no `given_key` (made before this build): a bare "Алия" forms no pair
        (`no_given`). After an item that enriches her with `given` "Алия", the same bare "Алия" joins her. A later
        item with `given` "Нурланова" leaves `given_key` as it is and records `given_differs`.
      - (xx) The object lines of the single prompt, the staged roots prompt and the Harness `OBJECT_LINE` hold the
        `given` sentence, and the backfill's prompt does not.
    - **The owner.**
      - (xi) With the owner known only as "Dauren Alzhanov" and "Даурен Альжанов", an item "Даурен" is not joined to him
        by this rule and is decided as today.
      - (xii) With "Даурен" recorded as his alias, it is enriched onto him by the existing alias rule, not by
        `given_name`.
    - **As today.**
      - (xiii) A Product "Qadam" and an item "Qadam AI" are untouched (not persons).
      - (xiv) Two existing objects "Алия" and "Алия Нурланова" make a later "Алия" `unsure`.
    - (xv) `MATCHES_DECIDED` and `NOTE_RUN_FINISHED` give `by_given_name` and `given_name_refused`, and no event holds a
      name.
  - **Live:**
    - on the 17 persona notes: duplicate persons are 0 in at least 3 of the 4 runs; wrong merges are 0 in every run;
      `DEC-333`'s bar of at least 40 of 45 holds in at least 3 of 4 runs; `by_given_name` and `given_name_refused` are
      recorded per run;
    - on the case notes, on each copy:
      - "Алия Сапарова" is an object of its own;
      - the "Алия" of `shared-name-alone.md` joins neither Алия, and its draft item records
        `second_full_name_in_store`;
      - "Александра" does not join "Александр Петров";
      - *[after round 3 of the reading]* "Бекова" does not join "Бекова Динара", and "Сапарова Алия" carries the
        given name "Алия";
      - 0 wrong merges.
    - **Spend:** the case notes cost under USD 0.01 a copy (Enrich and a graph run of four short notes).
- **Trace:** `MATCHES_DECIDED by_given_name`, `NOTE_RUN_FINISHED`.

### AC-33 · A quote that is the note's text without its markdown marks is found, and its range holds the marks *[amendment 39]*

- **Verified by:**
  - injected tests on invented text (`apps/graph/tests/test_amendment39.py`) of `quotes.find` and of a note run with
    an injected answer, on the staged and the Harness routes;
  - *[amendment 39, after its reading R5-S3]* an offline replay at no spend: every stored miss of the f2g direct run
    goes through the new `quotes.find` against its stored note. The misses are the 32 rows of `draft_items` with
    `quote_found = 0` in the evidence kept outside the repository, which include the
    scorer's 26 checked in `DIAG-AC16.md`. The notes are in `live/f2-notes/`;
  - live: 3 direct-route runs of the 17 persona notes on the format-2 stored notes, each on a fresh copy of an empty
    stand of the AC-16 A/B shape, scored by the same scorer.
- **Passes when:**
  - **Injected, one case for each mark.** Each of the following is found with `quote_match: marks`. Its byte range
    equals the expected original bytes, marks included, and its `quote_at_range` equals that slice of the note:
    - (i) `**12 ноября**`, `*курс*`, `__итог__`, `_итог_`, `~~старое~~` and `` `kos-graph` ``, each inside a sentence
      quoted without its marks;
    - (ii) `**Даурен:** Хочу наконец` quoted `Даурен: Хочу наконец` (a mark inside the range);
    - (iii) ~~`# Итоги`, `### Итоги` quoted `Итоги`;~~ *[2026-12-10, after the build, round 7]* Restated: `# Итоги **недели**` and
      `### Итоги **недели**` quoted `Итоги недели`. The range starts at the first `#`. A bare `Итоги` is in
      `# Итоги` exactly, so the exact try finds it, with the range at the word and `quote_match: exact` (xi);
    - (iv) ~~`- Ербол`, `* Ербол`, `+ Ербол`, `1. Ербол`, `12) Ербол` and `- [x] Ербол` quoted from `Ербол`. The
      range starts at the line's marker;~~ *[2026-12-10, after the build, round 7]* Restated: `- **Ербол** агент`, `* **Ербол** агент`,
      `+ **Ербол** агент`, `1. **Ербол** агент`, `12) **Ербол** агент` and `- [x] **Ербол** агент`, each also
      indented, quoted `Ербол агент`. The range starts at the line's marker, never at the indent. A bare `- Ербол`
      quoted `Ербол` stays `exact`, with the range at the word;
    - (v) `| Ербол Касымов | агент |` quoted `Ербол Касымов агент`. *[amendment 39, after its reading R5-S2]* With
      that row as a note's first line (byte 0), the range is `[0, 42)`: the whole row, from its first `|` to its last.
      `quote_at_range` is `| Ербол Касымов | агент |`. With the row indented by two spaces, the range is `[2, 44)`.
      ~~A quote `Ербол` of the same row has the range `[0, 12)`, `| Ербол`: the widening crosses no space followed
      by text;~~ *[2026-12-10, after the build, round 7]* Restated: a quote `Ербол` of that row is found by the exact try, with the range at the
      word. The widening of a range at `Ербол` in that row gives `[0, 12)`, `| Ербол`, checked on the widening step
      itself: it crosses no space followed by text. Through the finder, `| **Ербол** К. | агент |` quoted `Ербол К.`
      gives `| **Ербол** К. |`: the widening crosses the one space before the cell's pipe, since a mark lies beyond
      it. The whole-row figures `[0, 42)` and `[2, 44)` stand;
    - (vi) `1. **12 ноября** — занятие 1: вводное` quoted `12 ноября — занятие 1: вводное`. The range is the whole line
      from `1.`.
  - **What is not found:**
    - (vii) a composed line, such as `Согласовать тему лекции с Эмре до 20 ноября.`, against a note that says it in
      other words;
    - (viii) `foobar` against `foo_bar`, `see the guide (url)` against `see [the guide](url)`, and `a*b` quoted `ab`
      against an escaped `a\*b`;
    - (ix) a quote of marks only (`**`). *[2026-12-10, after the build, round 7]* The note holds no literal `**`, such as `a *b* c`: the
      quote's plain view is empty. In a note that holds `**`, the exact try finds it, as before;
    - (x) a quote that the plain view would find only across two eligible runs;
    - *[amendment 39, after its reading R5-B1]* (x-a) `Ербол Касымов` against two list items, `- Ербол` and
      `- Касымов Арман`, and the same against `1. Ербол` and `2. Касымов Арман`;
    - *[2026-12-10, after the build, round 7]* (x-d) the known limit: `- **Ербол** Касымов,` then `  агент` on the next line, quoted
      `Ербол Касымов, агент`. The same lines without the mark, `- Ербол Касымов,` then `  агент`, are found by the
      whitespace try;
    - (x-b) a quote that runs across two table rows, `Ербол Касымов Арман` against `| Ербол |` then
      `| Касымов Арман |`;
    - (x-c) a prose line `2024. Год запуска` quoted `Год запуска` is found by the exact try with the range
      `Год запуска`, and not by marks: "2024." is not a list number (R5-N2).
  - **What does not change:**
    - (xi) an exact quote, and a quote found by collapsing whitespace, keep the range, unit and `quote_at_range` they had
      before, with `quote_match` `exact` and `whitespace`;
    - (xii) the module's existing quote tests pass unchanged.
  - **More than one match** (xiii). A plain quote that occurs twice takes the first occurrence and records
    `quote_matches: 2`, and `QUOTES_FOUND` gives `marks_ambiguous=1`.
  - **Checks downstream** (xiv). An object item named "Ербол Касымов" whose quote was found by marks in
    `- **Ербол Касымов** — агент` passes amendment 29's grounding. A meeting date whose `as_written` is `12 ноября`
    passes its check against a range that holds `**12 ноября**`. *[amendment 39, after its reading]*:
    - (xiv-a) the row `| Ербол | Касымов Арман |`, found whole by marks, does not ground an item "Ербол Касымов":
      the cell pipe is a hard boundary for the check (R5-B1). *[2026-12-10, after the build, round 7]* Pinned: the item fails the merge guard's
      quote check and amendment 38's (d). Amendment 29's word-set grounding is not the check that refuses it;
    - (xiv-b) ~~an item whose quote was found exactly is checked against the text as written only. A date
      `as_written` "2024" is not supported by a range that begins with a prose "2024. " through the plain view
      (R5-N2);~~ *[2026-12-10, after the build, round 7]* Restated with the limit lifted: an item whose quote was found exactly is checked
      against the text as written and against its plain view. An exact quote `**12** ноября прошло занятие 1` with
      `as_written` "12 ноября" passes the batch's meeting-date check. A prose line `2024. Год запуска` keeps
      "2024" in its plain view, since a list number has 1 to 3 digits (R5-N2);
    - (xiv-c) a claim whose quote is `**12** ноября прошло занятие 1` and whose `as_written` is "12 ноября" is
      entered by `enter`, not refused `as_written_not_in_quote`. The batch withdraws as usual. A claim whose
      `as_written` is in neither the quote nor its plain view is still refused (R5-S1);
    - (xiv-d) amendment 38 (c): with "Алия Нурланова" known and a note whose text holds `**Алия** Сапарова`, an item
      "Алия" is refused `second_full_name_in_note` (R5-N3);
    - *[2026-12-10, after the build, round 7]* (xiv-e) a task whose due date is written `до **20** ноября`, with `as_written` "20 ноября", keeps its
      due date in the batch and is entered by `enter` with no refusal.
  - **The log** (xv). `QUOTES_FOUND` gives `by_marks` and `marks_ambiguous`, and no event holds quote text.
  - **Offline replay** *[amendment 39, after its reading R5-S3]*:
    - of the 26 checked misses, at least the 24 that `DIAG-AC16.md` found to be the body without its marks are
      found, apart from those that need case folding. Amendment 39 does not fold case. Each such quote is counted
      and recorded with its example, and the count is reported to the owner;
    - the 2 composed task lines ("Согласовать тему лекции с Эмре до 20 ноября." and "Уточнить формат занятия 2 с
      Алией") are still not found;
    - every found range's `quote_at_range` is a slice of the stored note;
    - the replay's counts over all 32 rows (found, needs case, not found) are recorded.
  - **Live:**
    - the quotes not found (the scorer's `quotes_not_found`) fall by at least half: a mean of at most 9.6 over the 3
      runs, against 19.3 recorded on the same notes and route;
    - the module's own `QUOTES_FOUND not_found`, summed over the 17 notes, is recorded per run;
    - wrong merges stay 0, and duplicate persons do not rise.
  - **Spend:** about USD 0.02 a run (the recorded A/B runs: USD 0.018 to 0.020), about USD 0.06 in all.
- **Trace:** `QUOTES_FOUND by_marks marks_ambiguous`.

## Scope of change

- **May change:** a new `apps/graph/` (code, `pyproject.toml` with no dependency, tests with invented text, `AGENTS.md`,
  `docs/child-interface.md`), shared with SPEC-070; `apps/mdfy-pipeline/src/memory_os/model_config.py`, additively, as
  "The `extract_graph` job" says, with the new `apps/mdfy-pipeline/tests/test_model_config_graph.py`, and the job's
  lines in `docs/models.example.toml` and in the pipeline module's `AGENTS.md` paragraph on the models file (the
  session that owns the models file is told first); in slice 6 (week 51), `apps/server/src/Graph.ts` with its test and
  fake child, the composition in `apps/server/src/main.ts`, and the server's sections of `docs/architecture.md`,
  `docs/development.md` and `docs/deployment.md` on the graph module and `GRAPH_ENABLED`.
- **Must not be touched by this change:** the pipeline's other code, its environment and lock; no lock file is added
  (the owner's answer of 2026-12-02); `apps/search`; `packages/lake`; the MCP write tools and their inputs (`run` is
  week 51); the web app; any Lake that is not a stand's.
- **Must keep working:** the pipeline (its `uv run --locked pytest`, its start and its `config check` on a file with or
  without the new job), search (its contract test over `model_config.py`), every MCP tool and `pnpm check` and
  `pnpm test`; a server without `GRAPH_ENABLED` behaves exactly as before.
- **The repository's rules:** no machine names, paths or people in code, docs, tests or commits; a commit only on a
  human's word, after two reviewers and a check in a real browser.
- **Amendment 28** *[amendment 28]*. May change: the new `apps/graph/src/kos_graph/extraction/mergeguard.py`;
  `extraction/matching.py` (the guard in `decide`, the count in `counts`), `extraction/run.py` (the draft field and
  the counts), `extraction/__init__.py` (the versions `2.4` and `3.4`); `inbox/fillpolicy.py` (the guard in the
  backfill's policy), `inbox/backfill.py` and `inbox/fill.py` (the field and the count, a fill's 0); their tests,
  with invented text only; `apps/graph/AGENTS.md`'s list of events. Must not be touched: `extraction/normalize.py`,
  `extraction/scriptguard.py`, the prompts and their digests, the candidate block, the draft's version. Must keep
  working: AC-8 and AC-15 as written, AC-18 with its note C naming the client in full (AC-20 (v)), and SPEC-074's
  AC-13 bar.
- **Amendment 28, revision 2** *[amendment 28, revision 2]*.
  - May change:
    - a new `apps/graph/src/kos_graph/extraction/secondlook.py`: the pairs, the passages, the request, the answer's
      check and the outcomes;
    - `extraction/prompt.py`, which adds `SECOND_LOOK_PROMPT`, `SYSTEM_LINES["second_look"]` and its digest;
    - `extraction/matching.py`: `decide` takes the confirmed picks, the layer `second_look`, the counts~~, and no alias
      for a `second_look` merge~~ *[amendment 28, revision 3]*;
    - `extraction/run.py`: the two rounds, the pass, the counts, the draft field and `stages_json`, and the injected run's job question, step-1 refusal and egress question (the `not injected` conditions dropped) *[amendment 28, revision 2, second reading]*;
    - `extraction/model.py`: the injected sources answer the `second_look` stage, the live pass has its source, and
      `MODEL_CALL_ANSWERED` / `MODEL_CALL_FAILED` carry `stage`; `egress_check` logs `EGRESS_DECIDED` *[amendment 28, revision 2, reading]*;
      nothing in the setup's refusals or the transport changes;
    - `extraction/commands.py`: `second_look:FILE` and `--live-pass`, and an injected run's job and egress question
      (`extract_graph_job`, no key) *[amendment 28, revision 2, reading]*;
    - `inbox/types_commands.py`: the same job and egress question for `--answer-dir` *[amendment 28, revision 2, reading]*;
    - `extraction/egress.py`: the note run keeps the judged `also` in both scopes, and passages are filtered by it;
    - `extraction/draft.py` and `extraction/persist.py`, additively;
    - `inbox/fillpolicy.py`: the confirmed picks, and round 1 leaves the `MemIndex` as it found it;
    - `inbox/backfill.py`: the pass, the answer folder's `second_look` file, the injected run's egress question, and
      `estimate()`'s `second_look` *[amendment 28, revision 2, reading]*; `inbox/preview.py` to show it; `inbox/fill.py` only for a fill's
      zero counts;
    - their tests, with invented text only;
    - `apps/graph/AGENTS.md`'s events and `docs/child-interface.md`'s options.
  - Must not be touched: revision 1's `mergeguard.py`, `normalize.py`, `scriptguard.py`, `quotes.py`, the existing
    prompts and their digests, the candidate block, the draft's version, and
    `apps/mdfy-pipeline/src/memory_os/model_config.py` (the one egress question per note run already judges the other
    sources).
  - Must keep working: what revision 1 names, and every injected criterion written for revision 1, with its outcome
    (an injected run with no second-look answer falls back to it), when run with a stand models file as revision 2's
    "Egress" says *[amendment 28, revision 2, reading]*.
  - Also changed, for pointers only: SPEC-074's version line, its `types preview` estimate, AC-13 and AC-14, each with a
    marked sentence *[amendment 28, revision 2, reading]*.
- **Amendment 28, revision 3** *[amendment 28, revision 3]*.
  - May change: `extraction/run.py` only in code (the branch that gives a `second_look` merge an empty `alias_forms`
    goes, so the item reaches `matching.alias_plan` like any enriched item); its tests, with invented text only (those
    in `tests/test_second_look.py` that expect an empty `alias_forms` for a merged item now expect the planned forms;
    the new automated tests of AC-20); `apps/graph/AGENTS.md`'s second-look and known-limits paragraphs.
  - Must not be touched: `matching.alias_plan`, `strip_owner_aliases` and `decide`; `secondlook.py`; `inbox/fillpolicy.py`
    and `inbox/backfill.py` (a backfill adds no form to an earlier object either way); `extraction/batch.py` and
    `enter.py`; the prompts and their digests; the draft's version and the extractor versions `2.4` and `3.4`;
    `apps/mdfy-pipeline/src/memory_os/model_config.py`.
  - Must keep working: what revisions 1 and 2 name, with AC-20 as revised; every injected criterion written for
    revision 1 keeps its outcome (with no second-look answer nothing is restored, so no second-look form is added).
- **Amendment 28, revision 4** *[amendment 28, revision 4]*.
  - May change:
    - `extraction/index.py`: `hint_rows`, `ObjectIndex.read_hints`, `Known.hints` and `strong_forms()`, `strong_hits`,
      `hint_hits`, `has_strong_form`, and `add_alias`'s `hint` argument;
    - `extraction/matching.py`: `OwnerGuard` (strong forms for `meets` and `is_alias_form`, every form for
      `is_owner_form`), `decide` (strong and hint hits, the placeholder path on strong hits, shape 2, `Decision.cause`,
      the owner's guard's rewrite keeping `merge_refused`), `alias_plan`'s skip rule, `counts` (`merges_hint_only`);
    - `extraction/run.py`: `read_hints` and `HINT_FORMS_READ`, the draft's reason and the hint flag of each alias write,
      the counts;
    - `extraction/secondlook.py`: the block's labels for shape 2, `cause` in the record, `hint_pairs`, and
      `VERSION_FLOOR`;
    - `extraction/batch.py`: ~~the alias filter,~~ the index write's filter and hint flag of `alias_adds` (the Lake
      declaration keeps its any-row filter *[amendment 28, revision 4, reading]*), `_party_person` on strong hits;
    - *[amendment 28, revision 4, reading]* `extraction/egress.py` (`Allowance.known`: one alias per key, `forms_withheld` per key),
      `extraction/index_check.py` (each alias key once) and `extraction/commands.py` (`owner` writes with
      `hint=False`), each with a test;
    - `extraction/__init__.py`: the versions `2.5` and `3.5`;
    - `inbox/memindex.py` (the flag on each form, strong and hint hits), `inbox/fillpolicy.py` (the same rules,
      `Outcome.merges_hint_only`), `inbox/backfill.py` and `inbox/fill.py` (the draft's reason, the labels passed to
      the second look, the counts; a fill's `merges_unquoted` is no longer a constant 0), `inbox/preview.py` only to
      carry the counts;
    - their tests, with invented text only; `apps/graph/AGENTS.md`'s events and known limits.
  - Must not be touched: `mergeguard.py` (it is called with the strong forms), `normalize.py`, `scriptguard.py`,
    `quotes.py`, ~~`egress.py`,~~ *[amendment 28, revision 4, reading]* `stages.py`, `enter.py`; `extraction/schema.py`, `types_schema.py` and the store's steps
    (no column, no table, no step); the candidate block (`build_candidates`, and `ObjectIndex.rule_hits`, `candidates`,
    `in_text`, `near`, `by_stems` with their meanings); the prompts and their digests; the draft's version;
    `apps/mdfy-pipeline/src/memory_os/model_config.py`.
  - Must keep working: what revisions 1 to 3 name, with AC-20 as revised, and the module's tests. The tests expected to
    change, and why:
    - the extractor version, `2.4` → `2.5` and `3.4` → `3.5`: `test_extraction_run.py::test_the_draft_keeps_every_item_its_quote_state_and_decision_and_the_blocks_hold_no_front_matter`;
      `test_owner_guard.py::test_the_single_run_applies_the_guard_and_the_alias_rule_too` and
      `::test_a_staged_run_applies_the_guard_and_the_alias_rule`;
      `test_merge_guard_decisions.py::test_the_single_run_keeps_merge_refused_counts_it_and_logs_no_form_or_quote`;
      `test_script_guard.py::test_ac18_i_the_single_run_refuses_the_cross_script_alias_keeps_the_others_and_counts_it`
      and `::test_ac19_the_staged_run_gives_the_same_decisions`;
      `test_second_look_backfill.py::test_vi_a_a_backfill_pick_with_no_second_look_file_is_unsure_with_a_pair_and_counts_the_pair_as_asked_and_refused`;
      `test_second_look_cli.py::test_a_second_look_answer_file_restores_the_merge_and_the_counts_reach_the_run_and_the_log`
      and `::test_a_staged_run_takes_the_second_look_file_and_keeps_its_digest_beside_the_prompt_digests`;
      `test_staged_cli.py::test_process_is_staged_by_default_and_takes_the_answers_of_each_pass`;
      `test_staged_run.py::test_a_staged_run_makes_a_roots_request_a_subtypes_request_for_work_and_a_links_request`,
      `::test_a_new_registry_version_leaves_a_read_note_unchanged_and_the_run_records_the_versions` and
      `::test_the_single_run_is_kept_exactly_one_request_its_system_line_its_digest_and_a_version_two_draft`;
      `test_types_backfill.py::test_the_backfill_adds_only_the_new_types_drops_the_rest_one_by_one_and_is_never_repeated`;
    - the passage gate's floor: `test_second_look.py::test_the_version_gate_compares_dotted_parts_as_numbers_within_the_major_part`
      and `::test_a_model_pick_is_shown_only_from_a_draft_of_the_guard_era_and_never_one_of_layer_second_look` (a `3.4`
      `model` pick is no longer shown);
    - the decision: `test_second_look.py::test_ii_c_the_stored_forms_and_the_later_decision_are_the_same_whichever_path_merged_first`
      (history B's B2 goes to the second look and becomes a new Person; AC-20 (ii-c) as revised);
    - the counts: `test_matching_policy.py::test_counts` (`matching.counts` gains `merges_hint_only`).

    The Architect found no other test that stores a form by a second look and uses it in a later note. Any other
    existing test that fails is reported by the Implementer with its cause, not taken as expected.
  - Also changed, for pointers only: SPEC-074's version line (`3.4` read as `3.5`) and its step 11 (the owner's guard
    reads the owner's strong forms), each with a marked sentence by its writer.
- **Amendment 29** *[amendment 29]*.
  - May change:
    - `extraction/prompt.py`: in `PROMPT` and `ROOTS_PROMPT` only the `object` line and the two added paragraphs, as
      amendment 29 writes them;
    - `extraction/registry_view.py`: `DEFINITIONS["task"]` and `DEFINITIONS["meeting"]`, as written there;
    - `extraction/mergeguard.py`: `grounded`, and `refuses`'s argument `text` (`stands`, `has_key_of` and
      `MERGE_ENDING` unchanged);
    - a new `extraction/repeats.py`: `REPEAT_MIN = 3` and one pure function `find(items) -> {item key: kept item key}`,
      with no store and no log;
    - `extraction/matching.py`: `decide` passes the note's text to the guard, treats every index rule hit of an
      ungrounded name as hint-only, skips repeats, `Decision.cause` `name_ungrounded`; `counts` gains `repeats` and
      `key_ungrounded`;
    - `extraction/run.py`: the call of `repeats.find` after step 10 (staged: after the range check), the text passed to
      `decide`, `ANSWER_REPEATS`, the draft fields `decision: repeat`, `repeat_of`, `object_id`, the counts;
    - `extraction/batch.py`: a repeat makes no object and no form, its references resolve to the kept item's object,
      a self link makes no claim (`links_self`, logged in `BATCH_BUILT` by `run.py`, `backfill.py` and `fill.py`
      *[amendment 29, reading]*);
    - `extraction/draft.py`: `export_v1` gives a repeat `resolved_to` its kept item's and `merged_by: "repeat"`;
    - `extraction/secondlook.py`: the cause `name_ungrounded` in the record (not in `hint_pairs`);
    - `extraction/__init__.py`: the versions `2.6` and `3.6`;
    - `inbox/backfill.py` and `inbox/fillpolicy.py`: the repeats of a backfill answer, the note's text to the guard and
      the rule layer, the counts; `inbox/fill.py`: skip a stored item of decision `repeat`, its `repeats` 0; pass the `eligible_text` block stored with
      the draft's run to `fillpolicy.decide`, and count `key_ungrounded` *[amendment 29, reading]*;
    - their tests, with invented text only; `apps/graph/AGENTS.md`'s events (`ANSWER_REPEATS`, the new counts) and
      known limits.
  - Must not be touched: `SUBTYPES_PROMPT`, `LINKS_PROMPT`, `BACKFILL_PROMPT`, `SECOND_LOOK_PROMPT` and their digests;
    `stage_blocks.py` (Work's staged line); `normalize.py`, `scriptguard.py`, `quotes.py` (the quote stays literal);
    `secondlook.VERSION_FLOOR`; the candidate block (`build_candidates` and `ObjectIndex`'s lookups); `extraction/schema.py`
    and its limits; the store's steps (no column, no table); the draft's version; `registry/base.toml` and the registry
    version; `apps/mdfy-pipeline/src/memory_os/model_config.py`; anything in the research prototype outside this repository (the scorer, the gold
    and the hand matches).
  - Must keep working: amendments 1 to 28 as amended, AC-1 to AC-20 with their injected outcomes, and the module's
    tests. The tests expected to change, and why:
    - the extractor version, `2.5` → `2.6` and `3.5` → `3.6`: every test that asserts the run's or the draft's
      `extractor_version` (in `test_extraction_run.py`, `test_merge_guard_decisions.py`, `test_owner_guard.py`,
      `test_script_guard.py`, `test_second_look_cli.py`, `test_second_look_backfill.py`, `test_staged_cli.py`,
      `test_staged_run.py`, `test_types_backfill.py`, `test_hint_forms.py`); the passage gate's floor tests
      (`test_second_look.py`'s and `test_hint_forms.py`'s `version_passes`) do not change;
    - the slot's digest: `test_staged_run.py`'s assertion that the single run records `0f770346…`;
    - the counts: `test_matching_policy.py::test_counts` (`matching.counts` gains `repeats` and `key_ungrounded`).

    Any other existing test that fails is reported by the Implementer with its cause, not taken as expected.
  - Also changed, for pointers only: SPEC-074's version line (`3.5` read as `3.6`), its AC-14's slot digest and its
    "Definitions" (the task and meeting lines changed by SPEC-069 amendment 29), each with a marked sentence by its
    writer, who is told.
- **Amendment 29, revision 2** *[amendment 29, revision 2]*.
  - May change:
    - `extraction/mergeguard.py`: the new `one_word`, `shares_word` *[amendment 29, revision 2, reading]* and `evidence`. `stands`, `has_key_of`,
      `grounded`, `refuses`, `MERGE_ENDING` and `MIN_KEPT` are unchanged.
    - `extraction/index.py`: `ObjectIndex.shares` and its per-note-run read of `idx_keys` into the sorted word map
      *[amendment 29, revision 2, reading]*. `inbox/memindex.py`:
      `MemIndex.shares`.
    - `extraction/matching.py`: the weak test in `decide` (the withdrawal of weak strong hits, the cause `form_weak`
      after `_refusal_cause`, the shape-2 cause) and `counts` with `form_weak`.
    - `inbox/fillpolicy.py` and `inbox/backfill.py`: the same test and count. `inbox/fill.py`: the count.
    - `extraction/secondlook.py`: the cause `form_weak` in the record, and `weak_pairs` in `SECOND_LOOK_ASKED`.
    - `extraction/run.py`: the count in `MATCHES_DECIDED` and `NOTE_RUN_FINISHED`.
    - `extraction/__init__.py`: the versions `2.7` and `3.7`.
    - Their tests, with invented text only, and `apps/graph/AGENTS.md`'s counts and known limits.
  - Must not be touched:
    - every prompt and its digest, `registry_view.py` and the rendered registry blocks, and `stage_blocks.py`;
    - `normalize.py`, `quotes.py`, `scriptguard.py` and `repeats.py`;
    - `extraction/schema.py`, the store's steps (no column, no table) and the draft's version;
    - `secondlook.VERSION_FLOOR`, `SECOND_LOOK_MAX_PAIRS` and `SECOND_LOOK_PROMPT`;
    - `registry/base.toml`, `model_config.py`, and anything in the research prototype outside this repository.
  - Must keep working: amendments 1 to 29 as amended, AC-1 to AC-21 with their injected outcomes, and the module's
    tests. The tests expected to change, and why:
    - the extractor version, `2.6` → `2.7` and `3.6` → `3.7`, in the tests amendment 29 lists for its own version
      change, and in amendment 29's pin of the rendered registry blocks beside the versions;
    - the counts in `test_matching_policy.py::test_counts`, because `matching.counts` gains `form_weak`.

    Any other existing test that fails is reported by the Implementer with its cause, not taken as expected.
  - Also changed, for pointers only: SPEC-074's version line (`3.6` read as `3.7`), with a marked sentence by its
    writer, who is told.
- **Amendment 30** *[amendment 30]*.
  - May change: `apps/graph/src/kos_graph/extraction/model.py`: a `LOOPBACK` constant, a new `loopback_host`, the
    host check in `configure` chosen by the job's `locality`, and the module docstring's line on the call;
    `apps/graph/tests/test_extraction_model.py` with AC-22's tests. A stub of the tests' own may be added under
    `apps/graph/tests/`.
  - Must not change: `extraction/egress.py`, `HttpTransport`, `configure_injected`, `https_host` and the refusals and
    order of step 1 for a `cloud` job; the request body, the prompts and their digests; the extractor versions (no
    answer or draft changes); the log's events and fields.
  - Depends on SPEC-064's fifth amendment of 2026-12-04, in `model_config.py`. Its scope belongs to that
    specification, and the models-file session reviews it.
  - Must keep working: amendments 1 to 29 as amended, AC-1 to AC-21, and the module's tests unchanged. Any test that
    fails is reported by the Implementer with its cause.
- **Amendment 31** *[amendment 31]*.
  - May change:
    - `apps/graph/src/kos_graph/extraction/model.py`: `DEADLINE_SECONDS` (240), a new `MAX_ANSWER_TOKENS` (8192),
      `HttpTransport` (the worker thread and the caller's bounded wait under one lock, the module's own `connect` and
      TLS wrap, the address and port, the header set, `phase` and `bytes`) *[amendment 31, reading B-1 to B-3]*,
      `request_body` (the cap), `ModelSource.get` (a timeout not retried; `ms`, `phase`, `bytes` on
      `MODEL_CALL_FAILED`; the last try's record on every `ModelUnavailable`), `_answered` and `CallRecord` (`finish`),
      `obtain` (a truncated answer before the schema check), `retry_hint`'s whole-answer reasons, the module
      docstring's line on the call.
    - `extraction/draft.py`: `REASONS` gains `answer_truncated`.
    - `extraction/secondlook.py`: a truncated answer makes every pair `answer_invalid`.
    - Their tests, with invented text only; a stub of the tests' own under `apps/graph/tests/`; `apps/graph/AGENTS.md`'s
      lines on the call, the log and the known limits.
  - Must not change: `model_config.py`, SPEC-064 and `docs/models.example.toml`; every prompt and its digest; the
    extractor versions (`2.8`, `3.8`) and the draft's version; the store's steps; `repeats.py`; `RETRY_DELAYS` and the
    handling of 429, 402 and 403; step 1's checks and order; `egress.py`; `configure_injected`; the events of the log
    (two fields are added, no event).
  - Tests expected to change, and why:
    - `test_extraction_model.py::test_a_timeout_a_429_and_a_5xx_are_tried_twice_more_after_2_and_8_seconds`: a timeout
      is no longer retried (the 429 and 5xx part stays);
    - `test_second_look_cli.py::test_a_timeout_on_every_attempt_of_the_second_look_makes_every_pair_call_failed`: one
      `reason=timeout`, not three;
    - `test_openrouter.py`'s set of body keys gains `max_tokens`;
    - a test that counts the `draft_calls` rows of a run ended `model_unavailable` by a timeout, a 5xx or an
      unreachable host: one row more, the failed request's *[amendment 31, reading N-8]*;
    - the transport tests that build `HttpTransport` keep their cases through the new connection.

    Any other existing test that fails is reported by the Implementer with its cause, not taken as expected.
  - Also changed, for pointers only: SPEC-074 step 9's hint reasons gain `answer_truncated`, with a marked sentence by
    its writer, who is told.
  - Must keep working: amendments 1 to 30 as amended, AC-1 to AC-22 with their injected outcomes, and the module's
    tests.
- **Amendment 32** *[amendment 32]*.
  - May change:
    - the new `apps/server/src/GraphRun.ts` (the service, its layer, its launch value, `GraphRunRefused`,
      `graphFields`, the output line's schema) and `apps/server/src/GraphRunRoutes.ts`, with their tests and a stub
      command under `apps/server/src/fixtures/`;
    - `apps/server/src/PipelineEnvironment.ts`: `graphEnvironment`, beside `stepEnvironment`, which is unchanged;
    - `apps/server/src/ModelConfigCheck.ts`: the `extract_graph` row, additively; `apps/server/src/PipelineProcess.ts`:
      the `configured` callback carries that row; `apps/server/src/Pipeline.ts`: the tag `GraphJobCheck` with the
      latest row; their tests;
    - `apps/server/src/main.ts`: the composition; `apps/server/src/WebApp.ts`: its comment's list of paths;
    - `apps/web/src/graphRun.ts`, `graphRunPanel.tsx`, `graphRunWords.ts` (new) with their tests; `library.tsx`: the
      panel's place; `styles/app.css`, only what the panel needs; `apps/web/vite.config.ts`: the proxy of `/graph`;
    - `docs/development.md`, `docs/deployment.md` and the server's part of `docs/architecture.md` on the button and
      `GRAPH_DATA_DIR` (`docs/architecture.md` holds another session's uncommitted change, which is kept);
      `apps/graph/AGENTS.md`: one paragraph saying the server runs `process` this way;
    - `apps/graph/tests/test_amendment31.py`: only the loopback port of its address example, to the one amendment 31
      now names *[amendment 32, reading B-3]*; a test may be added under `apps/graph/tests/` that writes sample log
      and output lines with the module's own functions for the server's tests to use.
  - The browser check's correction and the children's rule *[amendment 32, browser check]* *[amendment 32, the children's rule]*: `GraphRun.ts`
    (`graphFields`' lists: the fields the count found missing, the decimal, version, day, short-key and store-identifier
    keys, `message`), `PipelineEnvironment.ts` (`graphEnvironment` takes no `UV_*`), their tests, and the test that
    reads the module's `log.event` calls. Once `T-100` merges, `GraphRun`'s launch joins the `--no-env-file` test in
    `Search.test.ts`, which checks every `uv run` of the server's children.
  - Must not change: every file under `apps/graph/src/` (the module's commands, output line, exit codes, log, the
    extraction, the prompts and their digests, the registry); `apps/mdfy-pipeline/src/memory_os/model_config.py`,
    SPEC-064 and `docs/models.example.toml`; the pipeline's and search's Python; `apps/search`; `packages/lake`; the
    MCP tools; `LocalOnly.ts`; `stepEnvironment` and every other child's environment (~~its `UV_ENV_FILE` gap is a
    task of its own~~ brought to the children's rule by `T-100`, another session's change *[amendment 32, the children's rule]*); any lock file (no `pnpm install` that changes `pnpm-lock.yaml`, no `uv lock`). Slice 6 (`Graph.ts`,
    `GRAPH_ENABLED`) is not built here.
  - Depends on, for a commit *[amendment 32, reading N-14]*: `apps/graph/` is not yet tracked, and the committed
    `model_config.py` still reserves `extract_graph` (`RESERVED_JOBS`); the job and its `jobs` row exist only in the
    working copy (the models-file session's change). The button is committed with or after them, never before.
  - Outside the repository, not part of this change: the stands' entries in the launch configuration (the
    Verifier's), and any installation's own settings and restart.
  - Must keep working: amendments 1 to 31 as amended; `pnpm check`, `pnpm test`, the module's and the pipeline's
    tests; the pipeline, search, every MCP tool and the web app's other pages as before.
- **Amendment 33** *[amendment 33]*.
  - May change:
    - `extraction/mergeguard.py`: the new `anchored`; every other function and constant unchanged.
    - `extraction/matching.py`: `_weak_form`, `_weak_pick` and `_weak_hit` (the known object's strong forms passed,
      condition 3), and `decide`'s argument for the deciding run's source content. `inbox/fillpolicy.py`: `_weak_form`,
      `_weak_hit` and `decide` the same way. `extraction/index.py`: a read-only accessor of the source content that made
      an object (or a field of `Known`); `inbox/memindex.py`: that content in `objs`; their callers in `extraction/run.py`
      and `inbox/` pass the deciding run's content *[amendment 33, reading B-1]*.
    - `extraction/__init__.py`: the versions `2.9` and `3.9`.
    - Their tests, with invented text only, and `apps/graph/AGENTS.md`'s known limits (the first of a kind closed for a
      known object whose strong forms hold the word in no fuller name; a common word stored beside a fuller name of its
      object still merges by code *[amendment 33, reading B-2]*; a one-word name asked on every later note).
  - Must not be touched: every prompt and its digest; `registry_view.py`, `stage_blocks.py` and the rendered registry
    blocks; `normalize.py`, `quotes.py`, `scriptguard.py`, `repeats.py`, `secondlook.py` (its request, checks,
    `VERSION_FLOOR` and `SECOND_LOOK_MAX_PAIRS`); in `index.py` and `inbox/memindex.py`, `shares` and the word map;
    `extraction/schema.py`, the store's steps and the draft's version; the counts, fields and events of the log;
    `registry/base.toml`, `model_config.py`, the server, and anything in the research prototype outside this repository.
  - Must keep working: amendments 1 to 32 as amended, AC-1 to AC-24 with their injected outcomes except AC-20 (ii)'s Person case and
    AC-21 (x-c), as amendment 33 says, and the module's tests. The tests expected to change, all from `enriched` to `unsure` with a pair (or a
    pair more), because a known object's only strong forms are one word and none is anchored (counted by the Architect
    with the rule patched in memory: 991 pass today, ~~these 15 change~~ 15 changed without B-1's exemption, 14 with it,
    no other *[amendment 33, reading B-1]*):
    - `test_amendment29_rev2.py`: `test_x_c_the_first_of_a_kind_still_merges_by_code`,
      `test_x_c_end_to_end_the_first_of_a_kind_still_merges_by_code` (both parameters) and
      `test_the_fill_enriches_by_rule_when_the_form_is_shared_by_no_compatible_object`: the known limit this amendment
      closes; their expectation is inverted;
    - `test_merge_guard_decisions.py::test_an_inflected_person_pick_enriches_and_with_the_ending_zero_it_would_be_refused`:
      AC-20 (ii)'s "Динара", now the second look (amendment 33, "Known limits");
    - `test_extraction_run.py` (~~`test_a_second_run_of_the_same_content_makes_no_second_meeting_and_creates_nothing_twice`,~~
      `test_a_name_the_target_already_has_is_not_a_refused_alias`), `test_hint_forms.py`
      (`test_a_hint_form_whose_key_is_the_keys_of_the_objects_name_keeps_its_strength`), `test_matching_policy.py`
      (`test_a_pick_of_another_type_is_unsure_but_a_work_and_a_task_are_compatible`), `test_matching_stems.py`
      (`test_note_b_is_offered_the_known_task_and_a_pick_enriches_it`,
      `test_note_b_saying_new_makes_a_second_task_and_no_pair_because_the_model_saw_the_known_one`),
      `test_merge_guard_decisions.py` (`test_the_quote_is_the_text_at_the_items_range_when_the_draft_keeps_it`,
      `test_a_backfill_pick_that_the_quote_names_is_taken_and_one_with_a_key_of_a_form_is_not_judged`),
      `test_owner_guard.py`
      (`test_rule_b_admits_the_alias_only_when_the_name_has_no_rule_hit_on_another_object_over_compatible_types`) and
      `test_staged_run.py` (`test_subtypes_are_decided_by_code_then_the_pass_names_by_name_and_one_dropped_item_keeps_its_root`):
      fixtures whose known object has a one-word name; the subject of each is another rule, so the Implementer gives
      the fixture's known object a strong fuller form (keeping the test's intent) rather than changing what it asserts,
      and says which, after checking that none is another same-content shape *[amendment 33, reading N-10]*;
    - `test_extraction_run.py::test_a_second_run_of_the_same_content_makes_no_second_meeting_and_creates_nothing_twice`
      is not refitted: it must pass unchanged, which B-1's exemption ensures *[amendment 33, reading B-1]*;
    - the extractor version, `2.8` → `2.9` and `3.8` → `3.9`, in the tests amendment 29 lists for its own version change.

    Any other existing test that fails is reported by the Implementer with its cause, not taken as expected.
  - Also changed, for pointers only: SPEC-074's version line (`3.8` read as `3.9`), with a marked sentence by its
    writer, who is told.
- **Amendment 29, revision 4** *[amendment 29, revision 4]*.
  - May change: `extraction/prompt.py`'s `SECOND_LOOK_PROMPT` (the two changes revision 4 gives, nothing else);
    `extraction/__init__.py`, the versions `2.10` and `3.10`; the tests that pin the second-look digest or text and
    the tests that pin the extractor versions (versions only).
  - Must not be touched: every other prompt and its digest, `SYSTEM_LINES`, the registry blocks; `secondlook.py` (its
    request's assembly, checks, `VERSION_FLOOR`, `SECOND_LOOK_MAX_PAIRS`); `mergeguard.py`, `matching.py`,
    `inbox/fillpolicy.py`, `index.py`, `inbox/memindex.py` (amendment 33's rule); the store, the draft's version, the
    counts, fields and events of the log; the gold (digest `f5c7c2ba16c6ee16…`), the scorer `xt.py`, the models
    files; the server and the research prototype outside this repository.
  - Must keep working: amendments 1 to 33 as amended, AC-1 to AC-25 with their injected outcomes, and the module's
    tests. Any test that fails other than those named above is reported with its cause, not taken as expected.
  - Also changed, for pointers only: SPEC-074's version line (`3.9` read as `3.10`), by its writer, who is told.
- **Amendment 34** *[amendment 34]*.
  - May change, in `apps/graph/src/kos_graph/`:
    - `extraction/note.py`: the dispatch to the speech reader by the header's `speech_timeline_version`; the mapping
      of its result to the shape `build_seeds` reads; the transcript as the one eligible run; the rows as units with
      `unit` (`segment:<n>`) and `anchor` (`speech-s<n>`); `NoteRead.material`; `_passage` and `_literal_passage`
      taking the unit's label from `unit`. `build_seeds`, `render_seeds`, the compact and Harness branches,
      `MAX_ELIGIBLE_CHARS` and `MAX_PASSAGE` unchanged.
    - `extraction/quotes.py`: `find`'s unit label from the unit's `unit` when given, else `fragment:<id>`; nothing
      else.
    - `extraction/model.py`: `egress_check` takes the note's material and `also` as `(digest, material)` pairs;
      `EGRESS_DECIDED` and `EGRESS_REFUSED` gain `material`.
    - `extraction/egress.py`: `other_sources` returns pairs by `run_runs.material`; the filtering condition (scope
      `listed` or any source judged not allowed); `BLOCKS_FILTERED`'s `scope` as answered.
    - `extraction/run.py` and `inbox/backfill.py`: `NOTE_READ material`; the material recorded on the run; the
      question asked with it; `skipped` `transcripts_not_allowed` and the fail-closed rule; the filtering condition
      passed where `listed` was (to `secondlook.look` too, whose code is unchanged).
    - `extraction/persist.py`: writing `run_runs.material`; the store's step `0005_run_material` (beside the step
      list in `store.py`, with its own SQL as earlier steps have).
    - New `apps/graph/scenarios/speech_persona.py`; new `apps/graph/tests/test_amendment34.py`; the AC-19 test of a
      speech note (now `transcripts_not_allowed`); the tests that pin the store's schema version (the number only);
      fixture models files that gain a `transcripts` rule for the speech cases.
    - `apps/server/src/GraphRun.ts`: `material` among the code keys, and its test if one lists them;
      `apps/graph/tests/test_graph_run_lines.py` stays in step.
    - `apps/graph/AGENTS.md`: speech notes read, the new reason, the known limits, and that a `byte_range` is in the
      transcript for a `segment:` unit *[amendment 34, reading]*.
  - Must not be touched: every prompt, its text and digest, `SYSTEM_LINES`, the registry blocks and their pin;
    `prompt.py`, `registry_view.py`, `stage_blocks.py`, `matching.py`, `mergeguard.py`, `normalize.py`,
    `scriptguard.py`, `repeats.py`, `index.py`, `inbox/fillpolicy.py`, `inbox/memindex.py`; `secondlook.py`'s code
    (its request, checks, `VERSION_FLOOR`, `SECOND_LOOK_MAX_PAIRS`); the extractor versions `2.10` and `3.10` and the
    draft's version; `model_config.py` (its `extract_graph_allows` already takes the material and the pairs); the
    pipeline's readers and fixture tools (`speech_note_reader.py`, `compact_note_reader.py`, `literal_rule.py`,
    `speech_fixtures_v2.py`), which are loaded by path, never copied or changed; the gold, the scorer and the models
    files of the persona stands; the research prototype outside this repository.
  - Must keep working: amendments 1 to 33 as amended; AC-1 to AC-26 with their outcomes, except AC-19's speech case
    as amendment 34 says; the module's tests, the server's `pnpm check` and `pnpm test`, and the pipeline's tests. Any
    other test that fails is reported by the Implementer with its cause, not taken as expected.
  - Also changed: SPEC-074's paragraph on quotes, units and anchors, with a sentence marked for amendment 34.
  - Outside the repository, not part of this change: the stand's entry in the launch configuration and its models
    files (the Verifier's), and the deployed instance file (whoever keeps it, on the owner's recorded word).

- **Amendment 35** *[amendment 35]*.
  - May change, in `apps/graph/src/kos_graph/`: `extraction/registry_view.py` (`DEFINITIONS["task"]` only);
    `extraction/__init__.py` (the versions `2.11` and `3.11` and their comments); `extraction/batch.py` (`NoteFacts.file_name`,
    `content_name`, the content's declaration, a fill's or backfill's content named by its ID *[amendment 35, reading]*);
    `extraction/source.py` (`file_of` returns the file's name too);
    `extraction/commands.py` (`Planned.file_name`, passed to `process_note`); `extraction/run.py` (`process_note`'s
    `file_name`, into `NoteFacts`); `claims.py` (the two fields of a `lake_id` declaration); `enter.py` (the guarded rename
    and `OBJECT_RENAMED`). New `apps/graph/tests/test_amendment35.py`; `test_amendment29.py`'s Task line and block digests;
    the tests that pin the extractor versions (versions only). `apps/graph/AGENTS.md`: the naming, the event, the versions.
    New `apps/graph/scenarios/task-doers-and-source-names.md` and `apps/graph/scenarios/task-doers/` (five invented case
    notes and `expected.json`) for AC-28's live part *[amendment 35, reading]*.
  - Must not be touched: every prompt and its digest, `SYSTEM_LINES`, `STAGED_DEFINITIONS`, every other definition;
    `registry/base.toml`, `registry/proposals/`; the store's steps; `matching.py`, `mergeguard.py`, `secondlook.py`,
    `inbox/fillpolicy.py`; the gold, the scorer, the models files; the server, the web app; the research prototype outside this repository.
  - Must keep working: amendments 1 to 34 as amended; AC-1 to AC-27 with their outcomes; the module's tests. Any other test
    that fails is reported by the Implementer with its cause, not taken as expected.
  - Also changed: SPEC-070's claim format gains a declaration shape (a `lake_id` declaration with `name` and `rename_from`),
    with its identity step and event table, a change of SPEC-070's contract and not only a pointer *[amendment 35,
    reading]*; for pointers only, SPEC-074's version line (`3.11`) and SPEC-096's version line (`3.11.5`); each with a
    sentence marked for amendment 35.

- **Amendment 37** *[amendment 37]*.
  - **May change**, in `apps/graph/src/kos_graph/`:
    - `extraction/registry_view.py` (`DEFINITIONS["product"]` only);
    - `extraction/prompt.py` (the "Names." sentence, the `date` lines' sentences) and `harness/passes.py` (`DATE_LINE`,
      `BACKFILL_DATE_LINE`, `REVIEW_FILES`'s sentence on `allowed`; `NAMES` follows `prompt.py`);
    - `extraction/draft.py` (`AnswerRejected.given` and `.allowed`, `name_has_doer`) and `extraction/model.py`
      (`retry_hint`);
    - the Harness route's remark rows (`allowed`);
    - `extraction/stages.py` or `extraction/run.py` (the doer check after the links, `TASK_NAME_HAS_DOER`);
    - SPEC-070's code: `enter.py` (the empty-object check after step 4, the restore by a claim in step 1, the events),
      `lake.py` (`LakeWriter.trash` and `.restore`, the app's tools as they are), `store.py` (one step: `asrt_emptied`);
    - `cli.py` (`emptied list`, `emptied restore`).
  - **Also may change:** new `apps/graph/tests/test_amendment37.py`; the pinned digests in `test_amendment29.py` and the
    Harness pins; `apps/graph/AGENTS.md` (the commands, the events, the counts); `apps/graph/scenarios/concept-release.md`
    (part 1, step 9). Live records go to `apps/graph/scenarios/task-doers-and-source-names.md`, written by the product
    session's Verifier.
  - **Must not be touched:** every other definition; matching, `mergeguard.py`, `secondlook.py`, `VERSION_FLOOR`; SPEC-070's
    withdrawal, statuses and projection rules; `registry/base.toml`; the gold, the scorer and the models files; the server
    and the web app.
  - **Must keep working:** amendments 1 to 36 as amended; AC-1 to AC-28 with their outcomes; the module's tests. Any other
    test that fails is reported by the Implementer with its cause, not taken as expected.
  - **Also changed:** SPEC-070's entry steps 1 and 4, its store tables, its output line, its events table and its
    `history` (`trash_changes`), each marked for amendment 37.

- **Amendment 38** *[amendment 38]*.
  - **May change:** `extraction/matching.py` (`given_name_hits`, its use in `rule_hits` and `decide`, the weak-form
    exception and the merge guard's bypass for a given-name pair); *[after round 3 of the reading]* the object line of
    `extraction/prompt.py` `PROMPT` and `ROOTS_PROMPT` and of `harness/passes.py` `OBJECT_LINE` (the `given`
    sentence), `draft.OPTIONAL` and the check of `given`, `extraction/index.py` and the store step
    (`idx_objects.given_key`), and the pinned digests in `tests/test_amendment29.py`; `inbox/fillpolicy.py` and `inbox/memindex.py`
    (the same function for the fill); `extraction/draft.py` (`given_name_refused` on the item); new
    `apps/graph/tests/test_amendment38.py`; `apps/graph/AGENTS.md` (the counts); the four case notes in
    `apps/graph/scenarios/task-doers/` and their lines in its `expected.json` *[after round 2 of the reading]*.
    The owner's guard is not changed.
  - **Must not be touched:** the prompts other than the `given` sentence, the registry blocks; the second look; the script guard; `OwnerGuard`;
    amendment 33 outside a given-name pair; every type but `person`; SPEC-070.
  - **Must keep working:** amendments 1 to 37 as amended and AC-1 to AC-31, AC-20, AC-21, AC-25 and AC-26's persona
    cases included.

- **Amendment 39** *[amendment 39]*.
  - **May change:** `extraction/quotes.py` (the plain view, its map, the third try, the widening, `quote_match` and
    `quote_matches`); the callers' counts in `extraction/run.py` and `inbox/backfill.py` (`QUOTES_FOUND`); the
    name and date checks that read `quote_at_range` (`extraction/mergeguard.py`, `extraction/matching.py`,
    `extraction/givenname.py`, `extraction/batch.py`), to also compare against its plain view; new
    `apps/graph/tests/test_amendment39.py`; `apps/graph/AGENTS.md` (the counts).
    *[after its reading]* Also: SPEC-070's `enter.py` (the `as_written` check on the plain view, through
    `quotes.plain`), and amendment 38's note scan in `extraction/givenname.py` (the plain view).
  - **Must not be touched:** the prompts and the registry blocks; the exact and whitespace tries; the reader and the
    eligible text; SPEC-070 beyond its `as_written` check.
  - **Must keep working:** amendments 1 to 38 and AC-1 to AC-32.

## What this specification takes from SPEC-070

By reference, not copied; SPEC-070's text wins where the two differ, and this one is corrected in place.

- **The module, store and runtime**: "The module", "The store" (versioning, one writer, `STORE_*` refusals); this
  specification adds the step `0002_extraction`.
- **The Lake client and the guard**: "The Lake client and the test-Lake guard" (`LakeClient`, `open_test_lake`,
  `--test-lake`, the marking of a new, empty Lake, the client name `kos-graph/<run_id>`); the registry ensured after the
  guard.
- **The registry**: "The registry", base `0.1`, which holds every entry this specification uses. It writes them by
  their keys, the snake case of the names there (`person`, `organization`, `product`, `work`, `project`, `task`,
  `meeting`, `system_work`, `content`, `meeting_recording`; `participant_of`, `part_of`, `assigned_to`, `member_of`,
  `about`, `records`, `mentioned_in`, `same_as`, `possibly_same_as`; `state` with members `state.open` …
  `state.cancelled`, `due_date`, `role`, `date`; the built-in `aliases`); the model sees the names.
- **The claim hand-off and its entry**: "The claim hand-off `kos-graph.claims/1`", "Dates: from as written to an
  interval" (also used by step 5 to resolve the reference dates), "Entering a batch" and its answer, "Withdrawal".
- **The shared tables**: "Shared tables" (exit codes, refusal reasons, the log contract and shared events, the fault
  variable); this specification adds only the rows named in "Exit codes and refusals of these commands" and "Log".

## Open questions

Answered by the owner on 2026-12-02 in the graph-module session, and written into the text above: the object index
lives in the graph store for week 50, search's meaning layer over objects comes in week 51 through the search module
(the departure from product decision `DEC-322`'s place); the writer hands links and changing values to SPEC-070 as
claims already in week 50 (the join product decision `DEC-329` put in week 51), with no direct-write fallback; the
module has no lock for now and runs under the pipeline module's interpreter.

- [non-blocking] **1. The `extract_graph` job** is added to `model_config.py` in this working copy (keeping to product
  decision `DEC-318`: no key from the environment but by the file's reference). The session that owns the models file
  is told before the change and reviews it; if it objects to the shape, the job's answer form is the one thing that
  changes.
- [non-blocking] **3. The module's lock.** Weighed when the commit is prepared (the owner's answer). Slice 6's child
  steps (`sync`, `migrate`, `serve`) are written then: with a lock as search's, or under the pipeline's interpreter.
- [non-blocking] **4. The run in the Lake.** The run ID travels in the MCP client name in week 50. The optional `run`
  argument on the MCP write tools and the Extraction run object (product decision `DEC-324`) are week 51, with a notice
  to the app's author.
- [non-blocking] **5. The key of the fed child** (week 51). The child gets no key variable, so the extraction job's
  provider must name its key by a mode-600 file or a Keychain item; where the owner keeps the OpenAI key today does not
  qualify. The owner places it before slice 6.
- [non-blocking] **6. If h wins the measurement.** The owner chooses before slice 5 whether AC-15 runs on h's rules
  (which give no task state from prose) or on t1's prompt. Default proposed: t1's prompt for the whole of slice 5, h
  kept as the fallback for the local model (week 52).
- [non-blocking] **9. "Rendering of".** Notes are not Lake objects (product decision `DEC-315`), so the link from a note
  to its content with its epoch lives in `idx_renderings` and in every claim's source until the note is recorded in
  the Lake (product task `T-310`).
- [non-blocking] **10. Two readings of product decision `DEC-327`, for the product session.** (a) It asks every
  extracted object to keep "a provenance link: content, note epoch and unit"; this text links a meeting note's objects
  `mentioned_in` the Meeting and names the content, epoch and unit in each assertion's source. The other reading:
  `mentioned_in` always to the Content, plus a separate attachment to the Meeting. (b) It asks for "the meeting (or
  another recorded event)" when the identity names a dated event with parties; week 50 makes an event only for
  `doc_type: meeting_notes`.
- [non-blocking] **11. The frozen set may hold no meeting note.** In the measurement's pipeline instance, 4 of the 17
  notes had failed enrichment when this was written, the corpus's only meeting notes among them. AC-10's real-run half
  needs at least one enriched note whose `doc_type` is `meeting_notes`: if the measurement's final set still has none,
  the stand enriches a one-byte-changed copy of that meeting document itself (a new content) and the follow-up note of
  AC-15, and AC-14's bar is computed over the notes the measurement froze as enriched. On the stand all 17 are now
  enriched, but the meeting document's header says `doc_type: note`, so the 17 make no recorded meeting. AC-10's real
  half rests on the one-byte-changed copy and the follow-up note, each only if Enrich types it `meeting_notes`; if
  neither is, the real half is unverified and the Verifier says so (the injected half stands), since the content's
  type comes from the header's `doc_type` alone (`DEC-327`).
- [non-blocking] **12. An interrupted create.** `create_object` is not idempotent (`mcp-schema.md`, "Repeating a
  call"), and only SPEC-070's entry calls it. Whether a declared ref is recorded `pending` before its create, and found
  again by type and exact name on resume, is SPEC-070's to state; this text relies on a ref never giving two objects.
- [non-blocking] **13. Two read tools through SPEC-070's client.** SPEC-070's `LakeClient` lists the read tools
  `get_object`, `list_objects`, `list_types` and `get_properties` and returns a tool's `structuredContent`. This module
  also reads `processing` (which answers `structuredContent`) and `read_note`, which answers text items and no
  `structuredContent` (`mcp-schema.md`, "The pipeline's processing and notes"). The client gains these two reads, the
  second returning its text items, as part of this change in `kos_graph/lake.py`; SPEC-070 is told.
- [non-blocking] **14. Where an installation's graph store is** *[amendment 32]*. Closed on 2026-12-04, the default
  accepted on the owner's behalf by the product session: `GRAPH_DATA_DIR` when set, else `<DATA_DIR>/graph`; an
  installation whose existing store lies elsewhere sets the variable. A wrong value disables the button or is refused
  by the guard before any note is read or any model called.
- [non-blocking] **15. A count of links of its own** *[amendment 32]*. Closed on 2026-12-04, the default accepted on
  the owner's behalf by the product session: the panel shows one count, "links and values"; the module's output line
  gains no `links` field.
- [non-blocking] **16. Long recordings** *[amendment 34]*. A transcript over 48,000 characters (about fifty minutes of
  speech, estimated) ends `not_done` `note_too_long`, as a long text does; the pipeline describes recordings of up to
  two hours. Windows over the eligible text (`DEC-320`'s option a) would serve both and are not part of `T-323`. For
  the product session to queue, or not.
- [non-blocking] **17. Two results for a refused egress** *[amendment 34]*. A transcript the models file does not
  allow ends `skipped` `transcripts_not_allowed`; a text it does not allow still ends `not_done` `egress_not_allowed`
  (amendment 27, exit 7). Making text's refusal `skipped` too would change text notes' outcomes and exit status, so it
  is left as it is; the product session may ask for it as a change of its own.
- [non-blocking] **18. Concept** *[amendment 35]*. Held by the owner for an options memo on the ontology (`DEC-384`,
  "Concept is reopened"). Its name, definition, parent, place (base file or inbox release) and `mentioned_in` are taken from
  the ontology he chooses, in a revision of amendment 35. *[amendment 36]* Answered on 2026-12-10 (`DEC-384`): one root
  `concept` released through the inbox with the pack of SPEC-074, under the bar of SPEC-074 Amendment 5.
- [non-blocking] **19. The cost of the version rise** *[amendment 35]*. `2.11`/`3.11` make every note of an instance run again
  once on its next press, with its model calls, as every earlier rise did; the product session weighs it before an
  instance's next press.
- [non-blocking] **20. A source node trashed in the app** *[amendment 35, reading]* (the reading's N-5). Each full run of its
  note now also logs `INPUT_REFUSED object_not_found` for the content's rename declaration; its claims were refused
  `object_not_found` before, so only the log line is new. Left as it is.
- [non-blocking] **21. One label on several source nodes** *[amendment 35, reading]* (the reading's N-6). Each new version of
  a file is a new content with the same file name, and in the title fallback a meeting recording and its Meeting share a
  name; the content ID alias tells them apart, but the web view shows only the name. For the product session to weigh
  (for example a date or version beside the name).
- [non-blocking] **22. A touch in the app that leaves no trace** *[amendment 37]*. The app's MCP shows no author of an
  object's changes. Its events carry the client's name, `kos-graph/<run ID>` for this module, but no tool reads them. So
  code sees a touch only by its traces (amendment 37, item 2). A read tool for an object's change authors would let code
  skip any object a person changed. This is a notice to the app's author (`DEC-304`: nothing waits for it).
- [non-blocking] **25. A hand-merge, and a search for orphans and duplicates** *[amendment 38; `DEC-384`, third
  round, open]*. The owner asks for two things that this build does not design:
  - a way to collapse two objects into one himself, through his agent (MCP) or in the app's UI;
  - an asynchronous service, later, that finds orphans and duplicates.

  The app's MCP has no tool that merges two records. The choice between a true merge and an explicit alias link
  between duplicates is to be thought through first. A hand-merge will also give the "owner split" signal that
  amendment 38 dropped.
- [non-blocking] **24. A bare given name as the Lake name** *[amendment 38]*. When a full name joins an object made
  under a given name alone, the object keeps the short Lake name and gains the full name as an alias. Renaming it to
  the fuller name would be a second exception to `DEC-332`, beside amendment 35's code-made names. It is left to the
  owner's word.
- [non-blocking] **23. The gold's task aliases** *[amendment 37]*. They stay in the action form that amendment 37, item 3,
  restores. If a later wording brings doer-first names back, the scorer, not the gold, should match a task by its action
  words.
- 2026-12-07 · amendment 34 read once by one Verifier; corrected for B-1, B-2 and N-notes.
- 2026-12-10 · amendment 35 read once by one Verifier (CHANGES); corrected for B-1, B-2, N-1 to N-4, N-7 and N-8.
- Read on 2026-12-02 by a Verifier: 26 findings (9 blocking, 17 non-blocking); corrected; confirmed by the Verifier, with 9 more findings (C-1 to C-9) corrected; ready.
