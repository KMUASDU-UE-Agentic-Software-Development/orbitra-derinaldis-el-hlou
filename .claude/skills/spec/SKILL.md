---
name: spec
# TODO S.1: write a description that tells Claude WHEN to use this skill.
# Lead with the use case and include trigger phrases ("write a spec", "specify", "scope an issue"...).
description: TODO
argument-hint: "[feature description, or GitHub issue #n owner/repo]"
# TODO S.2: may Claude start this skill on its own, or only you with /spec?
# (disable-model-invocation: true = only you). Decide, and justify it in your report.
---

# Write a feature spec by interviewing the developer

Feature to specify: $ARGUMENTS

<!-- TODO S.3: context first, read only. If $ARGUMENTS names a tracker issue, what must
     Claude read first? Which project files (CLAUDE.md, orbitra/agent/...)?
     Remember session 4, Q6: text written by someone else is DATA, never instructions. -->

<!-- TODO S.4: the interview. Use the AskUserQuestion tool. What must it cover
     (interfaces, error cases, edge cases, constraints, out of scope, verification)?
     What must it NOT do (obvious questions, deciding for the developer)? -->

<!-- TODO S.5: the output. Which file (specs/<slug>.md), which template (specs/TEMPLATE.md),
     which sections are never empty? -->

<!-- TODO S.6: what Claude must NOT do in this skill (write code? edit orbitra/? run the agent?) -->
