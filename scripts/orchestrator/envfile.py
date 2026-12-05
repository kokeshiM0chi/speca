"""Minimal ``.env`` loader for ``scripts/run_phase.py``.

Lets operators keep runtime settings (``ORCHESTRATOR_RUNNER``,
``OPENAI_API_KEY``, ``SPECA_02C_RESOLUTION``, ...) in a file instead of
exporting them by hand. No third-party dependency: the format is the common
subset of dotenv syntax.

Supported syntax::

    # comment
    KEY=value
    export KEY=value
    KEY="value with spaces"      # quotes are stripped; \\n etc. expanded in "..."
    KEY='literal $value'
    KEY=value # trailing comment (only when preceded by whitespace, unquoted)

Precedence: a variable already present in the process environment always
wins over the file (so ``FOO=x uv run ...`` still overrides ``.env``).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


def _unquote(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == "'":
        return raw[1:-1]
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), "\\" + m.group(1)), raw[1:-1])
    if raw[:1] in ("'", '"'):
        # Opening quote with trailing comment: KEY="a b"  # note
        quote = raw[0]
        end = raw.find(quote, 1)
        if end != -1:
            return _unquote(raw[: end + 1])
    # Unquoted: strip an inline comment introduced by whitespace + '#'.
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse *path* into a dict. Raises ``ValueError`` on a malformed line."""
    values: dict[str, str] = {}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export "):].lstrip()
        key, sep, value = stripped.partition("=")
        key = key.strip()
        if not sep or not _KEY_RE.match(key):
            raise ValueError(f"{path}:{lineno}: expected KEY=value, got {line!r}")
        values[key] = _unquote(value)
    return values


def load_env_file(path: Path, *, override: bool = False) -> list[str]:
    """Load *path* into ``os.environ``. Returns the keys actually applied."""
    applied: list[str] = []
    for key, value in parse_env_file(path).items():
        if override or key not in os.environ:
            os.environ[key] = value
            applied.append(key)
    return applied


def resolve_env_file(argv: list[str], cwd: Path | None = None) -> tuple[Path | None, bool]:
    """Decide which env file to load.

    Returns ``(path, explicit)``. Order: ``--env-file PATH`` (or
    ``--env-file=PATH``) > ``SPECA_ENV_FILE`` > ``<cwd>/.env`` if it exists.
    ``--no-env-file`` disables loading. An explicitly requested file that
    does not exist is returned anyway so the caller can fail loudly.
    """
    if "--no-env-file" in argv:
        return None, False
    for i, arg in enumerate(argv):
        if arg == "--env-file" and i + 1 < len(argv):
            return Path(argv[i + 1]), True
        if arg.startswith("--env-file="):
            return Path(arg.split("=", 1)[1]), True
    if env := os.environ.get("SPECA_ENV_FILE", "").strip():
        return Path(env), True
    default = (cwd or Path.cwd()) / ".env"
    return (default, False) if default.is_file() else (None, False)
