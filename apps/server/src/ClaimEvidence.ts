import { Schema } from "effect"

// All byte offsets refer to the named coordinate space in the exact note rendition.
export const ClaimEvidence = Schema.Struct({
  fileId: Schema.String,
  contentId: Schema.String,
  noteContentId: Schema.String,
  epoch: Schema.Int,
  unit: Schema.String,
  byteSpace: Schema.Literals(["body", "transcript"]),
  location: Schema.Struct({
    anchor: Schema.NullOr(Schema.String),
    start: Schema.Int, end: Schema.Int,
    startMs: Schema.optionalKey(Schema.Int), endMs: Schema.optionalKey(Schema.Int)
  }),
  start: Schema.Int, end: Schema.Int,
  quote: Schema.String,
  wording: Schema.String,
  kind: Schema.optionalKey(Schema.Literals(["statement", "quotation", "report", "decision", "proposal"])),
  basis: Schema.optionalKey(Schema.Literals(["explicit", "derived", "hypothetical"])),
  speaker: Schema.optionalKey(Schema.NullOr(Schema.String)),
  actor: Schema.optionalKey(Schema.NullOr(Schema.String)),
  negated: Schema.optionalKey(Schema.Boolean),
  // SPEC-326 B4/B5: additive keys at evidence version 1 (a reader that does not know them ignores them).
  modality: Schema.optionalKey(Schema.NullOr(Schema.String)),
  stance: Schema.optionalKey(Schema.NullOr(Schema.String)),
  aspect: Schema.optionalKey(Schema.NullOr(Schema.String)),
  marks: Schema.optionalKey(Schema.Array(Schema.String)),
  asWritten: Schema.optionalKey(Schema.NullOr(Schema.String)),
  reading: Schema.optionalKey(Schema.NullOr(Schema.Struct({
    year: Schema.optionalKey(Schema.NullOr(Schema.Int)), month: Schema.optionalKey(Schema.NullOr(Schema.Int)),
    day: Schema.optionalKey(Schema.NullOr(Schema.Int))
  }))),
  yearQualifier: Schema.optionalKey(Schema.NullOr(Schema.Struct({
    written: Schema.String, year: Schema.NullOr(Schema.Int), basis: Schema.String
  }))),
  candidates: Schema.optionalKey(Schema.Array(Schema.String)),
  moved_to: Schema.optionalKey(Schema.Unknown),
  moved_from: Schema.optionalKey(Schema.Unknown),
  dates: Schema.optionalKey(Schema.Array(Schema.Struct({
    written: Schema.String, kind: Schema.String, reference: Schema.NullOr(Schema.String),
    rule: Schema.String, resolved: Schema.String, through: Schema.String,
    inferred: Schema.Boolean, uncertain: Schema.Boolean
  })))
})

export const EvidenceStatus = Schema.optionalKey(Schema.Literals(["changed", "unavailable"]))

export const ClaimDetails = {
  evidenceStatus: EvidenceStatus,
  verified: Schema.optionalKey(Schema.Boolean),
  evidence: Schema.optionalKey(ClaimEvidence)
}

export const ReviewDetails = {
  review: Schema.optionalKey(Schema.Array(Schema.Struct({
    evidenceStatus: EvidenceStatus,
    passage: Schema.Int, reason: Schema.String, alternatives: Schema.Array(Schema.String), evidence: ClaimEvidence
  }))),
  calculations: Schema.optionalKey(Schema.Array(Schema.Struct({
    statement: Schema.String, operation: Schema.String, result: Schema.String,
    operands: Schema.Array(Schema.Struct({ value: Schema.String, passage: Schema.Int }))
  })))
}
