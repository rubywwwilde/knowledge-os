// What is wrong with the vector index, in words, for the codes that need no action in the app (SPEC-327 B4).
export const vectorWords: Readonly<Record<string, string>> = {
  model_unreadable: "the search model's folder cannot be read; put it back where the settings name it and the app goes on by itself",
  model_load_failed: "the search model did not load; the app tries again by itself"
}

// What to change, in words, for a failure that is the owner's (SPEC-324, Amendment 1, C3). One table, by the check of a group when it has
// one, else by its reason. A code of the owner's class with no words here is a defect: `operationsWords.test.ts` walks the class.
export const toChange: Readonly<Record<string, string>> = {
  // the container runtime and the image
  image_missing: "Install the Harness container image, then press Retry now (see the install guide).",
  harness_image_missing: "Install the Harness container image, then press Retry now (see the install guide).",
  image_mismatch: "The container image is not the pinned one: install the pinned image again.",
  docker_missing: "Install the container runtime the Harness needs, or start it.",
  context_not_local: "Point the container runtime at this computer's own context.",
  // nothing to change: why a local reread was refused (`noPressHelps`)
  page_model_text_would_be_lost: "Not enriched: rereading the file locally would lose the text a page model read from its pictures or pages. The note is unchanged.",
  text_would_be_lost: "Not enriched: rereading the file locally would leave out some of its text. The note is unchanged.",
  // the models file
  model_not_configured: "Set up the description model in Models.",
  invalid_model_config: "The models file has an error: open Models and correct what it names.",
  model_config_check_failed: "The models file could not be checked: open Models and save it again.",
  profile_missing: "Set up the Harness profile in Models.",
  profile_refused: "This model is not allowed for this instance: choose another in Models.",
  cloud_forbidden: "This server allows only models on this computer: choose a local model for the job in Models.",
  route_refused: "The route this job names is refused: choose another route in Models.",
  harness_route_refused: "The Harness job does not name the model and providers its route allows: correct it in Models.",
  job_without_egress: "Add a rule in Models that lets this material go to the job's model, or use a local model.",
  egress_not_allowed: "Allow this material to go to that model in Models, or use a local model.",
  source_refused: "The model refuses this source: use another model for it in Models.",
  source_not_authorized: "This source may not go to a model: give the consent for it, or use a local model.",
  speech_text_not_authorized: "The text of this recording may not go to a model without your consent: give it, or use a local model.",
  speech_disabled: "Speech recognition is turned off: turn it on in the settings.",
  harness_material_refused: "This material may not go to the Harness: allow it in Models, or use a local model.",
  scheduled_local_required: "A scheduled update runs only on a local model: set one in Models, or press the button yourself.",
  provider_refused: "The provider refuses this job: choose another provider in Models.",
  harness_provider_refused: "The provider refuses this Harness job: choose another provider in Models.",
  off: "This job is turned off in Models: turn it on to run it.",
  // keys
  key_missing: "The work waits for the model's key: Models says where it is expected and what to do. It then goes on by itself; a graph run and the pictures of files already described wait for Retry now.",
  key_file_unsafe: "The key's file is not used: it must be an ordinary file, not a link, that belongs to you and that only you can read (chmod 600). Models names the file.",
  key_not_referenced: "The models file names no key for this job's model: name where the key is kept in Models.",
  key_by_variable: "Set the key variable the models file names.",
  harness_key_refused: "The provider refused the Harness job's key. Models says where it is kept and what to do after you replace it. Then press Retry now.",
  model_key_refused: "The provider refused the model's key. Models says where it is kept and what to do after you replace it. Then press Retry now.",
  // limits and credit
  pilot_cap_unset: "Set the spend cap for this instance in Models, then press Retry now.",
  description_cap: "The description cap for this run is reached: raise it in Models, or run again later.",
  model_budget: "The model's budget for this run is used up. If it is the spending limit, raise the limit set for this workspace (MEMORY_OS_DSH_PILOT_CAP_USD in its settings) and restart the server; otherwise run again later.",
  harness_budget: "The spending limit was reached: raise the limit set for this workspace (MEMORY_OS_DSH_PILOT_CAP_USD in its settings) and restart the server, or press Retry now when it has room again (under the owner profile, from the next day, UTC).",
  deadline: "The run reached its time limit: run it again, or raise the limit in Models.",
  quota_exhausted: "The model's account has no credit: add credit with the provider, then press Retry now.",
  allowance_exhausted: "The subscription's allowance for this period is used up: wait for it to reset, then press Retry now.",
  model_allowance: "The model's allowance is used up: wait for it to reset, or choose another model in Models.",
  harness_provider_allowance: "The provider's allowance is used up: wait for it to reset, or choose another provider in Models.",
  model_refused: "The model refused this material: choose another model for it in Models.",
  harness_attestation: "The Harness job's attestation does not match: correct the job in Models.",
  harness_attempt_requests: "The Harness reached its limit of requests for one attempt: raise it in Models, or run again.",
  harness_request_limit: "The Harness reached its limit of requests: raise it in Models, or run again.",
  harness_progress_limit: "The Harness reached its limit of steps: raise it in Models, or run again.",
  harness_no_progress: "The Harness made no progress: run again, or choose another model in Models.",
  harness_repeat: "The Harness repeated the same steps: run again, or choose another model in Models.",
  // tools and settings
  pandoc_not_configured: "Set the path of Pandoc in the settings.",
  pandoc_unavailable: "Pandoc cannot be started: install it, or correct its path in the settings.",
  media_not_configured: "Set up the speech weights in the settings.",
  media_dependency_unavailable: "A tool for recordings is missing: install what the settings name.",
  media_not_allowed: "Recordings are not allowed here: allow them in the settings.",
  // the instance
  environment_sync_failed: "The settings could not be written to the instance: check its folder and run again.",
  migration_failed: "The instance could not be brought to this version: restore the copy made before the update.",
  unsupported_schema: "The instance is from a newer version: update the app.",
  instance_in_use: "Another process is using the instance: close it, then press Retry now.",
  overlapping_storage: "The instance's folders overlap: change them in the settings.",
  worker_binding: "The installed worker, matching policy and store do not match: restore them, then press Resume service."
}

