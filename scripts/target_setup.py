#!/usr/bin/env python3
"""Deterministic helper for the audit-target-setup skill.

Subcommands
-----------
inspect --repo URL [--ref REF] [--output-dir DIR] [--workspace DIR] [--write]
        [--via auto|gh|git] [--project-name NAME] [--description TEXT]
        [--layer LAYER] [--language LANG]
    Resolve REF (branch / tag / commit; default: the remote's default branch)
    to a full commit SHA, clone/reuse the target into the workspace
    (default: target_workspace) at that commit, and print a JSON analysis
    (resolved ref, languages, directory candidates for in/out of scope).
    With --write, also write <output-dir>/TARGET_INFO.json.

checkout [--output-dir DIR] [--workspace DIR] [--via auto|gh|git]
    Make the workspace match <output-dir>/TARGET_INFO.json (clone or switch
    to target_commit). Used by run_kokeshi.sh.

check-scope [--output-dir DIR] [--workspace DIR]
    Validate <output-dir>/BUG_BOUNTY_SCOPE.json: required keys, non-empty
    in_scope / severity_classification, and that in_scope path entries exist
    in the workspace. Exit 1 on errors, 0 otherwise (warnings printed).

Output dir resolution: --output-dir > SPECA_OUTPUT_DIR (shell or .env) > outputs.

GitHub access (--via, default $SPECA_TARGET_VIA or auto): ``gh`` resolves refs with ``gh api`` and clones with
``gh repo clone`` using the user's ``gh auth login`` session (github.com or
GitHub Enterprise); ``git`` uses ``git ls-remote`` / ``git clone`` with the
user's git credentials. ``auto`` (default) uses gh when the repository is on
a GitHub host and gh is logged in to that host, otherwise git. The repository
may be given as a URL (https / ssh) or as OWNER/REPO (host: $GH_HOST or
github.com).
"""

from __future__ import annotations

import argparse
import collections
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")

LANG_BY_EXT = {
    ".go": "Go", ".rs": "Rust", ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".java": "Java",
    ".kt": "Kotlin", ".kts": "Kotlin", ".scala": "Scala", ".c": "C", ".h": "C",
    ".cc": "C++", ".cpp": "C++", ".cxx": "C++", ".hpp": "C++", ".cs": "C#",
    ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".m": "Objective-C",
    ".sol": "Solidity", ".vy": "Vyper", ".move": "Move", ".dart": "Dart",
    ".ex": "Elixir", ".exs": "Elixir", ".erl": "Erlang", ".hs": "Haskell",
    ".lua": "Lua", ".sql": "SQL",
}

# Directory names that are usually not production code.
OUT_OF_SCOPE_NAMES = {
    "test", "tests", "__tests__", "testdata", "testing", "e2e", "integration_tests",
    "spec", "specs", "fixtures", "mocks", "mock", "docs", "doc", "documentation",
    "examples", "example", "samples", "sample", "demo", "vendor", "third_party",
    "thirdparty", "external", "node_modules", "build", "dist", "out", "target",
    "bin", "generated", "gen", "benchmarks", "bench", "scripts", "tools", "hack",
    "deploy", "deployments", "ci", ".github", ".circleci", "migrations_test",
}
TEST_FILE_RE = re.compile(
    r"(^|/)(test_[^/]+|[^/]+_test\.[a-z]+|[^/]+\.test\.[a-z]+|[^/]+\.spec\.[a-z]+|[^/]+Test\.(java|kt|cs))$"
)
# Roots whose children are the meaningful components.
CONTAINER_DIRS = {"src", "internal", "pkg", "app", "apps", "lib", "libs", "packages",
                  "services", "modules", "cmd", "crates", "components"}


def _load_dotenv() -> None:
    """Load .env (or $SPECA_ENV_FILE) without overriding the shell, like run_phase.py."""
    env_file = Path(os.environ.get("SPECA_ENV_FILE", REPO_ROOT / ".env"))
    if env_file.is_file():
        from orchestrator.envfile import load_env_file
        load_env_file(env_file)


