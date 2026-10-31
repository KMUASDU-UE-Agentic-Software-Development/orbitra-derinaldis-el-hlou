---
name: sync-backlog
# TODO B.1: write a description that tells Claude WHEN to use this skill
# ("sync the backlog", "push the tickets to GitHub", "update the issues"...).
description: TODO
argument-hint: "[optional: one ticket letter, e.g. B]"
# TODO B.2: this skill writes to GitHub. May Claude start it on its own, or only you with /sync-backlog?
---

# Synchronise BACKLOG.md with the GitHub issues of our repository

Scope: $ARGUMENTS (empty = every ticket)

<!-- TODO B.3: read first, write nothing. Which file is the source of truth? Where does the
     repository name come from? Which MCP tool lists the existing issues (open AND closed)? -->

<!-- TODO B.4: plan before writing. For each ticket: create the issue, update its labels or
     assignees, or nothing. Show the plan as a table and wait for the developer's go. -->

<!-- TODO B.5: apply. Which tool and parameters create an issue (title, body, labels
     ticket:<letter> and status:<status>)? Which ones update labels and assignees?
     Then write the issue numbers back into BACKLOG.md and show the diff. -->

<!-- TODO B.6: what this skill must NEVER do (close, reopen or delete an issue? touch code?
     copy into an issue text that is not part of the ticket?). Remember session 4, Q6. -->
