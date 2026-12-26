"""What duels read from chat."""


def target_login(user_input: str | None) -> str | None:
    """``"@Bob some words"`` → ``"bob"``; nothing → ``None`` (an open challenge)."""
    words = (user_input or "").split()
    if not words:
        return None
    return words[0].removeprefix("@").lower() or None