def _output_root(cli: str | None) -> Path:
    if cli:
        return Path(cli)
    return Path(os.environ.get("SPECA_OUTPUT_DIR", "outputs") or "outputs")


def _git(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


# ---------------------------------------------------------------------------
# GitHub / gh support
# ---------------------------------------------------------------------------

# GitHub owners start with an alphanumeric (so ./x and ../x are never shorthand).
_SHORTHAND_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9_.-]+?)(?:\.git)?$")
_GH_CREDENTIAL = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]


def parse_github(repo: str) -> tuple[str, str, str] | None:
    """Return (host, owner, name) for OWNER/REPO, https or ssh GitHub-style URLs."""
    r = repo.strip()
    m = _SHORTHAND_RE.match(r)
    if m and "://" not in r and ":" not in r and not Path(r).exists():
        return (os.environ.get("GH_HOST") or "github.com", m.group(1), m.group(2))
    m = re.match(r"^(?:https?|ssh)://(?:[^@/]+@)?([^/:]+)(?::\d+)?/([^/]+)/([^/]+?)(?:\.git)?/?$", r)
    if not m:
        m = re.match(r"^[^@/]+@([^:/]+):([^/]+)/([^/]+?)(?:\.git)?/?$", r)
    if m:
        return (m.group(1).lower(), m.group(2), m.group(3))
    return None


def _gh(*args: str, host: str | None = None) -> str:
    env = dict(os.environ)
    if host:
        env["GH_HOST"] = host
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {(proc.stderr or proc.stdout).strip()}")
    return proc.stdout


def gh_logged_in(host: str) -> bool:
    if not shutil.which("gh"):
        return False
    proc = subprocess.run(["gh", "auth", "status", "--hostname", host],
                          capture_output=True, text=True)
    return proc.returncode == 0


def choose_via(repo: str, via: str = "auto") -> str:
    gh_repo = parse_github(repo)
    if via == "git":
        if gh_repo and _SHORTHAND_RE.match(repo.strip()) and "://" not in repo:
            raise RuntimeError("OWNER/REPO shorthand needs --via gh (or pass a full URL)")
        return "git"
    if via == "gh":
        if not gh_repo:
            raise RuntimeError(f"--via gh: {repo!r} is not a GitHub repository URL or OWNER/REPO")
        if not gh_logged_in(gh_repo[0]):
            raise RuntimeError(
                f"gh is not installed or not logged in to {gh_repo[0]}: run "
                f"`gh auth login --hostname {gh_repo[0]}`")
        return "gh"
    if gh_repo and gh_logged_in(gh_repo[0]):
        return "gh"
    if gh_repo and _SHORTHAND_RE.match(repo.strip()) and "://" not in repo:
        raise RuntimeError(
            f"{repo!r} is OWNER/REPO shorthand but gh is not logged in to {gh_repo[0]}: "
            f"run `gh auth login --hostname {gh_repo[0]}` or pass a full git URL")
    return "git"


def gh_resolve_ref(repo: str, ref: str | None) -> dict:
    host, owner, name = parse_github(repo)  # type: ignore[misc]
    base = f"repos/{owner}/{name}"
    if not ref:
        branch = _gh("api", "--hostname", host, base, "--jq", ".default_branch", host=host).strip()
        sha = _gh("api", "--hostname", host, f"{base}/commits/{urllib.parse.quote(branch, safe='')}",
                  "--jq", ".sha", host=host).strip()
        return {"type": "branch", "label": branch, "commit": sha}
    try:
        sha = _gh("api", "--hostname", host, f"{base}/commits/{urllib.parse.quote(ref, safe='')}",
                  "--jq", ".sha", host=host).strip()
    except RuntimeError as e:
        raise RuntimeError(
            f"ref {ref!r} not found on {owner}/{name} (branch, tag or commit SHA expected): {e}")
    if SHA_RE.match(ref.lower()):
        return {"type": "commit", "label": ref, "commit": sha}
    try:
        _gh("api", "--hostname", host, f"{base}/git/ref/tags/{ref}", "--jq", ".ref", host=host)
        kind = "tag"
    except RuntimeError:
        kind = "branch"
    return {"type": kind, "label": ref, "commit": sha}


