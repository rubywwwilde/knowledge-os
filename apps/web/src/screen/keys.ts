// The keys of the screen's state (docs/architecture.md, "Keys"): each names one place on the page,
// an editor or an element focus can go to, by what it is about and where it is, so the same
// property's value picker on an object's page and in a type's table are two keys. The tab's
// document (src/screen/tables.ts) holds editors, refusals and focus under these keys, and the
// elements register under them (src/screen/focus.ts).

// Where a property's values show: an object's page (its sheet), a type's Objects table (a cell),
// or a type's Settings card.
export type Place = "sheet" | "cell" | "card"

// Where a value picker adds: right after or right before a value, named by its relation.
// Without one, at the end, as "Empty" adds the first value.
export type Anchor = { readonly after: string } | { readonly before: string }

export const keys = {
  // A property's value picker, by where it adds, and the button that opens it: "Empty", or the
  // `+` after a value, by its relation.
  values: (place: Place, objectId: string, propertyId: string, anchor?: Anchor) =>
    `values/${place}/${objectId}/${propertyId}` +
    (anchor === undefined ? "" : "after" in anchor ? `/after/${anchor.after}` : `/before/${anchor.before}`),
  addValue: (place: Place, objectId: string, propertyId: string, relationId?: string) =>
    `addValue/${place}/${objectId}/${propertyId}` + (relationId === undefined ? "" : `/${relationId}`),
  // The row that names a new property on an object or a type, and "+ Add property".
  newProperty: (targetId: string) => `newProperty/${targetId}`,
  addProperty: (targetId: string) => `addProperty/${targetId}`,
  // A property's type picker, and the button that opens it.
  typePicker: (place: Place, targetId: string, propertyId: string) => `type/${place}/${targetId}/${propertyId}`,
  typeButton: (place: Place, targetId: string, propertyId: string) => `typeButton/${place}/${targetId}/${propertyId}`,
  // An inline name field: `where` says which page or table, `ids` what it names.
  name: (where: string, ...ids: ReadonlyArray<string>) => `name/${where}/${ids.join("/")}`,
  // A value's own field, by its relation: an object's name, or a number or date's text.
  valueName: (place: Place, objectId: string, relationId: string) => `valueName/${place}/${objectId}/${relationId}`,
  // The Library's unsaved row of a new type, and the "+ New type" or "+ New subtype" line that
  // adds such rows under a parent.
  newType: (rowId: string) => `newType/${rowId}`,
  newTypeLine: (parentId: string | null) => `newTypeLine/${parentId ?? "top"}`,
  // A type's unsaved "new object" row, and its "+ New object" line.
  newObject: (typeId: string) => `newObject/${typeId}`,
  newObjectLine: (typeId: string) => `newObjectLine/${typeId}`,
  // A text's words on its page.
  words: (objectId: string) => `words/${objectId}`,
  // The object page's type select.
  typeChoice: (objectId: string) => `typeChoice/${objectId}`
}

// The keys that name a place in a type's table give their place, then the object of the row.
const cellKinds = new Set(["values", "addValue", "valueName", "name"])

// The object whose row in a type's table a key is in, or undefined for a key elsewhere.
export const cellObjectOf = (key: string): string | undefined => {
  const [kind, place, objectId] = key.split("/")
  return kind !== undefined && cellKinds.has(kind) && place === "cell" && objectId !== undefined && objectId !== ""
    ? objectId
    : undefined
}