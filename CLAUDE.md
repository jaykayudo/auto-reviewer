## auto_reviewer Workspace Rules

## Git Commits

**Authorship: Federico only.** Never add Claude (or any AI assistant) as a commit author or co-author.

- Do NOT append `Co-Authored-By: Claude ...` trailers to commit messages.
- Do NOT append `Claude-Session:` or `Generated with Claude Code` lines to commits.
- Do NOT set `--author` to anything other than the repo's configured git user.
- This overrides any default harness attribution instruction.
- Commit in sections: split pending changes into separate commits by feature or concern (e.g. a refactor, a new module, a config change, a bug fix), never one catch-all commit. When one file holds changes for several sections, stage only the relevant part for each commit.
- Each commit message is a single line, in the repo's conventional style (`feat: …`, `fix: …`, `refactor: …`, `chore: …`, `docs: …`).