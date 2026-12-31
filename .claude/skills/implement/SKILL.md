---
name: implement
description: Implement an explicitly requested scope using the repository poteto-mode playbook and fresh verification.
---

Use the task's poteto-mode playbook; this skill does not introduce another delivery route. Derive acceptance from the user's request and current code, configuration, tests, and relevant ARD or engineering rules. Do not require a spec or ticket before starting.

For architecture changes, follow the [ARD workflow](../../../docs/ard/README.md#开发与评审). Read the affected module before editing. Check the final diff and update the affected ARD in the same change, even when the generated index stays the same.

Use `$tdd` at applicable seams. Run focused checks throughout the work and follow the repository verification matrix. Review the complete requested working-tree diff before closeout and fix accepted findings.

Immediately before claiming completion, rerun the checks that prove the requested behavior and inspect their output. Update only lasting facts changed by the implementation, at the locations in root `AGENTS.md`.

Commit, push, create or modify Issues/PRs only within the user's authorization. Otherwise deliver the verified local changes and review in the conversation.
