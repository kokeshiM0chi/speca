"""Tests for Phase 01a local mode (directory of Markdown -> 01a_STATE.json)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from orchestrator.local_specs import (  # noqa: E402
    build_local_01a_state,
    discover_local_specs,
)
from orchestrator.schemas import Phase01aState  # noqa: E402


@pytest.fixture
def docs(tmp_path):
    root = tmp_path / "docs"
    (root / "design").mkdir(parents=True)
    (root / "requirements").mkdir()
    (root / "minutes").mkdir()
    (root / ".git").mkdir()
    (root / "design" / "auth.md").write_text("# 認証基盤 設計書\n\n本文", encoding="utf-8")
    (root / "requirements" / "req.markdown").write_text("no heading\n", encoding="utf-8")
    (root / "minutes" / "2026-01.md").write_text("# 議事録\n", encoding="utf-8")
    (root / "top.md").write_text("# Top\n", encoding="utf-8")
    (root / "image.png").write_bytes(b"\x89PNG")
    (root / ".hidden.md").write_text("# hidden\n", encoding="utf-8")
    (root / ".git" / "x.md").write_text("# git\n", encoding="utf-8")
    return root


def test_discover_default_include_skips_hidden(docs):
    rels = [p.as_posix() for p in discover_local_specs(docs)]
    assert rels == ["top.md", "design/auth.md", "minutes/2026-01.md", "requirements/req.markdown"]


def test_discover_include_exclude(docs):
    rels = [p.as_posix() for p in discover_local_specs(
        docs, include=("design/**", "requirements/*"), exclude=("**/*.markdown",))]
    assert rels == ["design/auth.md"]
    rels = [p.as_posix() for p in discover_local_specs(docs, exclude=("minutes/*",))]
    assert "minutes/2026-01.md" not in rels and "top.md" in rels


def test_build_state_snapshots_and_records(docs, tmp_path):
    out = tmp_path / "outputs"
    state_path, specs, changed = build_local_01a_state(docs, out)
    assert changed == []
    state = json.loads(state_path.read_text(encoding="utf-8"))
    Phase01aState.model_validate(state)  # stays a valid 01a contract

    auth = next(s for s in state["found_specs"] if s["url"] == "local://design/auth.md")
    assert auth["title"] == "認証基盤 設計書"
    assert Path(auth["local_path"]).read_text(encoding="utf-8").startswith("# 認証基盤")
    assert Path(auth["local_path"]).is_relative_to(out / "01a_local_specs")
    assert len(auth["sha256"]) == 64
    assert auth["source_path"] == str((docs / "design" / "auth.md").resolve())

    req = next(s for s in state["found_specs"] if s["url"].endswith("req.markdown"))
    assert req["title"] == "req"  # falls back to filename stem
    assert state["metadata"]["mode"] == "local"
    assert state["metadata"]["total_specs"] == 4


def test_changed_detection_and_snapshot_refresh(docs, tmp_path):
    out = tmp_path / "outputs"
    build_local_01a_state(docs, out)
    (docs / "design" / "auth.md").write_text("# 認証基盤 設計書\n\n改訂", encoding="utf-8")
    (docs / "top.md").unlink()
    _, specs, changed = build_local_01a_state(docs, out)
    assert changed == ["local://design/auth.md"]
    assert not (out / "01a_local_specs" / "top.md").exists()  # stale snapshot removed
    assert len(specs) == 3


def test_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        build_local_01a_state(tmp_path / "missing", tmp_path / "out")
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError):
        build_local_01a_state(tmp_path / "empty", tmp_path / "out")


def test_run_phase_01a_local_mode(docs, tmp_path):
    out = tmp_path / "outputs"
    env = {
        **os.environ,
        "SPECA_LOCAL_SPEC_DIR": str(docs),
        "SPECA_LOCAL_SPEC_EXCLUDE": "minutes/*",
        "SPECA_OUTPUT_DIR": str(out),
    }
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "run_phase.py"), "--phase", "01a",
         "--no-env-file", "--no-archive"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    state = json.loads((out / "01a_STATE.json").read_text(encoding="utf-8"))
    urls = [s["url"] for s in state["found_specs"]]
    assert urls == ["local://top.md", "local://design/auth.md", "local://requirements/req.markdown"]
