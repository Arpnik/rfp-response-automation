"""File names that come from outside (uploads, email attachments) are untrusted: clean them once at the edge."""

import re

MAX_NAME_LENGTH = 200


def safe_file_name(name: str | None, default: str = "upload") -> str:
    """The bare file name: no folders, no control or bidi characters (CR/LF would let a name forge log lines),
    no leading dots, at most MAX_NAME_LENGTH characters (extension kept)."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = "".join(ch for ch in base if ch.isprintable()).strip().lstrip(".")
    if len(base) > MAX_NAME_LENGTH:
        stem, dot, ext = base.rpartition(".")
        ext = ext[:20] if dot and stem else ""
        base = base[: MAX_NAME_LENGTH - len(ext) - 1].rstrip() + ("." + ext if ext else "")
    return base or default
