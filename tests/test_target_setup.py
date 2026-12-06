"""Tests for scripts/target_setup.py (audit-target-setup skill helper)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import target_setup as ts  # noqa: E402


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def origin(tmp_path):
    repo = tmp_path / "origin"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    files = {
        "go.mod": "module x\n",
        "cmd/server/main.go": "package main\n",
        "internal/auth/login.go": "package auth\n",
        "internal/auth/login_test.go": "package auth\n",
        "internal/payment/pay.go": "package payment\n",
        "api/handler.go": "package api\n",
        "tests/e2e_test.go": "package tests\n",
        "docs/design.md": "# d\n",
        "vendor/lib/lib.go": "package lib\n",
        "web/app.ts": "export {}\n",
    }
    for p, c in files.items():
        f = repo / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(c)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "v1")
    first = _git(repo, "rev-parse", "HEAD")
    _git(repo, "tag", "light-v1")
    _git(repo, "tag", "-a", "v1.0.0", "-m", "release")
    (repo / "internal/payment/refund.go").write_text("package payment\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "v2")
    second = _git(repo, "rev-parse", "HEAD")
    _git(repo, "branch", "release", first)
    return {"path": str(repo), "first": first, "second": second}


def test_resolve_ref_variants(origin):
    r = origin["path"]
    assert ts.resolve_ref(r, None) == {"type": "branch", "label": "main", "commit": origin["second"]}
    assert ts.resolve_ref(r, "release")["commit"] == origin["first"]
    assert ts.resolve_ref(r, "v1.0.0") == {"type": "tag", "label": "v1.0.0", "commit": origin["first"]}
    assert ts.resolve_ref(r, "light-v1")["commit"] == origin["first"]
    assert ts.resolve_ref(r, origin["first"][:10])["type"] == "commit"
    with pytest.raises(RuntimeError, match="not found"):
        ts.resolve_ref(r, "nope")


def test_workspace_clone_reuse_switch_and_conflict(origin, tmp_path):
    ws = tmp_path / "ws"
    assert ts.ensure_workspace(origin["path"], origin["first"], ws) == origin["first"]
    # reuse + switch commit on the same remote
    assert ts.ensure_workspace(origin["path"], origin["second"], ws) == origin["second"]
    # a different repository in the workspace is refused, not overwritten
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    with pytest.raises(RuntimeError, match="different repository"):
        ts.ensure_workspace(str(other), origin["first"], ws)
    # local changes block a commit switch
    (ws / "api/handler.go").write_text("changed\n")
    with pytest.raises(RuntimeError, match="local changes"):
        ts.ensure_workspace(origin["path"], origin["first"], ws)


def test_norm_remote_equivalence():
    a = ts._norm_remote("git@github.com:Org/Repo.git")
    assert a == ts._norm_remote("https://github.com/Org/Repo")
    assert a == ts._norm_remote("ssh://git@github.com/Org/Repo.git")
    assert a == ts._norm_remote("https://user@github.com/org/repo/")


def test_analyze_components(origin, tmp_path):
    ws = tmp_path / "ws"
    ts.ensure_workspace(origin["path"], origin["second"], ws)
    res = ts.analyze(ws)
    assert res["primary_language"] == "Go"
    comps = {c["path"]: c for c in res["components"]}
    assert comps["internal/auth/"]["suggested"] == "in_scope"
    assert comps["internal/auth/"]["source_files"] == 1 and comps["internal/auth/"]["test_files"] == 1
    assert comps["internal/payment/"]["source_files"] == 2
    assert comps["cmd/server/"]["suggested"] == "in_scope"
    assert comps["api/"]["suggested"] == "in_scope"
    for out in ("tests/", "vendor/"):
        assert comps[out]["suggested"] == "out_of_scope"


def test_inspect_writes_target_info(origin, tmp_path, capsys):
    out = tmp_path / "out"
    rc = ts.main(["inspect", "--repo", origin["path"], "--ref", "v1.0.0",
                  "--output-dir", str(out), "--workspace", str(tmp_path / "ws"),
                  "--write", "--layer", "application"])
    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    info = json.loads((out / "TARGET_INFO.json").read_text())
    assert info == printed["target_info"]
    assert info["target_commit"] == origin["first"]
    assert info["target_commit_short"] == origin["first"][:8]
    assert info["target_ref_type"] == "tag" and info["target_ref_label"] == "v1.0.0"
    assert info["target_language"] == "Go" and info["target_layer"] == "application"
    assert info["project_name"] == "origin"


def test_inspect_without_write_leaves_files(origin, tmp_path, capsys):
    out = tmp_path / "out"
    assert ts.main(["inspect", "--repo", origin["path"], "--output-dir", str(out),
                    "--workspace", str(tmp_path / "ws")]) == 0
    assert not (out / "TARGET_INFO.json").exists()


def test_inspect_bad_ref_exit_code(origin, tmp_path, capsys):
    rc = ts.main(["inspect", "--repo", origin["path"], "--ref", "missing",
                  "--output-dir", str(tmp_path / "o"), "--workspace", str(tmp_path / "ws")])
    assert rc == 2
    assert "not found" in capsys.readouterr().err


def test_check_scope(origin, tmp_path, capsys):
    out = tmp_path / "out"
    out.mkdir()
    ws = tmp_path / "ws"
    ts.ensure_workspace(origin["path"], origin["second"], ws)
    args = ["check-scope", "--output-dir", str(out), "--workspace", str(ws)]

    assert ts.main(args) == 1  # missing file
    capsys.readouterr()

    (out / "BUG_BOUNTY_SCOPE.json").write_text(json.dumps({
        "program_name": "p",
        "in_scope": ["internal/auth/", "internal/pay*/*.go", "api/handler.go",
                     "nonexistent/", "Login and session handling"],
        "severity_classification": {"HIGH": {"description": "x"}},
    }))
    assert ts.main(args) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["ok"] and res["errors"] == []
    assert len(res["warnings"]) == 1 and "nonexistent/" in res["warnings"][0]

    (out / "BUG_BOUNTY_SCOPE.json").write_text(json.dumps({"in_scope": []}))
    assert ts.main(args) == 1
    errs = json.loads(capsys.readouterr().out)["errors"]
    assert any("program_name" in e for e in errs)
    assert any("in_scope" in e for e in errs)
    assert any("severity_classification" in e for e in errs)


# ---------------------------------------------------------------------------
# gh access (GitHub via `gh auth login`)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("repo,expected", [
    ("acme/payment-api", ("github.com", "acme", "payment-api")),
    ("acme/payment-api.git", ("github.com", "acme", "payment-api")),
    ("https://github.com/acme/payment-api", ("github.com", "acme", "payment-api")),
    ("https://github.example.com/acme/payment-api.git", ("github.example.com", "acme", "payment-api")),
    ("git@github.example.com:acme/payment-api.git", ("github.example.com", "acme", "payment-api")),
    ("ssh://git@github.com/acme/payment-api.git", ("github.com", "acme", "payment-api")),
])
def test_parse_github(repo, expected, monkeypatch):
    monkeypatch.delenv("GH_HOST", raising=False)
    assert ts.parse_github(repo) == expected


def test_parse_github_rejects_local_paths():
    assert ts.parse_github("/tmp/x/origin") is None
    assert ts.parse_github("./repo") is None


def test_shorthand_uses_gh_host(monkeypatch):
    monkeypatch.setenv("GH_HOST", "github.example.com")
    assert ts.parse_github("acme/api")[0] == "github.example.com"


def test_choose_via(monkeypatch):
    monkeypatch.setattr(ts, "gh_logged_in", lambda host: host == "github.com")
    assert ts.choose_via("acme/api") == "gh"
    assert ts.choose_via("https://github.com/acme/api") == "gh"
    assert ts.choose_via("https://github.example.com/acme/api") == "git"  # gh not logged in there
    assert ts.choose_via("/tmp/local/repo") == "git"
    assert ts.choose_via("https://github.com/acme/api", "git") == "git"
    with pytest.raises(RuntimeError, match="gh auth login"):
        ts.choose_via("https://github.example.com/acme/api", "gh")
    with pytest.raises(RuntimeError, match="not a GitHub"):
        ts.choose_via("/tmp/local/repo", "gh")
    monkeypatch.setattr(ts, "gh_logged_in", lambda host: False)
    with pytest.raises(RuntimeError, match="shorthand"):
        ts.choose_via("acme/api")


class FakeGh:
    """Stand-in for `gh api` with a tiny GitHub."""

    def __init__(self):
        self.calls = []
        self.default_branch = "main"
        self.commits = {"main": "a" * 40, "v1.2.0": "b" * 40, "release%2F1.x": "c" * 40,
                        "abc1234": "abc1234" + "0" * 33}
        self.tags = {"v1.2.0"}

    def __call__(self, *args, host=None):
        self.calls.append((args, host))
        assert args[0] == "api" and args[1] == "--hostname"
        path = args[3]
        if path == "repos/acme/api":
            return self.default_branch + "\n"
        if path.startswith("repos/acme/api/commits/"):
            ref = path.rsplit("/", 1)[1]
            if ref in self.commits:
                return self.commits[ref] + "\n"
            raise RuntimeError("HTTP 422: No commit found")
        if path.startswith("repos/acme/api/git/ref/tags/"):
            if path.split("tags/", 1)[1] in self.tags:
                return "refs/tags/x\n"
            raise RuntimeError("HTTP 404")
        raise AssertionError(path)


def test_gh_resolve_ref(monkeypatch):
    fake = FakeGh()
    monkeypatch.setattr(ts, "_gh", fake)
    repo = "https://github.example.com/acme/api"
    assert ts.resolve_ref(repo, None, "gh") == {"type": "branch", "label": "main", "commit": "a" * 40}
    assert ts.resolve_ref(repo, "v1.2.0", "gh") == {"type": "tag", "label": "v1.2.0", "commit": "b" * 40}
    assert ts.resolve_ref(repo, "release/1.x", "gh")["type"] == "branch"  # slash is URL-encoded
    assert ts.resolve_ref(repo, "abc1234", "gh")["type"] == "commit"
    with pytest.raises(RuntimeError, match="not found"):
        ts.resolve_ref(repo, "nope", "gh")
    assert all(host == "github.example.com" for _, host in fake.calls)


def test_gh_clone_path(origin, tmp_path, monkeypatch):
    """`gh repo clone` is used for the clone; checkout/rev-parse stay on git."""
    seen = []

    def fake_gh(*args, host=None):
        seen.append(args)
        assert args[:2] == ("repo", "clone") and "--no-checkout" in args
        # Simulate gh cloning: do the real clone from the local fixture.
        subprocess.run(["git", "clone", "--quiet", "--no-checkout", origin["path"], args[3]], check=True)
        return ""

    monkeypatch.setattr(ts, "_gh", fake_gh)
    head = ts.ensure_workspace("acme/api", origin["first"], tmp_path / "ws", via="gh")
    assert head == origin["first"] and seen and seen[0][2] == "acme/api"


def test_checkout_subcommand(origin, tmp_path, capsys):
    out = tmp_path / "out"
    out.mkdir()
    (out / "TARGET_INFO.json").write_text(json.dumps(
        {"target_repo": origin["path"], "target_commit": origin["first"]}))
    ws = tmp_path / "ws"
    assert ts.main(["checkout", "--output-dir", str(out), "--workspace", str(ws)]) == 0
    assert json.loads(capsys.readouterr().out)["commit"] == origin["first"]
    # switch commit when TARGET_INFO changes
    (out / "TARGET_INFO.json").write_text(json.dumps(
        {"target_repo": origin["path"], "target_commit": origin["second"]}))
    assert ts.main(["checkout", "--output-dir", str(out), "--workspace", str(ws)]) == 0
    assert json.loads(capsys.readouterr().out)["commit"] == origin["second"]
