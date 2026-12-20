# Checklist: leftovers

Things nobody uses any more. Each needs a look before it goes: something can be unused on purpose.

- [ ] **TODO / FIXME / XXX / HACK** comments: still valid? Then an issue; otherwise remove. Look: `rg -n "TODO|FIXME|XXX|HACK" --glob "!uv.lock"`.
- *Unused config* (keys in `config/*.toml` or a `defaults.toml` that nothing reads) is automated: every settings model forbids unknown keys (`test_every_settings_model_rejects_unknown_keys`) and the shipped config is loaded by a test.
- [ ] **Orphaned assets and templates:** files under `features/*/assets/` or `assets/` that no cue, page or config entry references.
- [ ] **Dead code:** functions, classes, modules, routes and frontend modules nothing calls; tests for code that no longer exists.
- [ ] **Stray files:** scratch files, logs, local databases or editor folders tracked by git; `.gitignore` covers what is generated or machine-specific. Look: `git ls-files | rg -i "\.(log|sqlite3|tmp|bak)$"`.
- [ ] **Dependencies:** packages in a `pyproject.toml` that no code of that package imports, and imports whose package the `pyproject.toml` doesn't list (it only works through another package). Mind that the import name can differ (`httpx2` is imported as `httpx2`, PyYAML as `yaml`) and that some packages are needed without an import (uvicorn needs `websockets` for WebSocket support). Vendored files (frontend kit) still at the versions documented.
