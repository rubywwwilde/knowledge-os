# SPEC-109 AC-3 and AC-6: a refused key, and a hard kill (live check on the stand)

Checked 2026-12-14 by an independent Verifier on the stand of the line `pipeline-defects`, Harness profile on, Docling on,
persona Dauren Alzhanov. `<stand>` is the stand folder, `<check>` the check folder.

## AC-3 · A wrong key

What was run: stopped the stand; installed the models file whose Harness jobs carry a wrong key of the same form as
`<stand>/models.toml`; started it; placed one invented text file (389 bytes) in the watched folder; read the web app's file
list, `GET /notes/sha256:<digest>` and the log from the line of the start. Then restored the good models file.

Results:

- Log: `HARNESS_PASS_STARTED` 1, `HARNESS_MODEL_REQUEST` 1, `HARNESS_MODEL_REFUSED reason=key_refused permanent=true
  status=401 cause=authentication_error settled_usd=0.000000`, `HARNESS_MODEL_OUTCOME status=401 cost_usd=0.000000
  request=1`, `HARNESS_PASS_ENDED outcome=no_output`, `HARNESS_NOT_PUBLISHED reason=model_key_refused
  harness_reason=harness_key_refused`. One request, one pass (not 18 requests, not three passes).
- Note: `processing` = `state ready_base`, `why model_key_refused`, `final true`.
- Web app (file list): the row says "Not enriched"; its tooltip says "Enrichment failed (the model provider did not
  accept the key). The note without enrichment is shown."
- Key: the whole wrong value, and its first 4, 6 and 8 characters, occur in no log line (checked by script, nothing
  printed).
- Result: passed. Remark: the visible word of the row is "Not enriched"; the cause is in the tooltip.

## AC-6 · A hard kill

What was run: good models file, a text file of 4,340 words placed; when the log showed `HARNESS_PASS_STARTED` and
`docker ps` showed the broker and worker containers (4 s later), `kill -9` of the stand's node server, its `uv` process and
its `memory-os serve` process (three PIDs, all started by the stand). Then `docker ps -a` and `docker volume ls` with the
filter `label=knowledge-os.harness.instance`, every 3 s; then the stand started again with the preview tool.

Results (times of the host clock, kill at 19:34:41):

| Time | Containers with the label | Volumes with the label |
|---|---|---|
| before kill | worker, broker (running 9 s) | `-input`, `-socket` |
| +3 s | worker only | 2 |
| +19 s | none | 2 |
| after the next start | none of the killed call | the 2 volumes of the killed call removed |

- The broker container went within 3 s of the kill (limit 30 s). The worker container ended about 19 s after the kill,
  well before `MAX_ATTEMPT_SECONDS` + 6 s.
- The two volumes of the killed call (start label `1e3d9a55...`) stayed until the next start.
- Next start: `HARNESS_LEFTOVERS_SWEPT containers=0 volumes=2 failed=0 reason=-` (importance 8), one line, logged
  within a second of the start; afterwards the only containers and volumes with the label belong to the new start's call
  (a different start label, `efc4d1c9...`); the killed call's names are gone.
- The file was described on the new start: two `HARNESS_PASS_STARTED`, note `enriched_by: deepseek/deepseek-v4.1-flash`,
  state ready; after that no container or volume with the label was left.
- The earlier starts without the profile (earlier readers) logged no sweep, as the spec says; the starts with the profile
  logged `HARNESS_LEFTOVERS_SWEPT containers=0 volumes=0 failed=0 reason=-`.
- Result: passed.

Not checked: whether the broker went because of C1 (stdin) rather than another cause: no test of the broker alone was
run; the worker ended earlier than its own clock because it lost the broker.
