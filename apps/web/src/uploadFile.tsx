// "Upload file", the line under `#file`'s table (src/pages.tsx; docs/model.md, "File"). The
// person picks one file of this device in the browser's own window, the browser sends it to the
// server (src/files.ts), and the server records it. The new file comes to this device by sync, as
// every change made on the server does, and shows as the table's last row, just above this line.
//
// One file is sent at a time: while it is on its way the line says which, and answers no press.
// It stays focusable meanwhile, so the keyboard keeps its place. A failure is shown under the
// line, in the server's words, until another file is picked.
//
// An upload is a request to the server, which answers later, so it is not a screen command,
// which is synchronous (docs/architecture.md, "Screen commands"). What is on its way and what
// failed are kept for the tab, not for the line: an upload goes on while the person looks at
// another page, and the line says how it went when they come back.
import { Upload } from "lucide-solid"
import { createSignal, type JSX, Show } from "solid-js"
import { uploadFile } from "./files.ts"

// The name of the file on its way to the server.
const [sending, setSending] = createSignal<string>()
const [refusal, setRefusal] = createSignal<string>()

const send = async (file: File): Promise<void> => {
  if (sending() !== undefined) return
  setSending(file.name)
  setRefusal(undefined)
  try {
    await uploadFile(file)
  } catch (error) {
    setRefusal(error instanceof Error ? error.message : "Something went wrong.")
  } finally {
    setSending(undefined)
  }
}

export function UploadFile(): JSX.Element {
  let input: HTMLInputElement | undefined
  return (
    <>
      <button
        type="button"
        class="kos-new kos-new-object"
        aria-disabled={sending() !== undefined}
        onClick={() => {
          if (sending() === undefined) input?.click()
        }}
      >
        <Upload size={16} aria-hidden="true" />
        <span class="kos-truncate">{sending() === undefined ? "Upload file" : `Uploading ${sending()}…`}</span>
      </button>
      {/* The browser's window for picking a file opens from this field; the line above is its button. */}
      <input
        ref={input}
        type="file"
        hidden
        onChange={(event) => {
          const file = event.currentTarget.files?.[0]
          // Emptied, so picking the same file again is a change too.
          event.currentTarget.value = ""
          if (file !== undefined) void send(file)
        }}
      />
      <Show when={refusal()}>{(message) => <p role="alert" class="kos-error kos-upload-refusal">{message()}</p>}</Show>
    </>
  )
}
