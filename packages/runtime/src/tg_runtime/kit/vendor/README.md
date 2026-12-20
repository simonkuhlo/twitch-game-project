# Vendored libraries

Part of the shared frontend kit (`tg_runtime/kit/`), served to browsers at
`/static/common/vendor/` by the manager and the player page. Checked in, so no page needs a
build step or a download at runtime. Pages import it through `/static/common/kit.js`.

| File | What | Version | License | Source |
|------|------|---------|---------|--------|
| `htm-preact.js` | [htm](https://github.com/developit/htm) bundled with [Preact](https://preactjs.com/) 10 and its hooks, as one ES module (`preact/standalone.module.js` of the htm package) | htm 3.1.1 | htm: Apache-2.0 (`LICENSE-htm.txt`); Preact: MIT (`LICENSE-preact.txt`) | npm package `htm@3.1.1` (registry.npmjs.org, sha512 `983Vyg8N…AvxNQ==`) |

To update: download the new `htm` package from npm, check its integrity hash, and copy
`preact/standalone.module.js` here as `htm-preact.js`.
