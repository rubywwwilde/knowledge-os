# Acceptance

After a feature or fix, the independent Verifier uses the actual product
as a user. The scenario, answers, correlated logs, independently read state
and change must agree with the requirements. Use real model requests when
LLM behaviour matters. An isolated environment with synthetic user data
is suitable if the real entry point and relevant behaviour stay intact.
Mocks establish only the substitute's behaviour. Author tests and automated
regressions alone cannot establish acceptance.

For documents, read the work and run its named commands. Where there is no
specification, use the task criteria in its place.

## The agent interface

Give agents the same authorised work as people in every software product,
including CLIs, libraries and products without AI. Build Model Context
Protocol (MCP) access from the first capability, use it in development and
verification and ship it for ordinary use. The server can run locally.
Internal components need no separate server.

- **Backend.** Provide MCP alongside native access. An API, CLI or library
  alone is insufficient. Projects cannot waive this requirement.
- **Frontend.** Expose workflows and client state through embedded MCP or a
  bridge to the actual client. For example, let an agent inspect and edit
  an unsaved draft in the chosen session. One endpoint can serve both layers
  if it covers both. Pixels, clicks, DOM manipulation and generic browser
  control cannot substitute for product access.
- **Tools.** Make actions, purposes and input schemas discoverable. Support
  operations on product objects with structured results, identifiers and
  actionable errors. Share domain operations and business logic with native
  interfaces, including authorisation, data and session scope, validation
  and required confirmations. Disable verification-only tools outside
  development and test.

## The pass

1. **Scenario.** Read the specification and task criteria. Before inspecting
   the change, write or reference a human-readable user scenario for each
   criterion. Include ordinary inputs and actions, expected answers, trace
   and state. Cite existing expectations by criterion.
2. **Run.** From a known authorised state, discover and call ordinary product
   tools with a real MCP client. Exercise changed workflows on the running
   product, including relevant failures, refusals and confirmations. Exercise
   each affected native interface separately, including the actual UI for
   human workflows.
3. **Check effects.** For each path, read the [log](07-ldd.md) yourself and
   match events to the call and answer by identifier. Independently inspect
   affected state where it lives, including client state and expected
   non-changes, by means the change did not add. Startup or observation
   helpers must never supply answers or decide acceptance.
   When the claim depends on who chose an action, distinguish the
   decision from its execution and the observed effect. If a fixture
   chose the branch, limit the verdict to what the run established.
   Preserve observations including failures before a rerun or rebuild
   can overwrite them.
4. **Review the change.** Compare the change with the specification. Check
   scope, the accuracy of `Deviations:`, the map and `AGENTS.md`, and removal
   of debugging aids.
5. **Verdict.** Record acceptance or rejection in “Evidence”. Tick a criterion
   only after its scenario passes and the evidence is recorded.

The environment chooses tools and rerun scope. After changes, the Verifier
reruns failed scenarios and all affected paths and regressions, including
operations sharing changed logic. Rerun every path where impact cannot be
ruled out, up to the full pass. Reuse proof only while relevant behaviour
and conditions remain unchanged.

Mark unobserved user benefit unknown in the existing record. This blocks
technical closure only when a criterion or commitment requires proof now.
Keep later obligations visible in the [project records](02-artifacts.md).

Use existing owner grants and budgets without asking again. Never mock or
delay a real run just to save calls. Missing access, authority or budget
leaves behaviour unverified. These rules grant no spending, production access
or external effects.

## What the pass is bounded by

- **Scope.** Cover the specification's criteria and rules and this chapter's
  interface requirements. Record other omitted cases as findings. Exhaustive
  defect hunting is outside the pass.
- **Trust.** Follow “Trust” in `AGENTS.md`, which identifies trusted parties,
  resources and external inputs. By default trust the running account and
  anything it can already write. Treat entry-point input as untrusted.
  Exclude deliberate abuse by trusted parties from scenarios and findings.
  Include accidents within trust such as a moved folder, an interrupted
  write or a file in place of a folder.
- **Rejection.** Missing live proof on an affected path blocks acceptance.
  Reject interface violations even when omitted from the specification or
  task. Also reject unmet criteria, broken specification rules, data loss
  or damage and silent failures. Number other findings in “Evidence”.
  These alone do not block acceptance.

## What stays behind

- **Task Evidence.** Give the revision checked (base for uncommitted work),
  findings and verdict. For each criterion and interface include actions,
  results, scenarios and defects or link to their exact repository location.
  Record shared conditions once. State material uncertainties and when
  and how to recheck.
- **Scenarios.** Record what happened even when it matched expectations.
  Keep MCP discovery, calls, answers, correlated events and independent
  state checks. Tie exact distinguishing inputs and observed effects,
  including material write counts, to each individual call. Use de-identified
  inputs. Never record [secrets](05-owner.md#secrets). For sensitive values,
  reproduce safely or state what cannot be shown.
  Revise expectations only for changed requirements, preserving original
  criteria and reasons. Automate only useful regressions. Acceptance needs
  no agent-free runner.
- **Defects.** Give the broken criterion or rule, starting state, exact calls,
  expected and observed results and first failure or missing event.

## What a person has to see

For checks requiring a person, such as screen appearance and feel, a real
device or an action involving money or other people's accounts, the Verifier
prepares the scenario and the [owner runs it](03-workflows.md#acceptance-by-the-owner).
