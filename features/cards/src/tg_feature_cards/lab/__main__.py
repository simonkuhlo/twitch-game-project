"""``uv run tgame-combat-lab``: starts the combat lab and opens its page."""

import argparse
import asyncio
import logging
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from fastapi import FastAPI

from tg_feature_cards import feature
from tg_feature_cards.lab.fights import FIGHTS, load_fights
from tg_feature_cards.lab.look import STANDARD, Look, template_of
from tg_feature_cards.lab.server import HOST, create_lab
from tg_feature_cards.library import CollectionLibrary, assemble, load_enabled
from tg_runtime import ConfigError, ConfigStore, EmbeddedServer


async def serve(app: FastAPI, port: int, *, browse: bool) -> None:
    async with EmbeddedServer(app, host=HOST, port=port, graceful_timeout=1) as server:
        url = f"http://{HOST}:{server.port}/"
        print(f"Combat lab at {url} (stop with Ctrl+C)")
        if browse:
            webbrowser.open(url)
        await server.wait()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tgame-combat-lab",
        description="Design what the duel replay looks like, with the enabled collections.",
    )
    parser.add_argument("--config", type=Path, default=Path("config"), help="config folder")
    parser.add_argument("--data", type=Path, default=Path("data"), help="data folder")
    parser.add_argument(
        "--assets", type=Path, default=Path("assets"), help="folder with your own assets"
    )
    parser.add_argument("--fights", type=Path, default=FIGHTS, help="the fights to show")
    parser.add_argument("--port", type=int, default=8095)
    parser.add_argument("--no-browser", action="store_true", help="don't open the page")
    parser.add_argument(
        "--standard",
        action="store_true",
        help="for development: write the game's standard look after a change in lab/look/",
    )
    args = parser.parse_args(argv)
    if args.standard:
        STANDARD.write_text(template_of(Look()), encoding="utf-8", newline="\n")
        print(f"Wrote {STANDARD}")
        return 0
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    try:
        loaded = feature.load(ConfigStore(args.config), data_dir=args.data)
        enabled = load_enabled(CollectionLibrary(loaded.files_dir), loaded.settings.collections)
        game = assemble(loaded.settings, loaded.triggers("open_pack"), enabled).game
    except ConfigError as error:
        print(error, file=sys.stderr)
        return 2
    if game is None:
        print("No enabled collection has a character: nothing to show.", file=sys.stderr)
        return 2
    app = create_lab(
        game,
        load_fights(game, args.fights),
        assets_dir=loaded.assets_dir,
        override_dir=args.assets,
        served_folders=dict(loaded.served_folders),
    )
    try:
        asyncio.run(serve(app, args.port, browse=not args.no_browser))
    except KeyboardInterrupt:
        pass
    except OSError as error:
        print(f"Can't use port {args.port}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
