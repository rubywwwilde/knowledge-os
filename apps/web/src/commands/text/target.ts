// What saving an inline text field means (src/inlineText.tsx): renaming an object (which can be
// a type or a property), or naming one of the unsaved rows that create a type or an object.
export type TextTarget =
  | { readonly rename: string }
  | { readonly newType: { readonly rowId: string; readonly parentId: string | null } }
  | { readonly newObject: string }
