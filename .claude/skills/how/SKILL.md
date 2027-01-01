---
name: how
description: "Use for \"how does X work\", code walkthroughs before changing something, and placement / ownership / layering questions (\"where should this live\", \"which package owns this\", \"is this the right layer\"). Explains subsystem architecture, runtime flow, onboarding mental models. Use why for motivation."
disable-model-invocation: true
---

# How

Explore the codebase to answer "how does X work?" questions. Produce architectural explanations at the level of a senior engineer onboarding onto a subsystem, enough to build a working mental model, not so much that it reads like annotated source code.

When delegating, use read-only prompts with the host’s available tools and inherit the current model unless explicitly configured.

## 1. Assess complexity

If the scope is ambiguous, state your interpretation and explore. The user can redirect.

- **Simple**: inspect the relevant code and answer directly. No delegation or mandatory report structure.
- **Complex** (a subsystem spanning multiple files or services, a cross-cutting feature, a full architectural overview): go to step 2.

When in doubt, take the simple path.

## 2. Explore (complex only)

Reuse available results. Split genuinely independent unknowns into bounded investigation angles. Explore directly or delegate with `references/explorer-prompt.md`.

## 3. Synthesize (complex only)

Reconcile findings against the code. Use `references/explainer-prompt.md` when an architectural walkthrough helps.

## 4. Present

Present the answer and the evidence that supports it.

## Output format

The explanation uses the sections defined in `references/explainer-prompt.md`, dropping any that do not apply: Overview, Key Concepts, How It Works, Where Things Live, Gotchas.
