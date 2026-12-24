# Asset overrides

Files here replace assets shipped by features, matched by path:

    assets/<feature>/<path>   replaces   features/<feature>/src/tg_feature_<feature>/assets/<path>

Example: copy the cards feature's `assets/cues/pack_opened.html` to `assets/cards/cues/pack_opened.html`
and edit the copy. Changes show up on the next cue or page load; no restart needed.

`assets/themes/<name>.css` are themes of the player page (docs/guide/player-page.md#themes).

Overrides apply to the overlay and the player page. The folder is set by `assets_override_dir` in
`config/overlay.toml` and `config/web.toml`; keep both the same.
