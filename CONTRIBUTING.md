# Contributing

Thanks for helping out.

1. Pick an open issue, or open one describing the change. Each issue has a goal and a "done when".
2. Branch from `main`: `feature/<issue>-short-name` or `research/<issue>-short-name`.
3. Keep changes small and add tests. `pytest` must pass.
4. Open a pull request that links the issue (`Closes #<issue>` when it finishes it, `Part of #<issue>` when it does not).

## Rules

- Never commit API keys, phone numbers, recordings or lead data. Use `.env`, which git ignores.
- Never place a real call to anyone who has not agreed to it. `engine.outbound` and the call centre's `Dialler._claim` enforce consent, do-not-call and UK calling hours; keep those checks in place.
- Research goes in `research/` with dated sources.