def resolve_ref(repo: str, ref: str | None, via: str = "git") -> dict:
    """Resolve *ref* on *repo* to {'type', 'label', 'commit'} without cloning."""
    if via == "gh":
        return gh_resolve_ref(repo, ref)
    if ref and SHA_RE.match(ref.lower()):
        return {"type": "commit", "label": ref, "commit": ref.lower()}  # verified after clone
    if not ref:
        out = _git("ls-remote", "--symref", repo, "HEAD")
        branch, sha = None, None
        for line in out.splitlines():
            if line.startswith("ref: "):
                branch = line.split()[1].removeprefix("refs/heads/")
            elif line.endswith("\tHEAD"):
                sha = line.split()[0]
        if not sha:
            raise RuntimeError(f"could not resolve the default branch of {repo}")
        return {"type": "branch", "label": branch or "HEAD", "commit": sha}
    out = _git("ls-remote", repo, f"refs/heads/{ref}", f"refs/tags/{ref}", f"refs/tags/{ref}^{{}}")
    refs = dict(reversed(line.split("\t")) for line in out.splitlines() if "\t" in line)
    if f"refs/tags/{ref}^{{}}" in refs:  # annotated tag -> peeled commit
        return {"type": "tag", "label": ref, "commit": refs[f"refs/tags/{ref}^{{}}"]}
    if f"refs/tags/{ref}" in refs:
        return {"type": "tag", "label": ref, "commit": refs[f"refs/tags/{ref}"]}
    if f"refs/heads/{ref}" in refs:
        return {"type": "branch", "label": ref, "commit": refs[f"refs/heads/{ref}"]}
    raise RuntimeError(f"ref {ref!r} not found on {repo} (branch, tag or commit SHA expected)")


def _norm_remote(url: str) -> str:
    gh_repo = parse_github(url)
    if gh_repo:
        return f"{gh_repo[0]}/{gh_repo[1]}/{gh_repo[2]}".lower()
    u = url.strip().rstrip("/").removesuffix(".git")
    m = re.match(r"^(?:ssh://)?git@([^:/]+)[:/](.+)$", u)
    if m:
        return f"{m.group(1)}/{m.group(2)}".lower()
    return re.sub(r"^[a-z+]+://([^@/]+@)?", "", u).lower()


def ensure_workspace(repo: str, commit: str, workspace: Path, via: str = "git") -> str:
    """Clone or reuse *workspace* at *commit*. Returns the full HEAD SHA."""
    if (workspace / ".git").exists():
        origin = _git("remote", "get-url", "origin", cwd=workspace, check=False).strip()
        if _norm_remote(origin) != _norm_remote(repo):
            raise RuntimeError(
                f"{workspace}/ already holds a different repository ({origin}). "
                f"Remove it (rm -rf {workspace}) to switch targets."
            )
        head = _git("rev-parse", "HEAD", cwd=workspace).strip()
        if not head.startswith(commit):
            if _git("status", "--porcelain", cwd=workspace).strip():
                raise RuntimeError(f"{workspace}/ has local changes; refusing to switch commits.")
            cred = _GH_CREDENTIAL if via == "gh" and origin.startswith("http") else []
            _git(*cred, "fetch", "--quiet", "origin", cwd=workspace)
            _git("checkout", "--quiet", "--detach", commit, cwd=workspace)
    elif via == "gh":
        host = parse_github(repo)[0]  # type: ignore[index]
        _gh("repo", "clone", repo, str(workspace), "--", "--quiet", "--no-checkout", host=host)
        _git("checkout", "--quiet", "--detach", commit, cwd=workspace)
    else:
        _git("clone", "--quiet", "--no-checkout", repo, str(workspace))
        _git("checkout", "--quiet", "--detach", commit, cwd=workspace)
    return _git("rev-parse", "HEAD", cwd=workspace).strip()


