"""Phase 01a local mode: build ``01a_STATE.json`` from a directory of Markdown.

Use case: design docs / requirement specs exported from internal systems
(e.g. pulled via an MCP server as Markdown) live under one root directory.
Instead of crawling URLs, Phase 01a enumerates that directory
deterministically (no LLM), snapshots every selected file into
``<output_root>/01a_local_specs/`` and records provenance (source path,
SHA-256, size) so a run can always answer "which documents, in which
version, went into this audit?".

Enabled by ``SPECA_LOCAL_SPEC_DIR``. File selection:

* ``SPECA_LOCAL_SPEC_INCLUDE`` — comma-separated globs relative to the root
  (default ``**/*.md,**/*.markdown``).
* ``SPECA_LOCAL_SPEC_EXCLUDE`` — comma-separated globs to drop (default none).

Hidden files/directories (``.git`` etc.) and symlinks are always skipped.
Phase 01b reads each spec from its snapshot via the ``local_path`` field.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

DEFAULT_INCLUDE = ("**/*.md", "**/*.markdown")
SNAPSHOT_DIRNAME = "01a_local_specs"
URL_SCHEME = "local://"


def _split_globs(raw: str | None, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    if raw is None or not raw.strip():
        return default
    return tuple(g.strip() for g in raw.split(",") if g.strip())


def _matches(rel: PurePosixPath, patterns: tuple[str, ...]) -> bool:
    for pat in patterns:
        if rel.match(pat):
            return True
        # PurePath.match("**/*.md") needs >=1 parent; also accept root-level files.
        if pat.startswith("**/") and rel.match(pat[3:]):
            return True
    return False


def _title_of(path: Path) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if s.startswith("# "):
                    return s[2:].strip()
    except OSError:
        pass
    return path.stem


def discover_local_specs(
    root: Path,
    include: tuple[str, ...] = DEFAULT_INCLUDE,
    exclude: tuple[str, ...] = (),
) -> list[Path]:
    """Return selected files under *root* (sorted, relative paths)."""
    selected: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            full = Path(dirpath) / name
            if full.is_symlink() or not full.is_file():
                continue
            rel = full.relative_to(root)
            rel_posix = PurePosixPath(rel.as_posix())
            if _matches(rel_posix, include) and not _matches(rel_posix, exclude):
                selected.append(rel)
    return selected


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_local_01a_state(
    root: Path,
    output_root: Path,
    include: tuple[str, ...] = DEFAULT_INCLUDE,
    exclude: tuple[str, ...] = (),
) -> tuple[Path, list[dict], list[str]]:
    """Snapshot selected docs and write ``01a_STATE.json``.

    Returns ``(state_path, specs, changed_urls)`` where *changed_urls* lists
    specs whose content hash differs from the previous local-mode state
    (01b resume keys on url, so those need ``--force`` to be re-extracted).
    """
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"SPECA_LOCAL_SPEC_DIR is not a directory: {root}")

    rels = discover_local_specs(root, include, exclude)
    if not rels:
        raise ValueError(
            f"No documents matched under {root} "
            f"(include={list(include)}, exclude={list(exclude)})"
        )

    state_path = output_root / "01a_STATE.json"
    previous: dict[str, str] = {}
    if state_path.is_file():
        try:
            old = json.loads(state_path.read_text(encoding="utf-8"))
            for s in old.get("found_specs", []):
                if isinstance(s, dict) and s.get("sha256"):
                    previous[s.get("url", "")] = s["sha256"]
        except (OSError, json.JSONDecodeError):
            pass

    snapshot_root = output_root / SNAPSHOT_DIRNAME
    if snapshot_root.exists():
        shutil.rmtree(snapshot_root)

    specs: list[dict] = []
    changed: list[str] = []
    for rel in rels:
        src = root / rel
        dst = snapshot_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        rel_posix = rel.as_posix()
        url = URL_SCHEME + rel_posix
        digest = _sha256(dst)
        if url in previous and previous[url] != digest:
            changed.append(url)
        specs.append({
            "url": url,
            "title": _title_of(dst),
            "status": "pending",
            "local_path": dst.as_posix(),
            "source_path": str(src),
            "sha256": digest,
            "size_bytes": dst.stat().st_size,
        })

    state = {
        "found_specs": specs,
        "metadata": {
            "mode": "local",
            "source_root": str(root),
            "include": list(include),
            "exclude": list(exclude),
            "snapshot_dir": snapshot_root.as_posix(),
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total_specs": len(specs),
        },
    }
    output_root.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return state_path, specs, changed


def build_from_env(output_root: Path) -> tuple[Path, list[dict], list[str]] | None:
    """Run local mode if ``SPECA_LOCAL_SPEC_DIR`` is set; else return None."""
    root = os.environ.get("SPECA_LOCAL_SPEC_DIR", "").strip()
    if not root:
        return None
    include = _split_globs(os.environ.get("SPECA_LOCAL_SPEC_INCLUDE"), DEFAULT_INCLUDE)
    exclude = _split_globs(os.environ.get("SPECA_LOCAL_SPEC_EXCLUDE"))
    return build_local_01a_state(Path(root).expanduser(), output_root, include, exclude)