// The checks of a group that would end the same way after a press. A retry names a stage and a reason, not the check: the press would
// start only the other files of that reason, which have a group and a button of their own.
export const noPressHelps: ReadonlySet<string> = new Set(["page_model_text_would_be_lost", "text_would_be_lost"])

/** What a press does and costs, said beside the button of the group with this reason (SPEC-339). The MCP tool `retry_group` asks the same. */
export const beforePress: Readonly<Record<string, string>> = {
  pages_unread: "Retry now takes at most 500 files a press, reads up to 16 pictures of each and describes the file again. A cloud model bills for both; " +
    "no figure is known before. A PDF, web page or e-book with more pictures, or any file with one the model could not read, stays here, and every press reads and bills its first 16 again. " +
    "What a cloud model reads or describes counts toward the spending limit, when one is set; a picture of a cloud model whose cost nobody names counts as USD 0.02. A model on this computer costs nothing."
}

/** What could not be read, one sentence for each part (SPEC-324, C3). One table: a part with no sentence is a defect, and the shape check
 * below refuses an answer that names one. */
export const unreadWords: Readonly<Record<string, string>> = {
  search: "The state of search could not be read.",
  pipeline_groups: "The groups of the pipeline could not be read: failed or waiting files may be missing here.",
  update: "What the updater recorded could not be read in full.",
  files: "The list of files could not be read to its end."
}

/** The update's words on the page's first line: not known only when the journal could not be read; no journal is "none yet", also when the
 * status file beside it is damaged (that one is said by its own `unread` sentence). */
export const updateWords = (update: { readonly known: boolean; readonly state: string | null; readonly journalUnreadable?: boolean }, say: (code: string | null) => string): string =>
  !update.known ? "not set up" : update.journalUnreadable === true ? "not known" : say(update.state) || "none yet"

/** The sentence for each entry of `unread`, in order. */
export const unreadLines = (unread: ReadonlyArray<{ readonly part: string }>): ReadonlyArray<string> =>
  unread.flatMap((entry) => unreadWords[entry.part] === undefined ? [] : [unreadWords[entry.part]!])

/** A tolerant reading of `GET /operations/status`: the parts the panel draws must have the shape it draws from, or the panel says
 * "unavailable for this read" and does not show an empty or broken one (SPEC-324, Amendment 1, C3). `count` is a number or `null` (not
 * known) and `unread` must be there: an answer without it cannot be told from one where everything was read. */
export const operationsShapeOk = (value: unknown): boolean => {
  const record = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x)
  if (!record(value) || !Array.isArray(value["groups"]) || !record(value["services"])) return false
  const groups = value["groups"].every((g) => record(g) && typeof g["stage"] === "string" && typeof g["state"] === "string" &&
    typeof g["reason"] === "string" && (typeof g["count"] === "number" || g["count"] === null) && typeof g["class"] === "string")
  const services = Object.values(value["services"]).every((s) => record(s) && typeof s["stopped"] === "boolean")
  const dependencies = value["dependencies"] === undefined || (Array.isArray(value["dependencies"]) &&
    value["dependencies"].every((d) => record(d) && typeof d["dependency"] === "string" && typeof d["state"] === "string"))
  const unread = Array.isArray(value["unread"]) && value["unread"].every((entry) =>
    record(entry) && typeof entry["part"] === "string" && unreadWords[entry["part"]] !== undefined && typeof entry["reason"] === "string")
  return groups && services && dependencies && unread
}

export const unavailableForThisRead = "Operations unavailable for this read."
export const couldNotBeRead = "Operations could not be read."

/** What a read of `/operations/status` gives the panel: the status to draw, or the sentence to show in its place. */
export const readOperationsAnswer = (status: number | undefined, body: unknown): { readonly ops?: unknown; readonly problem?: string } =>
  status === undefined || status !== 200 ? { problem: couldNotBeRead }
    : operationsShapeOk(body) ? { ops: body } : { problem: unavailableForThisRead }

/** The answer to a press, in words, kept until the next press. A list that could not be read says so after what was started. */
export const pressAnswer = (
  ok: boolean,
  answer: { outcome?: string; units?: number | null; refused?: number; reason?: string; unread?: ReadonlyArray<{ readonly part: string }> },
  say: (code: string) => string
): string => {
  if (!ok) return `Refused \u00b7 ${say(answer.reason ?? "unknown")}`
  if (answer.outcome === "stopped") return "Stopped. What was renewed stays renewed, and the other files stay offered."
  const left = answer.refused ?? 0
  const sentences = [
    ...(left === 0 ? [] : [`${left} file(s) were not started: a model or its key is not there or cannot be used now (Models says which), the spending limit is reached, or one press takes no more.`]),
    ...unreadLines(answer.unread ?? [])
  ].join(" ")
  const nothing = answer.outcome === "not_read" || answer.outcome === "nothing_to_retry" && left > 0
  const first = nothing ? "Nothing was started." : `${say(answer.outcome ?? "done")} \u00b7 ${answer.units ?? 0} unit(s)`
  return sentences === "" ? first : `${first}${nothing ? " " : " \u00b7 "}${sentences}`
}
