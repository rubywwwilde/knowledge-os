# Read one host PDF version in place

1. Place a fictional PDF with selectable text at an absolute extensionless path. Compute its SHA-256 outside the reader and record its path, inode and bytes before the call.
2. Use the public Python entry point with that path and digest. Run the process behind a write boundary that also covers its descendants. Independently account for any permitted writes, including transient files.
3. Verify that the returned Markdown contains the known sentence and that the parsed YAML header identifies the format and expected digest. Read back the source and compare its path, inode and bytes. Follow the operation ID from the returned answer through its correlated log. The log must show what the reader did, its identity and outcome without showing the text, machine path or credentials.
4. Repeat with a damaged PDF bearing the matching digest and with a valid PDF bearing a different expected digest. Require a reason and no successful conversion. Read back each source and correlate each outcome with its own log.
5. In separate runs, replace the path with another fictional PDF at the read boundary and change the bytes during a read. Observe or control when the competing filesystem operation happens without substituting the parser. Require a reason and no successful result for the previous digest. Independently confirm the final bytes and correlate each refusal with its log.

## Run the caller

From the module directory with its runtime installed, pass the absolute path of a fictional
extensionless PDF and its SHA-256 to the public API caller.

```sh
uv run python -B scenarios/read_host_pdf.py "$PDF_PATH" "$EXPECTED_SHA256"
```

The response is JSON on standard output and the timestamped log goes to standard error.
Use `operation_id` to correlate them. Add `--debug` to include page-level events.
The caller exits with status 1 for a reader refusal.

## Observed on 2026-11-20

The independent verifier used the installed module on base revision `197aabd` with Python 3.14,
PDFium 5.14.0 and PyYAML 6.0.3. The library process started under macOS Seatbelt with
`(deny file-write*)` and no inherited writable file descriptors. Its standard streams
were pipes. A parent and a spawned child each tried creating, appending, overwriting,
cloning, linking, unlinking, renaming and making a directory under the same policy.
The kernel refused every attempt. The reader and its descendants had no permitted
filesystem writes, including temporary files. The separate caller harness outside Seatbelt
prepared the fixtures, performed the deliberate host changes and saved the piped logs.

The verifier independently hashed the bytes passed into the real PDFium parser using
Python's profiler. The profiler also let the harness pause at entry to or return from
the descriptor's buffered read. It did not replace the library reader or the parser.
The race probes cover both edges of that read, with no claim about timing within one
kernel read syscall.

| Case | Operation ID | Answer, trace and readback |
| --- | --- | --- |
| Valid extensionless PDF | `245d212c777649df8ad634a14c8fcf95` | Correct one-sentence body and YAML PDF identity. SHA-256 in YAML and at the parser boundary matched `c08e7942a608986fc8a7bdb09b02273d3a4b22d994b42ddbe494f4ee1be9387d`. The source path, inode and all 605 bytes were unchanged. |
| Damaged PDF | `a7caa51fcb2d4379861cf2c81d88bef2` | Verified bytes reached PDFium. One `FAILED` at `extract` with `malformed_pdf` and `PdfiumError`. No Markdown and unchanged fixture. |
| Wrong digest | `9ddd06f05dcc4358b2730b0f4b359d7b` | One `FAILED` at `identity` with `source_changed` and `SourceError`. No parser call or Markdown. Source unchanged. |
| Atomic replacement before the read | `22aa4e62cc5e4a588472fd09ecff1266` | The original descriptor read completed and identity failed with `source_changed`. No parser call or Markdown. Path now named the independently checked replacement inode and bytes. |
| In-place overwrite at read entry | `28fd65a313d94c9880ebaaeeb0337c3b` | Identity failed with `source_changed`. No parser call or Markdown. Same inode with the replacement bytes. |
| In-place overwrite at read return | `d9a8d618376b42bead026fe12bd8e546` | Identity failed with `source_changed`. No parser call or Markdown. Same inode with the replacement bytes. |
| Missing path, symlink and named pipe | `4f945a171218474b9e26b4307bd1de42`, `ab520b6f30874a3083214c8b49b92d0d`, `2994654ee39e428ba4dac73d5a7f64ad` | Failed at `open` with `source_missing` for the absent path and `unsupported_source` for both the symlink and named pipe. No Markdown. |

The successful trace ran through `STARTED`, `VALIDATED`, `SOURCE_OPENED`, `SOURCE_READ`,
`IDENTITY_VERIFIED`, `ROUTE_SELECTED`, `EXTRACTION_STARTED`, `DOCUMENT_OPENED`,
`TEXT_EXTRACTED`, `NOTE_RENDERED`,
`SOURCE_CONFIRMED` and `FINISHED outcome=success`. It identified `reader=pdfium` from
routing onward. All failure traces ended with `FINISHED outcome=failed` and the reason.
The logs exposed no source text or machine path. The library interface has no token.

The public caller's default run (`693730fbb824445a8eee461c749859f3`) had 12 events.
The `--debug` run (`31c59fb625e2427cbb7cf480a6f99af9`) added the correlated
`PAGE_READ` event with the page number and character counts.

```text
2026-11-20 11:59:47,067 [IMP:9][read_host_pdf][FINISHED] operation_id=245d212c777649df8ad634a14c8fcf95 sha256=c08e7942a608986fc8a7bdb09b02273d3a4b22d994b42ddbe494f4ee1be9387d reader=pdfium outcome=success duration_ms=15
2026-11-20 11:59:47,159 [IMP:10][read_host_pdf][FAILED] operation_id=a7caa51fcb2d4379861cf2c81d88bef2 sha256=9feb87a803975a41949df333ca827cea84740de6a05035462dfeba717485bb9d reader=pdfium stage=extract reason=malformed_pdf error_class=PdfiumError
2026-11-20 11:59:48,072 [IMP:6][extract_text][PAGE_READ] operation_id=31c59fb625e2427cbb7cf480a6f99af9 sha256=c08e7942a608986fc8a7bdb09b02273d3a4b22d994b42ddbe494f4ee1be9387d reader=pdfium page=1 layer_characters=30 extracted_characters=30
```
