---
id: DEC-085
title: The DeepSeek V4.1 Flash jobs follow the provider the models file declares, and the money caps settle on the cost figure that provider declares
status: accepted
date: 2026-12-12
decided_by: architect; the owner for the move to OpenCode Go, 2026-12-12
---

## Context

Five clients run DeepSeek V4.1 Flash through OpenRouter:
- Harness Enrich (`harness_generate`, `harness_review`), through the pipeline's broker;
- picture and page reading (`read_pages`), through the pipeline's chat transport;
- object extraction on both of the graph module's routes: `extract_graph` through its chat client, and
  `extract_graph_harness` through the graph's broker;
- search's `answer`, through the search child.

The owner, 2026-12-12 (translated): "I would like to move the inference of DeepSeek V4.1 Flash to another provider
through OpenCode. I have a subscription there, and it will simply be cheaper. Leave everything else on OpenRouter,
that is the reranker and the embedder." His words name what stays, so every Flash job moves. Product decision 392
lists the jobs that move, search's answer with its query among them.

He chose the OpenCode **Go** subscription over the pay-per-token Zen, after being told two things: Go's documentation
says it is designed for OpenCode and other coding agents, and Go monitors traffic for abuse.

What the code pins today, checked on 2026-12-12 at `d95d090`:

- **The pipeline's broker** (`harness_broker.py`) posts to `openrouter.ai` at `/api/v1/messages`. It sends
  OpenRouter's `provider` table (`order`, `only`, `max_price`) and the session in the body (`session_id`), judges
  each answer's `provider` claim against Wafer and DeepInfra, and settles real spend from `usage.cost`. Its
  `review` and `structure` modes have no caller. `harness_enrich.authorize` refuses any Harness job that is not
  exactly that route (`route_refused`).
- **The graph's broker** (`apps/graph/.../harness/broker.py`) does the same with no session.
  `harness/config.route_ok` pins the OpenRouter base URL.
- **The chat clients.**
  - The pipeline's chat transport (`model_transport.py`) sends no `User-Agent` and no session.
  - The graph's chat client (`extraction/model.py`) sends `User-Agent: Python-urllib/<version>` and settles from
    `usage.cost`.
  - The search child sends `User-Agent: kos-search/1` and settles the answer from `usage.cost`.
- **The graph's run fingerprint** (`passes.runtime_pin_digest`) includes the SHA-256 of `broker.py`. So any edit of
  that file makes every note read again at the next "Update graph" press (SPEC-096 amendment (i), AC-i4: the owner's
  requirement is that no note is read again for a change that does not change the runtime).

Facts measured with the owner's key on invented text on 2026-12-12, outside the repository:
- **Endpoints.** Go answers Chat Completions at `https://opencode.ai/inference/go/openai/v1/chat/completions` and
  Anthropic Messages at `https://opencode.ai/inference/go/anthropic/v1/messages` (also `/inference/go/v1/messages`),
  streamed or not, with the model id `deepseek-v4.1-flash`.
- **Cost fields.** Its `usage.cost` is 0. `usage.opencode` carries:
  - `billing_source: "go"`;
  - `list_cost`: USD at list price (implied input USD 0.15 and output USD 0.60 per million tokens);
  - `allowance`: USD drawn from the subscription, about 0.6 × `list_cost` in the hours measured;
  - `tokens`: input, output, reasoning, cache read.
- **Doubled hours.** Go's documentation says weekday hours 01–04 and 06–10 UTC count double. How that shows in the
  two figures was not measured.
- **Headers.** A request with Python's default user agent and no session header got HTTP 403 from Cloudflare (error
  1010). With the client's own user agent and `x-opencode-session: <uuid>`, every call passed.
- **Reasoning.** The model reasons by default, and reasoning counts against `max_tokens`.
- **Limits:** a 5-hour allowance (20 % of the month), a weekly one (50 %), and a monthly one.
- **Retention:** zero for DeepSeek, valid through 2026-12-31 and renewed monthly.

