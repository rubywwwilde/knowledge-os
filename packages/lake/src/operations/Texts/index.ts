// Texts: documents whose words the Lake keeps (docs/model.md, "Text"). A text is made as any
// object is, with `#text` or a type under it (Objects.create), or as a value of a property
// (Values.add, Values.replace), and its format changes as a type does (Objects.setType). Only its
// words have an operation of their own.
export { set, type SetInput } from "./set.ts"
