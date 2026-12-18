# Asset overrides

Files here replace assets shipped by features, matched by path:

    assets/<feature>/<path>   replaces   features/<feature>/src/tg_feature_<feature>/assets/<path>

Example: copy the looter's `assets/cues/item_found.html` to `assets/looter/cues/item_found.html`
and edit the copy. Changes show up on the next cue; no restart needed.

The folder is set by `assets_override_dir` in `config/overlay.toml`.
