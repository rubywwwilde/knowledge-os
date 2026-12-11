// The invented graph (SPEC-098, "The invented graph"): a pure, deterministic description of a Lake
// the graph module could have written, around the synthetic persona Dauren Alzhanov (Даурен
// Альжанов). All other names come from invented syllable lists. It holds no material of the owner
// or of the customer. No module that the app's pages import imports this file: only the tests, the
// seeding script and the speed check do.
//
// A world is a list of stages; the operations of one stage don't depend on each other, so a writer
// may run them in parallel, and a stage waits for the one before. Things are named by keys: types
// `t:`, properties `p:` (the partner of `p:x` is `p:x~`), objects `o:`.

import { mulberry32 } from "./prng.ts"

export type Kind = "objects" | "numbers" | "dates" | "texts"

export type Ref = string

export type WorldValue =
  | { readonly ref: Ref }
  | { readonly date: string }
  | { readonly number: string }
  | { readonly text: string }

export type WorldOp =
  | { readonly op: "type"; readonly key: Ref; readonly name: string; readonly parent: Ref | null }
  | {
    readonly op: "property"
    readonly key: Ref
    readonly name: string
    readonly holder: Ref
    readonly kind: Kind
    readonly expected: Ref | null
  }
  | { readonly op: "object"; readonly key: Ref; readonly name: string; readonly type: Ref }
  | { readonly op: "value"; readonly holder: Ref; readonly property: Ref; readonly value: WorldValue }

export interface AssertionMeta {
  readonly key: Ref
  readonly subject: Ref
  // The link or value class, or "type: <name>" for a membership.
  readonly what: string
  readonly value: string
  readonly validFrom: string | null
  readonly validTo: string | null
  readonly status: "current" | "superseded" | "contradicted" | "withdrawn"
}

export interface Expected {
  readonly candidatesByType: Readonly<Record<string, number>>
  // Relation-backed edges by link name.
  readonly relationEdgesByLink: Readonly<Record<string, number>>
  readonly assertionOnlyEdges: { readonly contradicted: number; readonly ended: number }
  readonly datedNodes: number
  // Relation-backed edges with at least one non-withdrawn assertion.
  readonly datedEdges: number
  readonly assertions: number
  readonly texts: number
}

export interface Planted {
  readonly dauren: Ref
  readonly contradictedStateTask: Ref
  readonly contradictedDueTask: Ref
  readonly contradictedMeeting: Ref
  readonly endedMember: Ref
  readonly futurePerson: Ref
  readonly membershipPerson: Ref
  readonly withdrawnPerson: Ref
  readonly openClosedPerson: Ref
  readonly openClosedOrg: Ref
}

export interface World {
  readonly nodes: number
  readonly seed: number
  readonly stages: ReadonlyArray<ReadonlyArray<WorldOp>>
  readonly assertions: ReadonlyArray<AssertionMeta>
  readonly planted: Planted
  readonly expected: Expected
  // The names of the objects, by key.
  readonly names: ReadonlyMap<Ref, string>
}

// The types, the link classes and the value classes follow SPEC-070 and the registry.
export const LINKS = ["Member of", "Participant of", "Part of", "Assigned to"] as const
const SYSTEM_VOCAB = ["State", "Assertion status", "Time kind", "Date precision", "Reference rule"] as const

const LATIN = ["ba", "be", "da", "do", "ga", "ka", "ke", "la", "me", "mi", "na", "no", "ra", "re", "sa", "se", "ta", "te", "ve", "zu"]
const CYRILLIC = ["ба", "бе", "да", "до", "га", "ка", "ке", "ла", "ме", "ми", "на", "но", "ра", "ре", "са", "се", "та", "те", "ве", "зу"]
const TASK_WORDS = ["Review", "Draft", "Check", "Prepare", "Send", "Plan", "Update", "Close"]
const TASK_OBJECTS = ["budget", "report", "schedule", "contract", "roster", "forecast", "summary", "outline"]

