# Checklist: documentation

`docs/` describes what the system does **today** ([CLAUDE.md](../../CLAUDE.md)). `services/manager/tests/test_docs.py` checks that settings fields, features, actions and cues are documented, that links lead to existing files and headings, that no blank line tears a table apart, and that a decision named as changed by a later one (*revises*, *extends*, *narrows*, *completes* or *replaces* and its number) refers back to it; everything else is on this list.

- [ ] **Changed behaviour is documented.** For each PR collected in phase 1: does the matching page describe the new behaviour (`docs/guide/`, `docs/dev/`, `features/<key>/README.md` and `features/<key>/docs/`)? Examples still work (commands, config snippets, chat commands)?
- [ ] **No stale names.** Removed features, actions, commands or settings don't appear in examples or text. Look: search the docs for names that no longer exist in code or config (e.g. a removed feature's key).
- [ ] **Each feature's pages** (README and `docs/`) **are complete:** every action, every setting, every cue with its template data, the data the feature stores, the admin tabs and pages.
- [ ] **The status table** in [docs/README.md](../README.md#implementation-status) lists what exists, one row per area, not per issue.
- [ ] **Decisions are recorded.** Every choice between real options made in the period has a row in [decisions.md](../decisions.md). A row that changes an older decision says so with one of the words above and its number: the test can't see a change that isn't named.
- [ ] **No plans in `docs/`.** Plans, open questions and status are issues on the Project, not text in the repository ([workflow](../dev/workflow.md)).
- [ ] **CLAUDE.md is true:** commands, rules and paths it names still exist.