def analyze(workspace: Path) -> dict:
    files = [f for f in _git("ls-files", cwd=workspace).splitlines() if f]
    lang_counts: collections.Counter[str] = collections.Counter()
    comp_src: collections.Counter[str] = collections.Counter()
    comp_test: collections.Counter[str] = collections.Counter()
    for f in files:
        lang = LANG_BY_EXT.get(PurePosixPath(f).suffix.lower())
        parts = PurePosixPath(f).parts
        if len(parts) == 1:
            comp = "(root files)"
        elif parts[0] in CONTAINER_DIRS and len(parts) > 2:
            comp = f"{parts[0]}/{parts[1]}/"
        else:
            comp = f"{parts[0]}/"
        if not lang:
            continue
        is_test = bool(TEST_FILE_RE.search(f)) or any(p.lower() in OUT_OF_SCOPE_NAMES for p in parts[:-1])
        (comp_test if is_test else comp_src)[comp] += 1
        if not is_test:
            lang_counts[lang] += 1

    components = []
    for comp in sorted(set(comp_src) | set(comp_test)):
        name = comp.rstrip("/").split("/")[-1].lower()
        excluded = name in OUT_OF_SCOPE_NAMES or (comp_src[comp] == 0 and comp_test[comp] > 0)
        components.append({
            "path": comp,
            "source_files": comp_src[comp],
            "test_files": comp_test[comp],
            "suggested": "out_of_scope" if excluded else "in_scope",
        })
    total = sum(lang_counts.values()) or 1
    return {
        "tracked_files": len(files),
        "languages": [{"language": k, "files": v, "share": round(v / total, 3)}
                      for k, v in lang_counts.most_common(8)],
        "primary_language": lang_counts.most_common(1)[0][0] if lang_counts else "",
        "components": components,
    }


