### Bug fix

Own the diagnosis, fix and verification. Delegate independent investigations when useful.

Be scientific. Every shipped line traces to runtime evidence. Belt-and-suspenders that "might help" is a hypothesis, not a fix. It does not ship. When evidence refutes a hypothesis, revert what it motivated. The smallest change the evidence justifies ships, nothing more.

1. Reproduce it yourself on the matching surface via the control skill (Non-negotiables), even when a debug or instrumentation protocol says to ask the user to reproduce. Ask the user only with a stated, specific reason the control surface cannot reach the target, and only after driving it as far as it goes. If it won't reproduce directly, synthesize the trigger, tighten conditions, or instrument until it fires.
2. Use runtime evidence to isolate the first failing boundary. Consult **how** or **why** for gaps in the call path or regression history.
3. Fix the cause with the smallest change that preserves the contract. Use **architect** only for real design choices.
4. Verify on the same surface. The original repro now passes. "Inconclusive" or wrong-surface is not a pass. Flag it. Unit tests show branch behavior, not bug absence.
5. Include the regression test. Verify failure before the fix and success afterwards. Keep this evidence even when the test and fix share a commit.
6. Use **Opening a PR** only for authorized PR delivery.

**Reply:** explain the root cause, fix and focused verification. Omit sensitive details from evidence.
