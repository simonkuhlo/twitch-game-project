# Working with the sandbox

`uv run tgame sandbox` starts a second instance with demo data that can't touch the live game: what it isolates and all its options are in [Command line → `tgame sandbox`](../guide/cli.md#tgame-sandbox). Use it to look at a page you are changing, to take screenshots, or to try a migration on a copy of real data (`--real-data`).

## Start and log in

1. `uv run tgame sandbox`. It keeps running, so use a terminal of its own (or run it in the background). It is ready when it prints its addresses.
2. Open http://localhost:8192/admin and click **Continue as Admin**. For a player's view, log out and log in as `Alice`, `Bob` or another [demo player](../../features/cards/docs/development.md#demo-data).
3. **Ctrl+C** stops it and deletes its data. Python code is loaded once, so restart it after changing some. Pages, scripts and styles are read from the source folder: reload the browser.

## The main pages

| Page | Address |
|------|---------|
| Manager: dashboard | http://localhost:8191/ |
| Manager: settings | http://localhost:8191/settings |
| Admin area: players | http://localhost:8192/admin/players |
| Admin area: one player | http://localhost:8192/admin/players/dev-Alice |
| Admin area: card catalog | http://localhost:8192/admin/f/cards/catalog |
| Admin area: balancing | http://localhost:8192/admin/f/cards/balance |
| Admin area: simulators | http://localhost:8192/admin/f/cards/simulators |
| A player's cards | http://localhost:8192/f/cards/ |
| Overlay | http://localhost:8190/?debug (play something from the simulators) |

## Screenshots with a script

Playwright is installed for the [browser tests](architecture.md#testing). With the sandbox running, save this outside the repository, e.g. as `shots.py`, and run `uv run python <path>/shots.py`:

```python
from playwright.sync_api import sync_playwright

BASE = "http://localhost:8192"
PAGES = ["/admin/players", "/admin/players/dev-Alice", "/admin/f/cards/catalog"]

with sync_playwright() as playwright:
    page = playwright.chromium.launch().new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{BASE}/admin")
    page.get_by_role("button", name="Continue as Admin").click()
    page.locator(".who").wait_for()
    for number, path in enumerate(PAGES, start=1):
        page.goto(BASE + path)
        page.wait_for_load_state("networkidle")
        page.screenshot(path=f"page-{number}.png", full_page=True)
```

The images land in the current directory; don't commit them, and never publish screenshots made with `--real-data`: they show real players' names.
