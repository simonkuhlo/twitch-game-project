# Checklist: structure

The design rules from [CLAUDE.md](../../CLAUDE.md) and [Design principles](../dev/architecture.md#design-principles) that no tool checks yet. `lint-imports` already enforces who may import whom, `pyright` strict the types, `test_boundaries.py` that every feature is listed for import-linter.

Each item says how to look, and whether a tool could take it over (*automatable*).

- [ ] **Infrastructure is feature-agnostic.** `packages/` and `services/` don't name a feature: no feature key, action name (`cards.`), cue name or feature-specific word in code, text users see, templates or default config. Examples in docstrings and comments (``cards.open_pack``) are fine. Look: `rg -n "cards" packages services --glob "!**/tests/**"` and skip the docstring hits. *Automatable:* a test that greps infrastructure for every installed feature key.
- [ ] **Configuration over code.** No tunable values as literals in logic: texts shown to viewers, costs, cooldowns, timings, pools, mappings. Look at code added since the last session for string literals that reach chat or the overlay and for magic numbers.
- [ ] **Presentation is swappable.** No asset paths, colors, sizes or markup in Python; overlay templates, images and sounds are referenced by key or path through config. Look: `rg -n "\.(png|svg|webp|mp3|css)\b|#[0-9a-fA-F]{6}" --type py`. *Automatable:* the same search as a test.
- [ ] **Features are self-contained.** Everything of a feature lives in `features/<key>/` (actions, handlers, settings, defaults, cue templates, assets, storage, pages). A change for a feature that touched `packages/` or `services/` extended the *generic* API instead of adding a special case.
- [ ] **The admin area is complete.** Everything a feature stores about a player is visible and editable in its admin panel, and every way to change player data has an admin counterpart (see [writing features](../dev/writing-features.md#admin-area)). Compare the tables in the feature's database with its admin router.
- [ ] **Strict typing without escape hatches.** New `Any`, `cast(...)`, `# type: ignore` and `# pyright: ignore` are justified where they appear. Look: `rg -n "type: ignore|pyright: ignore|\bcast\(|\bAny\b" --type py`. Untyped `dict`s where a Pydantic model or `Protocol` would fit.
- [ ] **Messages** are frozen Pydantic models; events are named in past tense, commands imperatively, and each command has exactly one handler.
- [ ] **Abstractions still pay off.** Anything generic with only one user, or two near-copies that should share code (e.g. across the three web servers or the two frontends)? Anything that grew too large for its module?