def cmd_inspect(a: argparse.Namespace) -> int:
    out_root = _output_root(a.output_dir)
    workspace = Path(a.workspace)
    via = choose_via(a.repo, a.via)
    ref = resolve_ref(a.repo, a.ref, via)
    head = ensure_workspace(a.repo, ref["commit"], workspace, via)
    if not head.startswith(ref["commit"]):
        raise RuntimeError(f"checked out {head}, expected {ref['commit']}")
    ref["commit"] = head
    analysis = analyze(workspace)
    repo_name = _norm_remote(a.repo).split("/")[-1]
    target_info = {
        "project_name": a.project_name or repo_name,
        "target_repo": a.repo,
        "target_ref_type": ref["type"],
        "target_ref_label": ref["label"],
        "target_commit": head,
        "target_commit_short": head[:8],
        "target_language": a.language or analysis["primary_language"],
        "target_layer": a.layer or "",
        "description": a.description or "",
    }
    result = {
        "access": via,
        "output_dir": str(out_root),
        "workspace": str(workspace),
        "target_info": target_info,
        "analysis": analysis,
        "existing_files": {
            n: (out_root / n).is_file() for n in ("TARGET_INFO.json", "BUG_BOUNTY_SCOPE.json")
        },
    }
    if a.write:
        out_root.mkdir(parents=True, exist_ok=True)
        (out_root / "TARGET_INFO.json").write_text(
            json.dumps(target_info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        result["written"] = str(out_root / "TARGET_INFO.json")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def cmd_checkout(a: argparse.Namespace) -> int:
    out_root = _output_root(a.output_dir)
    info_path = out_root / "TARGET_INFO.json"
    try:
        info = json.loads(info_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise RuntimeError(f"cannot read {info_path}: {e}")
    repo, commit = info.get("target_repo", ""), info.get("target_commit", "")
    if not repo or not commit:
        raise RuntimeError(f"{info_path} needs target_repo and target_commit")
    via = choose_via(repo, a.via)
    head = ensure_workspace(repo, commit, Path(a.workspace), via)
    if not head.startswith(commit):
        raise RuntimeError(f"checked out {head}, expected {commit}")
    print(json.dumps({"ok": True, "access": via, "workspace": a.workspace,
                      "target_repo": repo, "commit": head}, ensure_ascii=False))
    return 0


def _scope_paths(value) -> list[str]:
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    if isinstance(value, dict):
        paths: list[str] = []
        for v in value.values():
            paths.extend(_scope_paths(v))
        return paths
    return []


def cmd_check_scope(a: argparse.Namespace) -> int:
    out_root = _output_root(a.output_dir)
    path = out_root / "BUG_BOUNTY_SCOPE.json"
    errors: list[str] = []
    warnings: list[str] = []
    try:
        scope = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(json.dumps({"ok": False, "errors": [f"{path} not found"]}, indent=2))
        return 1
    except json.JSONDecodeError as e:
        print(json.dumps({"ok": False, "errors": [f"{path}: invalid JSON: {e}"]}, indent=2))
        return 1
    if not isinstance(scope, dict):
        errors.append("top level must be a JSON object")
        scope = {}
    if not str(scope.get("program_name", "")).strip():
        errors.append("program_name is missing")
    in_scope = _scope_paths(scope.get("in_scope"))
    if not in_scope:
        errors.append("in_scope is missing or empty")
    sev = scope.get("severity_classification")
    if not isinstance(sev, dict) or not sev:
        errors.append("severity_classification is missing or empty (01e/04 need it)")
    workspace = Path(a.workspace)
    if workspace.is_dir() and in_scope:
        tracked = [f for f in _git("ls-files", cwd=workspace, check=False).splitlines() if f]
        for entry in in_scope:
            if " " in entry.strip() or not re.search(r"[/.*]", entry):
                continue  # prose description, not a path
            pat = entry.strip().lstrip("./")
            hit = any(
                f == pat or f.startswith(pat.rstrip("/") + "/") or fnmatch.fnmatch(f, pat)
                for f in tracked
            )
            if not hit:
                warnings.append(f"in_scope entry {entry!r} matches no tracked file in {workspace}/")
    elif not workspace.is_dir():
        warnings.append(f"{workspace}/ not found; in_scope paths not checked")
    print(json.dumps({"ok": not errors, "file": str(path), "errors": errors,
                      "warnings": warnings}, indent=2, ensure_ascii=False))
    return 0 if not errors else 1


def main(argv: list[str] | None = None) -> int:
    _load_dotenv()
    default_via = os.environ.get("SPECA_TARGET_VIA", "auto").strip() or "auto"
    if default_via not in ("auto", "gh", "git"):
        default_via = "auto"
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("inspect")
    i.add_argument("--repo", required=True)
    i.add_argument("--ref")
    i.add_argument("--output-dir")
    i.add_argument("--workspace", default="target_workspace")
    i.add_argument("--write", action="store_true")
    i.add_argument("--via", choices=["auto", "gh", "git"], default=default_via)
    i.add_argument("--project-name")
    i.add_argument("--description")
    i.add_argument("--layer")
    i.add_argument("--language")
    k = sub.add_parser("checkout")
    k.add_argument("--output-dir")
    k.add_argument("--workspace", default="target_workspace")
    k.add_argument("--via", choices=["auto", "gh", "git"], default=default_via)
    c = sub.add_parser("check-scope")
    c.add_argument("--output-dir")
    c.add_argument("--workspace", default="target_workspace")
    a = p.parse_args(argv)
    try:
        return {"inspect": cmd_inspect, "checkout": cmd_checkout,
                "check-scope": cmd_check_scope}[a.cmd](a)
    except RuntimeError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
