// The keys of the screen's state (docs/architecture.md, "Keys"): each names one place on the page,
// an editor or an element focus can go to, by what it is about and where it is, so the same
// property's value picker on an object's page and in a type's table are two keys. The tab's
// document (src/screen/tables.ts) holds editors, refusals and focus under these keys, and the
// elements register under them (src/screen/focus.ts).

// Where a property's values show: an object's page (its sheet), a type's Objects table (a cell),
// or a type's Settings card.
export type Place = "sheet" | "cell" | "card"

export const keys = {
  // A property's value picker, and the button that opens it.
  values: (place: Place, objectId: string, propertyId: string) => `values/${place}/${objectId}/${propertyId}`,
  addValue: (place: Place, objectId: string, propertyId: string) => `addValue/${place}/${objectId}/${propertyId}`,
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
  // The object page's type select.
  typeChoice: (objectId: string) => `typeChoice/${objectId}`
}