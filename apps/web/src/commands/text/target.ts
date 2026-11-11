// What saving an inline text field means (src/inlineText.tsx): renaming an object (which can be
// a type or a property), replacing a number or a date shown as a value with the one typed
// (docs/model.md, "Inline editing"), changing a text's words, or naming one of the unsaved rows
// that create a type or an object.
import type { Place } from "../../screen/keys.ts"

export type TextTarget =
  | { readonly rename: string }
  | {
    readonly replace: {
      readonly place: Place
      // The object whose property has the value, and the value's relation.
      readonly objectId: string
      readonly relationId: string
      readonly kind: "number" | "date"
    }
  }
  // The text whose words the field changes.
  | { readonly setText: string }
  | { readonly newType: { readonly rowId: string; readonly parentId: string | null } }
  // The type of the new object. With `#text` or a type under it the object is a text, which needs
  // a format (Objects.create): `formatId` is the one the page gives it.
  | { readonly newObject: string; readonly formatId?: string | undefined }
