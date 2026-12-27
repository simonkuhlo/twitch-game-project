<!-- What changes and why. For goal PRs: the walkthrough; close the goal and every task. -->

Closes #

## Checklist

- [ ] `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run lint-imports`, `uv run pytest -n auto` pass (CI checks them too)
- [ ] Docs updated for every change in behaviour, configuration, commands or features
      (`docs/guide/`, `docs/dev/`, `features/<key>/README.md` and `docs/`, status table in `docs/README.md`)
- [ ] Decisions recorded in `docs/decisions.md` if any were made
- [ ] Label `release:breaking` set if streamers have to change something after updating
- [ ] New or changed issues are on the Project with `Status`, `Horizon` and `Kind` set