const STATES = ["open", "in progress", "active", "paused", "done", "cancelled"]
const STATUSES = ["current", "superseded", "contradicted", "withdrawn"]
const TIME_KINDS = ["starts", "ends", "holds at", "starts and ends"]
const PRECISIONS = ["day", "month", "year"]
const RULES = ["document date", "recording date"]

const pad = (n: number) => String(n).padStart(2, "0")
const day = (month: number, d: number) => `2026-${pad(month)}-${pad(d)}`

export const inventedWorld = ({ nodes, seed }: { readonly nodes: number; readonly seed: number }): World => {
  const random = mulberry32(seed)
  const int = (n: number) => Math.floor(random() * n)
  const pick = <A>(list: ReadonlyArray<A>): A => list[int(list.length)]!
  const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
  const syllables = (count: number, cyrillic: boolean) =>
    Array.from({ length: count }, () => pick(cyrillic ? CYRILLIC : LATIN)).join("")
  const randomDay = () => day(1 + int(12), 1 + int(28))

  // Shares: Person 40%, Organization 3%, Project 4%, Task 35%, Meeting 18%.
  const people = Math.max(10, Math.round(nodes * 0.4))
  const orgs = Math.max(3, Math.round(nodes * 0.03))
  const projects = Math.max(3, Math.round(nodes * 0.04))
  const meetings = Math.max(4, Math.round(nodes * 0.18))
  const tasks = Math.max(8, nodes - people - orgs - projects - meetings)

  const stages: Array<Array<WorldOp>> = []
  const stage = (): Array<WorldOp> => {
    const ops: Array<WorldOp> = []
    stages.push(ops)
    return ops
  }
  const names = new Map<Ref, string>()

  // Types: each stage's types come after their parents.
  const typeOps = stage()
  const typeDef = (key: Ref, name: string, parent: Ref | null) => typeOps.push({ op: "type", key, name, parent })
  typeDef("t:person", "Person", null)
  typeDef("t:org", "Organization", null)
  typeDef("t:work", "Work", null)
  typeDef("t:assertion", "Assertion", null)
  for (const name of SYSTEM_VOCAB) typeDef(`t:${name}`, name, null)
  typeDef("t:marker", "kos-graph test lake", null)
  const subtypeOps = stage()
  for (const [key, name] of [["t:project", "Project"], ["t:task", "Task"], ["t:meeting", "Meeting"], ["t:systemwork", "System work"]] as const) {
    subtypeOps.push({ op: "type", key, name, parent: "t:work" })
  }

  // Properties, each on its holder type. The partner of `p:x` is `p:x~`.
  const propOps = stage()
  const prop = (key: Ref, name: string, holder: Ref, kind: Kind, expected: Ref | null = null) =>
    propOps.push({ op: "property", key, name, holder, kind, expected })
  prop("p:member", "Member of", "t:person", "objects", "t:org")
  prop("p:participant", "Participant of", "t:person", "objects", "t:work")
  prop("p:partof", "Part of", "t:work", "objects", "t:project")
  prop("p:assigned", "Assigned to", "t:task", "objects", "t:person")
  prop("p:state", "State", "t:task", "objects", "t:State")
  prop("p:due", "Due date", "t:task", "dates")
  prop("p:role", "Role", "t:person", "texts")
  prop("p:date", "Date", "t:meeting", "dates")
  prop("p:level", "Level", "t:person", "numbers")
  prop("p:joined", "Joined", "t:person", "dates")
  const afields: Array<[string, string, Kind, Ref | null]> = [
    ["subject", "Subject", "objects", null],
    ["relation", "Relation", "objects", null],
    ["object", "Object", "objects", null],
    ["number", "Number", "numbers", null],
    ["date", "Date", "dates", null],
    ["text", "Text", "texts", null],
    ["from", "Valid from", "dates", null],
    ["to", "Valid to", "dates", null],
    ["kind", "Time kind", "objects", "t:Time kind"],
    ["precision", "Precision", "objects", "t:Date precision"],
    ["written", "Date as written", "texts", null],
    ["refdate", "Reference date", "dates", null],
    ["rule", "Reference rule", "objects", "t:Reference rule"],
    ["source", "Source", "texts", null],
    ["quote", "Quote", "texts", null],
    ["run", "Run", "texts", null],
    ["recorded", "Recorded on", "dates", null],
    ["key", "Assertion key", "texts", null],
    ["status", "Assertion status", "objects", "t:Assertion status"]
  ]
  for (const [key, name, kind, expected] of afields) prop(`p:a.${key}`, name, "t:assertion", kind, expected)

  // Objects.
  const objectOps = stage()
  const object = (key: Ref, name: string, type: Ref) => {
    names.set(key, name)
    objectOps.push({ op: "object", key, name, type })
  }
  const personKeys: Array<Ref> = []
  const orgKeys: Array<Ref> = []
  const projectKeys: Array<Ref> = []
  const taskKeys: Array<Ref> = []
  const meetingKeys: Array<Ref> = []
  for (let i = 0; i < people; i++) {
    const key = `o:person${i}`
    personKeys.push(key)
    if (i === 0) object(key, "Dauren Alzhanov", "t:person")
    else if (i === 1) object(key, "Даурен Альжанов", "t:person")
    else {
      const cyrillic = random() < 0.3
      object(key, `${cap(syllables(2 + int(2), cyrillic))} ${cap(syllables(3, cyrillic))}${cyrillic ? "ов" : "ov"}`, "t:person")
    }
  }
  for (let i = 0; i < orgs; i++) {
    orgKeys.push(`o:org${i}`)
    object(`o:org${i}`, `${cap(syllables(3, false))} ${pick(["Group", "Works", "Union"])}`, "t:org")
  }
  for (let i = 0; i < projects; i++) {
    projectKeys.push(`o:project${i}`)
    object(`o:project${i}`, `Project ${cap(syllables(3, false))}`, "t:project")
  }
  for (let i = 0; i < tasks; i++) {
    taskKeys.push(`o:task${i}`)
    object(`o:task${i}`, `${pick(TASK_WORDS)} ${pick(TASK_OBJECTS)} ${i}`, "t:task")
  }
  for (let i = 0; i < meetings; i++) {
    meetingKeys.push(`o:meeting${i}`)
    object(`o:meeting${i}`, `Meeting ${i} ${cap(syllables(2, false))}`, "t:meeting")
  }
  // The vocabularies' members, and the marker of the test Lake.
  const members: Record<string, Array<Ref>> = {}
  const memberList = (type: string, list: ReadonlyArray<string>) => {
    members[type] = list.map((name, i) => {
      const key = `o:${type}.${i}`
      object(key, name, `t:${type}`)
      return key
    })
  }
  memberList("State", STATES)
  memberList("Assertion status", STATUSES)
  memberList("Time kind", TIME_KINDS)
  memberList("Date precision", PRECISIONS)
  memberList("Reference rule", RULES)
  object("o:marker", "test-lake:00000000-0000-4000-8000-000000000098", "t:marker")

  // Values and links, with one Assertion each.
  const valueOps = stage()
  const assertions: Array<AssertionMeta> = []
  const assertionOps = new Array<WorldOp>()
  let assertionCount = 0
  let textCount = 0
  const relationEdges: Record<string, number> = {}
  let datedEdges = 0
  const pendingAssertions: Array<{
    readonly meta: AssertionMeta
    readonly subject: Ref
    readonly relation: Ref
    readonly object: Ref | null
    readonly value: WorldValue | null
    readonly status: number
    readonly kind: number
  }> = []
  const assertion = (
    subject: Ref,
    relation: Ref,
    what: string,
    object: Ref | null,
    value: WorldValue | null,
    shown: string,
    status: AssertionMeta["status"],
    validFrom: string | null,
    validTo: string | null,
    kind = 2
  ) => {
    const key = `o:assertion${assertionCount++}`
    pendingAssertions.push({
      meta: { key, subject, what, value: shown, validFrom, validTo, status },
      subject,
      relation,
      object,
      value,
      status: STATUSES.indexOf(status),
      kind
    })
    assertions.push({ key, subject, what, value: shown, validFrom, validTo, status })
  }
  const link = (holder: Ref, property: Ref, linkName: string, target: Ref, validFrom: string | null, validTo: string | null) => {
    valueOps.push({ op: "value", holder, property, value: { ref: target } })
    relationEdges[linkName] = (relationEdges[linkName] ?? 0) + 1
    assertion(holder, property, linkName, target, null, names.get(target) ?? "", "current", validFrom, validTo)
    datedEdges++
  }
  const memberOf = new Set<string>()
  const addMember = (person: Ref, org: Ref, from: string | null, to: string | null) => {
    if (memberOf.has(`${person}|${org}`)) return
    memberOf.add(`${person}|${org}`)
    link(person, "p:member", "Member of", org, from, to)
  }
  // Persons: 1–2 organizations each, and half of them a Role.
  personKeys.forEach((person, i) => {
    addMember(person, orgKeys[i % orgs]!, randomDay(), random() < 0.2 ? randomDay() : null)
    if (random() < 0.5) addMember(person, orgKeys[(i + 1 + int(orgs - 1)) % orgs]!, randomDay(), null)
    if (i % 2 === 0 || i === 0) {
      const role = `${pick(["Lead", "Analyst", "Planner", "Editor"])} of ${pick(TASK_OBJECTS)}`
      valueOps.push({ op: "value", holder: person, property: "p:role", value: { text: role } })
      textCount++
      assertion(person, "p:role", "Role", null, { text: role }, role, "current", randomDay(), null)
    }
  })
  // Tasks: a State and a Due date each, one person, one project.
  const taskDue: Array<string> = []
  taskKeys.forEach((task, i) => {
    const stateIndex = i % 4
    const state = members["State"]![stateIndex]!
    valueOps.push({ op: "value", holder: task, property: "p:state", value: { ref: state } })
    relationEdges["State"] = (relationEdges["State"] ?? 0) + 1
    assertion(task, "p:state", "State", state, null, STATES[stateIndex]!, "current", randomDay(), null)
    const due = randomDay()
    taskDue.push(due)
    valueOps.push({ op: "value", holder: task, property: "p:due", value: { date: due } })
    assertion(task, "p:due", "Due date", null, { date: due }, due, "current", randomDay(), null)
    link(task, "p:assigned", "Assigned to", personKeys[(i * 7 + 3) % people]!, randomDay(), null)
    link(task, "p:partof", "Part of", projectKeys[i % projects]!, randomDay(), randomDay())
  })
  // Meetings: a Date each, four participants, one project.
  const meetingDates: Array<string> = []
  meetingKeys.forEach((meeting, i) => {
    const date = day(1 + (i % 12), 1 + ((i * 5) % 28))
    meetingDates.push(date)
    valueOps.push({ op: "value", holder: meeting, property: "p:date", value: { date } })
    assertion(meeting, "p:date", "Date", null, { date }, date, "current", date, date)
    const chosen = new Set<number>()
    while (chosen.size < Math.min(4, people)) chosen.add((i * 3 + int(people)) % people)
    for (const index of chosen) link(personKeys[index]!, "p:participant", "Participant of", meeting, date, date)
    link(meeting, "p:partof", "Part of", projectKeys[i % projects]!, null, null)
  })
  // Further participation of persons in projects.
  const joinedProjects = new Set<string>()
  for (let i = 0; i < Math.round(people * 0.3); i++) {
    const person = personKeys[(i * 3 + 1) % people]!
    const project = projectKeys[i % projects]!
    if (joinedProjects.has(`${person}|${project}`)) continue
    joinedProjects.add(`${person}|${project}`)
    link(person, "p:participant", "Participant of", project, randomDay(), null)
  }
  // Dauren: a Level, a Joined date, extra memberships.
  const dauren = personKeys[0]!
  valueOps.push({ op: "value", holder: dauren, property: "p:level", value: { number: "7" } })
  assertion(dauren, "p:level", "Level", null, { number: "7" }, "7", "current", day(3, 1), null)
  valueOps.push({ op: "value", holder: dauren, property: "p:joined", value: { date: day(2, 14) } })
  assertion(dauren, "p:joined", "Joined", null, { date: day(2, 14) }, day(2, 14), "current", day(2, 14), null)

  // Planted cases.
  const contradictedStateTask = taskKeys[0]!
  {
    // Two claims, one projected: the Lake holds `in progress` (stateIndex 0 -> `open` replaced).
    const task = contradictedStateTask
    const progress = members["State"]![1]!
    const done = members["State"]![4]!
    // The state set above (open) is replaced by the projected claim.
    valueOps.splice(valueOps.findIndex((op) => op.op === "value" && op.holder === task && op.property === "p:state"), 1)
    valueOps.push({ op: "value", holder: task, property: "p:state", value: { ref: progress } })
    // The generic assertion for this task's State is dropped for the two contradicting ones.
    const generic = assertions.findIndex((a) => a.subject === task && a.what === "State")
    const [removed] = assertions.splice(generic, 1)
    pendingAssertions.splice(pendingAssertions.findIndex((p) => p.meta.key === removed!.key), 1)
    assertion(task, "p:state", "State", progress, null, "in progress", "contradicted", day(4, 1), null)
    assertion(task, "p:state", "State", done, null, "done", "contradicted", day(4, 2), null)
  }
  const contradictedDueTask = taskKeys[1]!
  {
    const task = contradictedDueTask
    const generic = assertions.findIndex((a) => a.subject === task && a.what === "Due date")
    const [removed] = assertions.splice(generic, 1)
    pendingAssertions.splice(pendingAssertions.findIndex((p) => p.meta.key === removed!.key), 1)
    assertion(task, "p:due", "Due date", null, { date: taskDue[1]! }, taskDue[1]!, "contradicted", day(5, 1), null)
    assertion(task, "p:due", "Due date", null, { date: day(11, 30) }, day(11, 30), "contradicted", day(5, 2), null)
  }
  const contradictedMeeting = meetingKeys[0]!
  {
    const meeting = contradictedMeeting
    const generic = assertions.findIndex((a) => a.subject === meeting && a.what === "Date")
    const [removed] = assertions.splice(generic, 1)
    pendingAssertions.splice(pendingAssertions.findIndex((p) => p.meta.key === removed!.key), 1)
    assertion(meeting, "p:date", "Date", null, { date: meetingDates[0]! }, meetingDates[0]!, "contradicted", day(6, 1), null)
    assertion(meeting, "p:date", "Date", null, { date: day(12, 20) }, day(12, 20), "contradicted", day(6, 2), null)
  }
  // An ended Member of: superseded, its relation gone.
  const endedMember = personKeys[2]!
  const endedOrg = orgKeys.find((org) => !memberOf.has(`${endedMember}|${org}`)) ?? orgKeys[orgs - 1]!
  assertion(endedMember, "p:member", "Member of", endedOrg, null, names.get(endedOrg)!, "superseded", day(1, 10), day(8, 31))
  // A current `starts` assertion in the future, with no relation.
  const futurePerson = personKeys[3]!
  const futureOrg = orgKeys.find((org) => !memberOf.has(`${futurePerson}|${org}`)) ?? orgKeys[0]!
  assertion(futurePerson, "p:member", "Member of", futureOrg, null, names.get(futureOrg)!, "current", "2027-01-01", null, 0)
  // A membership assertion: its Relation is a type.
  const membershipPerson = personKeys[4]!
  assertion(membershipPerson, "t:person", "type: Person", null, null, "", "current", day(1, 5), null)
  // A withdrawn assertion.
  const withdrawnPerson = personKeys[5]!
  const withdrawnOrg = orgKeys.find((org) => !memberOf.has(`${withdrawnPerson}|${org}`)) ?? orgKeys[0]!
  assertion(withdrawnPerson, "p:member", "Member of", withdrawnOrg, null, names.get(withdrawnOrg)!, "withdrawn", day(2, 2), null)
  // A relation-backed edge with two assertions: one with Valid to, one without.
  const openClosedPerson = personKeys[6]!
  const openClosedOrg = orgKeys[(orgs - 1)]!
  if (!memberOf.has(`${openClosedPerson}|${openClosedOrg}`)) {
    memberOf.add(`${openClosedPerson}|${openClosedOrg}`)
    valueOps.push({ op: "value", holder: openClosedPerson, property: "p:member", value: { ref: openClosedOrg } })
    relationEdges["Member of"] = (relationEdges["Member of"] ?? 0) + 1
    datedEdges++
    assertion(openClosedPerson, "p:member", "Member of", openClosedOrg, null, names.get(openClosedOrg)!, "current", day(3, 3), null)
  }
  assertion(openClosedPerson, "p:member", "Member of", openClosedOrg, null, names.get(openClosedOrg)!, "current", day(2, 2), day(9, 9))

  // Assertion objects and their values.
  const assertionObjectOps = stage()
  for (const pending of pendingAssertions) {
    names.set(pending.meta.key, `assertion ${pending.meta.key.slice("o:assertion".length)}`)
    assertionObjectOps.push({ op: "object", key: pending.meta.key, name: names.get(pending.meta.key)!, type: "t:assertion" })
  }
  const fieldOps = stage()
  const field = (key: Ref, name: string, value: WorldValue) => {
    if ("text" in value) textCount++
    fieldOps.push({ op: "value", holder: key, property: `p:a.${name}`, value })
  }
  pendingAssertions.forEach((pending, index) => {
    const key = pending.meta.key
    field(key, "subject", { ref: pending.subject })
    field(key, "relation", { ref: pending.relation })
    if (pending.object !== null) field(key, "object", { ref: pending.object })
    if (pending.value !== null) {
      const value = pending.value
      if ("number" in value) field(key, "number", value)
      else if ("date" in value) field(key, "date", value)
      else if ("text" in value) field(key, "text", value)
    }
    if (pending.meta.validFrom !== null) field(key, "from", { date: pending.meta.validFrom })
    if (pending.meta.validTo !== null) field(key, "to", { date: pending.meta.validTo })
    field(key, "kind", { ref: members["Time kind"]![pending.kind]! })
    field(key, "precision", { ref: members["Date precision"]![0]! })
    field(key, "written", { text: pending.meta.validFrom ?? "undated" })
    field(key, "refdate", { date: day(1 + (index % 12), 1 + (index % 28)) })
    field(key, "rule", { ref: members["Reference rule"]![index % 2]! })
    field(key, "source", { text: `source-${index % 97}.md` })
    field(key, "quote", { text: `Invented quote ${index} about ${pending.meta.what || "a type"}.` })
    field(key, "run", { text: `run-${index % 5}` })
    field(key, "recorded", { date: day(12, 1 + (index % 28)) })
    field(key, "key", { text: `${pending.subject}|${pending.relation}|${pending.object ?? pending.meta.value}` })
    field(key, "status", { ref: members["Assertion status"]![pending.status]! })
  })
  void assertionOps

  // Expected counts, from the plan itself.
  const candidates: Record<string, number> = {
    Person: people,
    Organization: orgs,
    Project: projects,
    Task: tasks,
    Meeting: meetings
  }
  const datedNodes = tasks + meetings + 1 // every Task and Meeting, and Dauren's Joined date
  const expected: Expected = {
    candidatesByType: candidates,
    relationEdgesByLink: relationEdges,
    assertionOnlyEdges: { contradicted: 1, ended: 1 },
    datedNodes,
    datedEdges,
    assertions: assertions.length,
    texts: textCount
  }
  const planted: Planted = {
    dauren,
    contradictedStateTask,
    contradictedDueTask,
    contradictedMeeting,
    endedMember,
    futurePerson,
    membershipPerson,
    withdrawnPerson,
    openClosedPerson,
    openClosedOrg
  }
  return { nodes, seed, stages: stages.filter((ops) => ops.length > 0), assertions, planted, expected, names }
}

// The composition of the world as counts, for the speed check's record.
export const worldCounts = (world: World) => {
  let objects = 0
  let values = 0
  let texts = 0
  for (const stage of world.stages) {
    for (const op of stage) {
      if (op.op === "object") objects++
      if (op.op === "value") {
        values++
        if ("text" in op.value) texts++
      }
    }
  }
  return { objects, values, texts, assertions: world.assertions.length }
}
