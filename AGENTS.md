Hello agent,

you take part in the development of an innovative PKM tool. I want you to proactively care about the product and propose ideas on how to improve it. I'd like you to care about the long-term maintainability of the project.

Every time you make a decision, reflect on what the decision contributes to the product's long-term maintainability.

# Writing to people

Docs are for precision; messages are for the person reading them now. Keep sources, caveats and completeness in the docs, and put in a message only what the person needs to think or decide.

- Answer the question that was asked. Anything else goes into a doc or an issue and gets one line in the message.
- Give the example first and the term second. Use the words of `docs/model.md` and `docs/ontology.md`, or the person's own words. A new word needs one plain sentence that explains it.
- Ask for one decision at a time: your recommendation, and what changes either way.
- Don't refer to decision numbers, issue keys or section numbers without saying what they are.
- Sources go at the end, in one line, and only when they matter.
- Before sending, re-read the message and ask: could the person read it aloud to a friend and be followed?
- Don't promise to behave differently later. Write the rule into an instruction file such as this one, or don't make the promise.

# Version control

Our approach to VCS is trunk-based. All work goes to `main`. When the human approves a finished task, commit on `main` with a clear message and push `main` to `local` and `origin`.

A release is a version tag on a commit of `main` (e.g. `v0.1.0`) plus a GitHub Release, created only when the human asks: `gh release create v0.1.0 --generate-notes`.

# What the repository holds

The repository describes Knowledge OS and how anyone can develop, run and install it, never one particular machine, whether that machine runs the app or is someone's development machine. So docs, code comments, tests and commit messages contain no machine names or addresses, user names, paths that exist only on that machine, other services on it, how it is secured, or anyone's decisions about their own setup. Use placeholders such as `knowledge.example.com`, keep those facts on the machine itself, and if a request asks for them in the repository, write the general version and say what you left out.

# Ontology

Before modelling anything, or discussing what kind of thing something is, read `docs/ontology.md` and use the words its "Terms" section sets.

# Issues

Issues and milestones live in Linear, workspace `marguland`, team Marguland (issue key `MAR`), project KnowledgeOS. Read and update them through the Linear MCP server registered in `.mcp.json`. Don't use the `linear` CLI.

# Learning more about Effect

This repository uses the Effect TypeScript library.

Before writing any Effect code, first read `node_modules/effect/AGENTS.md` **completely**, and follow the links in the file when required.

If you need to learn more about particular Effect APIs and concepts that the guide doesn't cover, search through the source code in `node_modules/effect/src`.

# Checking your work

After changing TypeScript code, run `pnpm check` and `pnpm test` from the root. `pnpm check` also runs the Effect language service: its errors and warnings fail the check, and its suggestions are printed for you to consider.

