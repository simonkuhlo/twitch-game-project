"""The command line entry point."""

import io

from tg_manager.cli import safe_console


def test_safe_console_prints_what_the_code_page_cannot_show():
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    safe_console(stream)
    print("[chat] ⚔️ Alice 🏆", file=stream)
    stream.flush()
    assert raw.getvalue().decode("cp1252").startswith("[chat] \\u2694")
