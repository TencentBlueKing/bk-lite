def normalize_unix_line_endings(text: str) -> str:
    """Canonicalize CRLF and bare CR for scripts executed with Unix line endings."""
    return text.replace("\r\n", "\n").replace("\r", "\n")
