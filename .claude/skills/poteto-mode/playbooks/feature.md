### Feature

1. Identify the requested behavior, its consumers and the closest existing tests. Reuse known context. Use **how** for remaining gaps.
2. Choose the smallest change that meets the contract. For state or protocol changes, name the data shape and its owner. Use **architect** for real design tradeoffs.
3. Implement directly. For complex work identify blocking steps, independent work and shared state. Delegate only when useful. Review delegated changes.
4. Verify the changed behavior and affected consumers on the relevant surface. Follow the [quality gates](../../../../docs/engineering/engineering-quality.md). Flag anything unverified.
5. Report the change and evidence. Use **Opening a PR** only when authorized.
