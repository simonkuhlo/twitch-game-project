# Twitch game project

Viewers play a game on stream through Twitch channel points and chat; OBS scenes decide which
game scenario is active. See [docs/mvp-plan.md](docs/mvp-plan.md) for architecture, decisions
and milestones.

## Development

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/). If `uv` isn't on your PATH,
`python -m uv` works the same way.

```powershell
uv sync                 # create .venv and install all workspace packages + dev tools
uv run pytest           # tests
uv run ruff check .     # lint
uv run ruff format .    # format
uv run pyright          # strict type checking
```

## Layout

- `packages/contracts` (`tg_contracts`): message base types and event/command schemas
- `packages/runtime` (`tg_runtime`): event bus protocol and in-memory implementation
- `services/` (from milestone 1): game, overlay, OBS/Twitch gateways, manager
