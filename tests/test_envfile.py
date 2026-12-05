"""Tests for the .env loader used by scripts/run_phase.py."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from orchestrator.envfile import load_env_file, parse_env_file, resolve_env_file  # noqa: E402


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / ".env"
    p.write_text(text, encoding="utf-8")
    return p


def test_parse_syntax_variants(tmp_path):
    p = _write(
        tmp_path,
        "# comment\n"
        "\n"
        "A=1\n"
        "export B=two\n"
        'C="has spaces"  # trailing\n'
        "D='lit $x # not comment'\n"
        "E=val # comment\n"
        "F=a#b\n"
        'G="x\\ny"\n'
        "H=\n",
    )
    assert parse_env_file(p) == {
        "A": "1",
        "B": "two",
        "C": "has spaces",
        "D": "lit $x # not comment",
        "E": "val",
        "F": "a#b",
        "G": "x\ny",
        "H": "",
    }


def test_malformed_line_raises(tmp_path):
    p = _write(tmp_path, "OK=1\nnot a pair\n")
    with pytest.raises(ValueError, match=":2:"):
        parse_env_file(p)


def test_shell_env_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("SPECA_T_KEEP", "shell")
    monkeypatch.delenv("SPECA_T_NEW", raising=False)
    p = _write(tmp_path, "SPECA_T_KEEP=file\nSPECA_T_NEW=file\n")
    applied = load_env_file(p)
    assert applied == ["SPECA_T_NEW"]
    assert os.environ["SPECA_T_KEEP"] == "shell"
    assert os.environ["SPECA_T_NEW"] == "file"
    monkeypatch.delenv("SPECA_T_NEW")


def test_resolve_order(tmp_path, monkeypatch):
    monkeypatch.delenv("SPECA_ENV_FILE", raising=False)
    assert resolve_env_file([], cwd=tmp_path) == (None, False)

    _write(tmp_path, "A=1\n")
    assert resolve_env_file([], cwd=tmp_path) == (tmp_path / ".env", False)

    monkeypatch.setenv("SPECA_ENV_FILE", "/x/from_env")
    assert resolve_env_file([], cwd=tmp_path) == (Path("/x/from_env"), True)

    assert resolve_env_file(["--env-file", "/x/flag"], cwd=tmp_path) == (Path("/x/flag"), True)
    assert resolve_env_file(["--env-file=/x/eq"], cwd=tmp_path) == (Path("/x/eq"), True)
    assert resolve_env_file(["--no-env-file"], cwd=tmp_path) == (None, False)
