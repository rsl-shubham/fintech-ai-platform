---
name: git-commit-message
description: Generate a high-quality Git commit message for staged changes. Use when the user asks to write, draft, or create a commit message.
---

Write a high-quality Git commit message for the currently staged changes.

# Steps

1. Run `git diff --staged` to see staged changes. If nothing is staged, tell the user and stop.
2. If the diff doesn't provide enough context about the change, ask the user questions to gather the necessary context.
3. Write a commit message in line with the guidelines defined in `docs/development/commit-messages.md`.
4. Present the commit message to the user. Do NOT run `git commit`.

**Note:** Do not add a "Co-Authored-By" trailer. Unless the user explicitly asks to add a "Co-Authored-By" trailer to the commit message with certain author names, do not add one.
