// A stand-in for `uv run … kos_graph process …` in the server's tests (GraphRun.test.ts): it prints given log lines on stderr and a
// given output line on stdout, then exits with a given status. No Python, no model, no network. Its one argument is a JSON
// object, or `@` and the path of a file that holds it; every key is optional:
//   dump     a file published after signal handlers are installed, holding `{ argv, env, cwd, pid }`, so a test can read what it was given
//   stderr   the lines to print on stderr, in order
//   gate     a file: the stub waits until it exists before it prints its output line and exits
//   stdout   the text to print on stdout
//   bigStdout  a number of bytes of one stdout line to print instead
//   exit     the exit status (default 0)
//   hang     never exit by itself
//   ignoreTerm  do not stop on SIGTERM (with `hang`, so only SIGKILL ends it)
//   onTerm   on SIGTERM, print `stdout` and exit with this status
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs"

// The argument is the JSON itself, or `@` and the path of a file that holds it (a long scenario passes Linux's limit of
// 128 KiB for one argument).
const argument = process.argv[2] ?? "{}"
const scenario = JSON.parse(argument.startsWith("@") ? readFileSync(argument.slice(1), "utf8") : argument)
if (scenario.ignoreTerm === true) process.on("SIGTERM", () => {})
if (scenario.onTerm !== undefined) {
  process.on("SIGTERM", () => {
    if (scenario.stdout !== undefined) process.stdout.write(scenario.stdout + "\n")
    process.exit(scenario.onTerm)
  })
}
if (scenario.dump !== undefined) {
  // A test may signal the group as soon as it sees the file. Publish the complete JSON in one rename.
  const pending = `${scenario.dump}.${process.pid}.tmp`
  writeFileSync(pending, JSON.stringify({ argv: process.argv, env: process.env, cwd: process.cwd(), pid: process.pid }))
  renameSync(pending, scenario.dump)
}
for (const line of scenario.stderr ?? []) process.stderr.write(line + "\n")
if (scenario.hang === true) setInterval(() => {}, 1000)
else {
  const done = () => {
    if (scenario.bigStdout !== undefined) process.stdout.write("x".repeat(scenario.bigStdout) + "\n")
    else if (scenario.stdout !== undefined) process.stdout.write(scenario.stdout + "\n")
    // A pipe is written asynchronously: a long scenario (the recorded Harness lines) is flushed before the exit, or its tail is lost.
    process.stdout.write("", () => process.stderr.write("", () => process.exit(scenario.exit ?? 0)))
  }
  if (scenario.gate === undefined) done()
  else {
    const timer = setInterval(() => {
      if (existsSync(scenario.gate)) {
        clearInterval(timer)
        done()
      }
    }, 20)
  }
}
