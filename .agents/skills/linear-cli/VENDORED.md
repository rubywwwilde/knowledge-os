# Vendored skill

This skill is copied from [schpet/linear-cli](https://github.com/schpet/linear-cli) at tag `v3.0.0`, path `skills/linear-cli/`. `LICENSE` is the ISC license from the root of that repository at the same tag.

`SKILL.md` and `references/` are unmodified; this file is the only local addition. The CLI itself is not a project dependency: install it with `brew install schpet/tap/linear` and log in once with `linear auth login` (the key goes to the system keychain). `.linear.toml` at the repository root sets the default workspace and team.

`references/` is generated from the CLI's `--help`, so it documents the tagged version. Brew upgrades the CLI independently; if `linear --version` moves to a new major version, re-copy the skill.

## Updating

Re-copy `skills/linear-cli/` from the tag matching the installed CLI:

```sh
tag=vX.Y.Z
cd .agents/skills/linear-cli
for f in SKILL.md $(gh api "repos/schpet/linear-cli/git/trees/$tag?recursive=1" \
  --jq '.tree[] | select(.type=="blob" and (.path|startswith("skills/linear-cli/references/"))) | .path | sub("skills/linear-cli/";"")'); do
  gh api "repos/schpet/linear-cli/contents/skills/linear-cli/$f?ref=$tag" --jq .content | base64 -d > "$f"
done
```

Then update the tag at the top of this file, and delete any reference file that upstream removed.
