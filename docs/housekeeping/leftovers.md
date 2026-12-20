# Checklist: leftovers

Things nobody uses any more. Each needs a look before it goes: something can be unused on purpose.

- [ ] **TODO / FIXME / XXX / HACK** comments: still valid? Then an issue; otherwise remove. Look: `rg -n "TODO|FIXME|XXX|HACK" --glob "!uv.lock"`.
- [ ] **Unused config:** keys in `config/*.toml` or a feature's `defaults.toml` that no settings model reads (a typo or a removed setting). *Automatable:* a test that loads every config file with `extra = "forbid"`.
- [ ] **Orphaned assets and templates:** files under `features/*/assets/` or `assets/` that no cue, page or config entry references.
- [ ] **Dead code:** functions, classes, modules, routes and frontend modules nothing calls; tests for code that no longer exists.
- [ ] **Stray files:** scratch files, logs, local databases or editor folders tracked by git; `.gitignore` covers what is generated or machine-specific. Look: `git ls-files | rg -i "\.(log|sqlite3|tmp|bak)$"`.
- [ ] **Dependencies:** packages in a `pyproject.toml` that no code imports; vendored files (frontend kit) still at the versions documented.
