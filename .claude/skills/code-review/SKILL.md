---
name: code-review
description: Review committed or uncommitted changes along two axes — repository standards and the requested behavior. Use for a branch, PR, or work-in-progress review.
---

Two-axis review of the complete requested diff, including staged, unstaged, and relevant untracked files for work in progress:

- **Standards** — does the code conform to this repo's documented coding standards?
- **Behavior** — does the code implement the user’s requested behavior and preserve existing contracts?

When delegation is available and authorized, run the axes as parallel read-only sub-agents. Otherwise perform separate passes. The main agent verifies and aggregates findings.

Use the task’s poteto-mode route. A review does not require an Issue or a spec. Output in the conversation by default; persist only a necessary, explicitly requested record under `docs/reviews/<topic>/`.

## Process

### 1. Pin the review scope

If the user supplied a commit SHA, branch, tag, or merge-base, use it as the fixed point. If they did not, default to the current work in progress against `HEAD`; do not ask merely to obtain a base.

For work in progress, capture `git status --short`, `git diff --cached`, `git diff`, and the contents of relevant untracked files. For an explicit fixed point, also capture `git diff <fixed-point>...HEAD` and `git log <fixed-point>..HEAD --oneline`; then add any current working-tree changes so the review never omits WIP.

Confirm an explicit fixed point resolves with `git rev-parse <fixed-point>`. Confirm the combined scope is non-empty; a bad ref or empty scope should fail here, not inside the sub-agents.

### 2. Identify the behavior sources

Start with the user's request and confirmed decisions. Read relevant code, configuration, callers, and tests, then `docs/ard/`, `docs/design/product-decisions/`, or `docs/adr/` where they describe the changed surface. Distinguish intended behavior from existing behavior. If intent cannot be established, state that limitation and review observable correctness; do not stop merely because there is no spec.

### 3. Identify the standards sources

Read root `AGENTS.md`, the relevant `docs/engineering/` sections, and the changed module's local instructions. Use current code and tests to verify which rules apply.

On top of whatever the repo documents, the Standards axis always carries the **smell baseline** below — a fixed set of Fowler code smells (_Refactoring_, ch.3) that applies even when a repo documents nothing. Two rules bind it:

- **The repo overrides.** A documented repo standard always wins; where it endorses something the baseline would flag, suppress the smell.
- **Always a judgement call.** Each smell is a labelled heuristic ("possible Feature Envy"), never a hard violation — and, like any standard here, skip anything tooling already enforces.

Each smell reads *what it is* → *how to fix*; match it against the diff:

- **Mysterious Name** — a function, variable, or type whose name doesn't reveal what it does or holds. → rename it; if no honest name comes, the design's murky.
- **Duplicated Code** — the same logic shape appears in more than one hunk or file in the change. → extract the shared shape, call it from both.
- **Feature Envy** — a method that reaches into another object's data more than its own. → move the method onto the data it envies.
- **Data Clumps** — the same few fields or params keep travelling together (a type wanting to be born). → bundle them into one type, pass that.
- **Primitive Obsession** — a primitive or string standing in for a domain concept that deserves its own type. → give the concept its own small type.
- **Repeated Switches** — the same `switch`/`if`-cascade on the same type recurs across the change. → replace with polymorphism, or one map both sites share.
- **Shotgun Surgery** — one logical change forces scattered edits across many files in the diff. → gather what changes together into one module.
- **Divergent Change** — one file or module is edited for several unrelated reasons. → split so each module changes for one reason.
- **Speculative Generality** — abstraction, parameters, or hooks added for needs the user did not request. → delete it; inline back until a real need shows.
- **Message Chains** — long `a.b().c().d()` navigation the caller shouldn't depend on. → hide the walk behind one method on the first object.
- **Middle Man** — a class or function that mostly just delegates onward. → cut it, call the real target direct.
- **Refused Bequest** — a subclass or implementer that ignores or overrides most of what it inherits. → drop the inheritance, use composition.

### 4. Review both axes

Use read-only sub-agents through the host collaboration mechanism when available and authorized; otherwise run both passes locally.

**Standards sub-agent prompt** — include:

- The full combined review scope and any commit list.
- The list of standards-source files you found in step 3, **plus the smell baseline from step 3** pasted in full — the sub-agent has no other access to it.
- The brief: "Report — per file/hunk where relevant — (a) every place the diff violates a documented standard: cite the standard (file + the rule); and (b) any baseline smell you spot: name it and quote the hunk. Distinguish hard violations from judgement calls — documented-standard breaches can be hard, but baseline smells are always judgement calls, and a documented repo standard overrides the baseline. Skip anything tooling enforces. Under 400 words."

**Behavior sub-agent prompt** — include:

- The full combined review scope and any commit list.
- The requested outcome and paths to the behavior evidence.
- Apply the [ARD review rules](../../../docs/ard/README.md#开发与评审) in the behavior pass. Trace architecture changes from the implementation even when no ARD file changed. Flag missing or inaccurate updates and cite the relevant code and documentation.
- The brief: "Report: (a) requested requirements that are missing or partial; (b) behaviour in the diff that wasn't asked for (scope creep); (c) requirements that look implemented but where the implementation looks wrong. Cite the requirement or code evidence for each finding. Under 400 words."

If intent is incomplete, the Behavior axis reports the limit and still checks regressions and runtime correctness.

### 5. Aggregate

Independently verify the findings against the diff, then present the two reports under `## Standards` and `## Behavior` headings, with evidence. Do **not** merge or rerank findings — the two axes are deliberately separate (see _Why two axes_).

End with a one-line summary: total findings per axis, and the worst issue _within each axis_ (if any). Don't pick a single winner across axes — that's the reranking the separation exists to prevent.

## Why two axes

A change can pass one axis and fail the other:

- Code that follows every standard but implements the wrong thing → **Standards pass, Behavior fail.**
- Code that does exactly what the issue asked but breaks the project's conventions → **Behavior pass, Standards fail.**

Reporting them separately stops one axis from masking the other.
