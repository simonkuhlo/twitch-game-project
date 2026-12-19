# Vendored libraries

Served to browsers at `/static/vendor/`. Checked in, so the player page needs no build step and
no download at runtime.

| File | What | Version | License | Source |
|------|------|---------|---------|--------|
| `htm-preact.js` | [htm](https://github.com/developit/htm) bundled with [Preact](https://preactjs.com/) 10 and its hooks, as one ES module (`preact/standalone.module.js` of the htm package) | htm 3.1.1 | htm: Apache-2.0 (`LICENSE-htm.txt`); Preact: MIT (`LICENSE-preact.txt`) | npm package `htm@3.1.1` (registry.npmjs.org, sha512 `983Vyg8N…AvxNQ==`) |

To update: download the new `htm` package from npm, check its integrity hash, and copy
`preact/standalone.module.js` here as `htm-preact.js`.
