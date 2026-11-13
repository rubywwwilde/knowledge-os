// The media type a file's name gives it (docs/model.md, "File"). It comes from the name's
// extension alone: nothing here reads the bytes, so a file with a wrong extension gets a wrong
// type. It is worked out when a file is read (Read.ts) and never recorded, so it follows the
// file's name through every rename. The history doesn't hold it, and two devices show the same
// one only while they run the same table below.
const byExtension: Record<string, string> = {
  // Text
  md: "text/markdown",
  markdown: "text/markdown",
  txt: "text/plain",
  csv: "text/csv",
  html: "text/html",
  htm: "text/html",
  css: "text/css",
  xml: "application/xml",
  json: "application/json",
  yaml: "application/yaml",
  yml: "application/yaml",
  rtf: "application/rtf",
  // Documents
  pdf: "application/pdf",
  epub: "application/epub+zip",
  djvu: "image/vnd.djvu",
  fb2: "application/x-fictionbook+xml",
  doc: "application/msword",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xls: "application/vnd.ms-excel",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  ppt: "application/vnd.ms-powerpoint",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  odt: "application/vnd.oasis.opendocument.text",
  ods: "application/vnd.oasis.opendocument.spreadsheet",
  odp: "application/vnd.oasis.opendocument.presentation",
  pages: "application/vnd.apple.pages",
  numbers: "application/vnd.apple.numbers",
  key: "application/vnd.apple.keynote",
  // Images
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  svg: "image/svg+xml",
  heic: "image/heic",
  tif: "image/tiff",
  tiff: "image/tiff",
  bmp: "image/bmp",
  // Sound
  mp3: "audio/mpeg",
  m4a: "audio/mp4",
  wav: "audio/wav",
  ogg: "audio/ogg",
  flac: "audio/flac",
  // Video
  mp4: "video/mp4",
  m4v: "video/mp4",
  mov: "video/quicktime",
  mkv: "video/x-matroska",
  webm: "video/webm",
  avi: "video/x-msvideo",
  // Archives
  zip: "application/zip",
  gz: "application/gzip",
  tar: "application/x-tar",
  "7z": "application/x-7z-compressed"
}

// What is said of bytes nothing is known about.
export const unknown = "application/octet-stream"

// The media type of a file with this name or path. A name without an extension, or with one
// that isn't in the table, gets `application/octet-stream`.
export const of = (name: string): string => {
  const last = name.slice(name.lastIndexOf("/") + 1)
  const dot = last.lastIndexOf(".")
  return dot <= 0 ? unknown : byExtension[last.slice(dot + 1).toLowerCase()] ?? unknown
}