The money caps settle on `usage.cost`: the USD 0.50 per description, the day's ceiling `MEMORY_OS_DSH_PILOT_CAP_USD`,
the graph's pass share and note cap, and the answer's per-answer and per-day caps. On Go that figure is 0, so without
a change every cap would silently stop binding.

## Options

Judged by five tests:
- the owner's move must be a models-file change, and so must the move back;
- the caps must keep meaning something under a subscription;
- no trust is widened: the sandboxed worker still cannot choose where its requests go;
- as little code as correctness allows;
- the next provider should not need the same work again.

1. **A second hard-coded host.** Each of the five clients learns "OpenCode Go" by name: its URL, header and cost
   field. It is the least design, but five places each grow a branch per host, the brokers stop being "fixed
   recipient" in a form a reader can check, and the next provider repeats the work.
2. **The provider declares what differs, and every client takes it from the models file.**
   - A provider gains three optional fields: the header its session goes in, the `usage` field that settles cost,
     and the `usage` field of an allowance drawn.
   - A provider may speak the Anthropic Messages protocol (`messages`), which is what the brokers use.
   - Every model client that may reach Go sends one fixed user agent of its own.
   - The host builds the broker's recipient from the job's provider (host, path, model id, session header, cost
     fields, whether OpenRouter's upstream pin applies) and hands it on the broker's control line, which the worker
     cannot touch.
   - OpenRouter is the same declaration with the defaults.

   It costs one small set of fields in `model_config.py` and a recipient argument in each client.
3. **A forwarding proxy on this Mac** that adds the headers and rewrites `usage.cost` from `list_cost`, declared
   with `forwards_to`. No client changes, but it brings a new long-running process to supervise, a new place the key
   lives, a trust surface between the sandbox and the network, and a cost field that is no longer what the provider
   said.
4. **Zen pay-per-token** instead of Go: `usage.cost` would be real, and nothing but the URL and headers would
   change. The owner chose Go.

Option 2 won. Option 1 lost on maintainability (a branch per host in five clients), option 3 on trust and
operations, option 4 on the owner's choice.

## Decision

Option 2, with these choices. The contract is in four places:
- SPEC-064's sixth amendment: the models file and the pipeline's chat transport;
- SPEC-099's amendment of 2026-12-12: the Enrich broker;
- SPEC-096's amendment (j): the graph's two routes;
- SPEC-091's Amendment 2: search's answer.

The Verifier's reading of the first draft and the orchestrator's answers of 2026-12-12 are applied.

1. **What a provider declares.**
   - `session_header`: a header name `x-…`. Absent, the brokers keep OpenRouter's body `session_id`, and the chat
     clients send none.
   - `settled_cost`: a dotted path under `usage`, default `usage.cost`.
   - `drawn_allowance`: a dotted path under `usage`, optional. It does two things: its figure is logged and caps
     nothing, and its presence makes the provider an allowance provider, which changes how a 429 is read (item 6).
     Only a subscription has an allowance to exhaust. A file that drops the field gets the rate-limit handling of a
     429, never the allowance stop (without the upstream pin a 403 still latches).
   - A new HTTP protocol value, `messages`. The Harness jobs post to `{base_url}/messages` of their provider, as they
     do on OpenRouter today.
2. **One user agent.** These send `User-Agent: knowledge-os/1.0`, to every provider:
   - every model request of the pipeline;
   - every model request of the graph;
   - every request of search's answer.

   Search's `embed` and `rerank` stay on OpenRouter and keep their `kos-search/1`. The value names the product, never
   the machine.
3. **The Harness route rule** is one pure function of a loaded configuration, `harness_recipient(eff, name)` in
   `model_config.py`. It picks each caller's pinned table by the job's name.
   - `serve` computes Enrich's recipients once at start, from the same load that resolves the keys and egress, and a
     description uses the stored recipient with that load's key for its provider.
   - The graph and the probes use the wrapper `harness_route(environ, name)`, beside `extract_graph_job`, which loads
     the file once per call. The graph calls it once per command.
   - So the file is still read once at each start, a changed file takes effect only at the next start, and one
     provider's key never meets another load's address (a point of the pre-commit review). The model is DeepSeek V4.1 Flash, the provider is `cloud` and not a proxy, and the job has one `use`
   entry. Then one of two branches holds:
   - **pinned:** exactly today's route, on `https://openrouter.ai/api/v1`, with none of the three fields declared and
     the name's pinned table. The brokers send OpenRouter's table with `only` and `max_price` and judge the upstream
     claim.
   - **declared:** an `https` provider that is not OpenRouter's host, with its own `settled_cost` and no `request`.
     No upstream table is sent and no claim is judged.

   Anything in between is `route_refused`. So an OpenRouter route cannot lose its pin by omission, and today's table
   cannot be pointed at another host.
4. **Settlement.**
   - **The figure.** A request's spend is the provider's declared `settled_cost`, from the last `usage` of its answer
     (Go: `usage.opencode.list_cost`).
     - A client never falls back to `usage.cost` on a provider that declares another field.
     - A declared figure of 0 on an answer that produced output tokens is unknown, not free.
   - **An unknown figure is charged** what a missing cost is charged today: the brokers' ceiling formula, the graph's
     reservation, the answer's per-answer cap.
   - **No charge, without the upstream pin:**
     - a request answered with a status other than 200 before any body settles at 0 (the answer already books 0 for
       a non-2xx);
     - a request refused by a latch is refused before its reservation.

     On OpenRouter both settle as today.
   - **What binds on that figure:** the USD 0.50 per description, the graph's pass share and note cap, the day's
     ceiling, and the answer's two caps. So they keep bounding the same amount of work as on OpenRouter.
   - **The allowance drawn** is logged beside the figure.
   - **Reservations** stay at the brokers' ceiling price (input USD 0.30, output USD 1.20 per million).
     `listed_prices` cannot be declared for a provider with no upstream table. A figure above its reservation is
     logged `reservation_short`, as today.
5. **Sessions.** One random UUID per unit, never derived from content:
   - per Harness pass: one Harness conversation, today's `session_id`;
   - per item's conversion for `read_pages`;
   - per note run for the graph's chat route;
   - per answer for search.
6. **Refusals.**
   - **OpenRouter keeps today's handling.** Its 403 is the Enrich broker's `502 upstream`, retried by the Harness, and
     the graph broker's unlatched 403.
   - **Without the upstream pin**, these are read in order:
     - **A 403** is permanent for the unit. Enrich fails the description `model_refused` (log
       `harness_provider_refused`); the graph keeps its `provider_refused`.
     - **A short 429** has a `Retry-After` of 1 to 60 s. It is temporary and left to the caller's retry. The graph's
       direct route waits that long, up to 60 s, on an allowance provider.
     - **An exhaustion signal** is an allowance provider's 429 with a `Retry-After` above 60 s, or with an error
       code known to mean no credit (`insufficient_quota`, `billing_hard_limit_reached`, `credit_balance_exhausted`).
       Each request that meets it is retried once after 30 s, and only that request's own retry failing with
       another signal latches, under a lock, so requests signalled at the same moment never latch each other. The
       latch is checked before each send and after the wait, and a request it stops settles at 0 (a point of the
       pre-commit review). The first signal is logged under its own reason, `provider_allowance_signal`, which never
       decides how an attempt ends, so a resend that succeeds leaves the attempt as it was. Once latched, Enrich
       fails the description
       `model_allowance` (log `harness_provider_allowance`); the graph ends the command, an extraction's line
       naming `allowance_exhausted` in its `reason` and an apply's in its `stopped`.
     - **Any other 429** is a rate limit, never latched.
   - **Pages** stay unread `model_refused` for any refusal, as today.
   - **Search's answer** keeps its kinds (`unauthorized`, `rate_limited`): it is one call, and a refused one books 0.
   - **`cause`.** The error body's `code` or `type` is logged as a bounded code in the relays' common form. The first
     real exhaustion therefore shows its shape, and Go's own code then joins the known codes.
   - **The owner's words** for an exhausted allowance are "the subscription's allowance for this period is used up;
     it resets later", in place of "no credit".
7. **Reasoning.** The brokers keep sending `thinking: {"type": "disabled"}`, which Go's Messages root honours.
   Measured 2026-12-12: one text block with 0 reasoning tokens; without the field, all 60 of 60 output tokens went to
   reasoning and no text came back.

   The chat jobs bound reasoning by their `request` keys in the models file. On Go:
   - `extract_graph` and `answer` carry `reasoning_effort = "none"`, mirroring OpenRouter's reasoning off. The live
     check of the same day found `"low"` spending all 8,192 output tokens of a 2.8 KB note's extraction on reasoning
     (`finish=length`), and `"none"` measured 0 reasoning tokens with `finish=stop`.
   - `read_pages` keeps `"low"`: an invented picture was read correctly with 217 reasoning tokens under `max_tokens`
     400, and it sends no output bound.
8. **What a note records.** A note keeps `deepseek/deepseek-v4.1-flash` as the model that wrote it, so no note bytes
   change. The log names the provider.
9. **The graph's run fingerprint** names an accepted broker digest, as amendment (i) did for the image.
   - A broker change that alters only the transport keeps it, so moving to Go reads no note again. A provider move
     reads no note again (the orchestrator's word, 2026-12-12); a later wish otherwise is one constant.
   - A test pins the digest of the body the broker sends for a fixed request. So a later change of what the model is
     sent cannot pass under the accepted digest unnoticed.
10. **The owner's layer** needs, in his own models file kept outside the repository:
    - **Two providers:** Go's chat root for `read_pages`, `extract_graph` and `answer`, and Go's Messages root for the
      Harness jobs.
    - **The key** by file reference: `/path/to/opencode.env`, var `OPENCODE_API_KEY`, mode 600.
    - **Three egress rules**, each naming `owner`, the model, and `recorded` naming the product's decision 392 of
      2026-12-12:
      - Messages: `text`, `transcripts`;
      - chat: `pages`, `text`, `transcripts`; `transcripts` because the graph reads a speech note as transcripts;
      - chat: `text`, `transcripts`, `queries`: search's answer rule.

    That decision names the jobs that move:
    - Harness Enrich;
    - object extraction;
    - pictures and scanned pages;
    - search's answer with its query.

    It is his consent for his natural-layer text, transcripts included, his pictures and page images, and his search
    queries to go to OpenCode Go for them. Search's `embed` and `rerank` stay on OpenRouter.

## Consequences

- A provider move for these jobs is a models-file change, and so is the move back. A third provider with the same
  wire needs no code.
- The brokers are no longer pinned to one host in code. Their recipient is still fixed per attempt and set only by
  the host from the owner's models file, guarded by an egress rule and the Flash model pin, and the worker cannot
  change it. The pinned branch is still exactly OpenRouter's URL, and the dead broker modes that named it are
  removed.
- A cap now means "this much work at list price", not "this much money": under Go the money is the subscription.
  Go's own 5-hour, weekly and monthly limits are what the allowance refusal reports.
- An exhausted allowance fails every description that starts before the window resets, after one resend and at no
  charge, as the day's ceiling does today. Such items are redone with `again`. Holding the queue until the reset is
  not built.
- Go's exhaustion answer is not measured. If it carries neither a long `Retry-After` nor a known code, it is read as
  a rate limit: work fails as `harness_upstream` or `rate_limited`, at no charge and without the allowance words,
  until `cause` shows the code and it is added.
- The whole Flash workload depends on one subscription whose terms are written for coding agents. If Go refuses the
  traffic, every one of the five clients refuses at once. The way back to OpenRouter is the mitigation, and its
  criterion is kept.
- Zero retention through Go is promised month by month. The owner's consent in his file names it; a lapse is his to
  notice.
- Maintainability: five clients read one declaration instead of each knowing a host, and the host-specific facts live
  in the owner's file and the example. The cost is three optional provider fields, one protocol value, one route
  function and a recipient argument to keep in the two brokers.
