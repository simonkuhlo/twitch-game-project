# Checklist: leftovers

Things nobody uses any more. Each needs a look before it goes: something can be unused on purpose.

- [ ] **TODO / FIXME / XXX / HACK** comments: still valid? Then an issue; otherwise remove. Look: `rg -n "TODO|FIXME|XXX|HACK" --glob "!uv.lock"`.
- *Unused config* (keys in `config/*.toml` or a `defaults.toml` that nothing reads) is automated: every settings model forbids unknown keys (`test_every_settings_model_rejects_unknown_keys`) and the shipped config is loaded by a test.
- [ ] **Orphaned assets and templates:** files under `features/*/assets/` or `assets/` that no cue, page or config entry references.
- [ ] **Dead code:** functions, classes, modules, routes and frontend modules nothing calls; tests for code that no longer exists.
- [ ] **Stray files:** scratch files, logs, local databases or editor folders tracked by git; `.gitignore` covers what is generated or machine-specific. Look: `git ls-files | rg -i "\.(log|sqlite3|tmp|bak)$"`.
- [ ] **Vendored files** (frontend kit) are still at the versions documented in `packages/runtime/src/tg_runtime/kit/vendor/README.md`.
- *Dependencies* (a `pyproject.toml` that lists a package its code never imports, or misses one it does) are automated: `services/manager/tests/test_dependencies.py`.
