"""Configuration helpers for browser cross-origin requests."""

from urllib.parse import urlsplit


def normalize_cors_origins(value: str) -> list[str]:
    """Normalize comma-separated origins, accepting bare hosted domains."""
    origins: list[str] = []
    seen: set[str] = set()

    for item in value.split(","):
        origin = item.strip().rstrip("/")
        if not origin:
            continue
        if not origin.startswith(("http://", "https://")):
            origin = f"https://{origin}"

        if any(character.isspace() for character in origin):
            raise ValueError("CORS origins must not contain whitespace.")

        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(f"Invalid CORS origin: {item.strip()}")

        normalized = f"{parsed.scheme}://{parsed.netloc}"
        if normalized not in seen:
            seen.add(normalized)
            origins.append(normalized)

    return origins
