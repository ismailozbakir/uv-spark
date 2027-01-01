"""M-C lifecycle guard: rollback, preflight and retry behaviour of both entrypoints.

``tests/test_bootstrapper_parity.py`` proves the two bootstrappers emit identical
*file contents*. It says nothing about what happens when a scaffold fails halfway
through - which is exactly where the Windows rollback trap (audit H-A) hid:
``git add`` writes loose objects under ``.git/objects/`` with mode 0444, so a plain
``shutil.rmtree(..., ignore_errors=True)`` silently left the whole tree behind and
every retry then died with ``FileExistsError``. The remediation that run printed
was itself another ``ignore_errors=True`` call, so it exited 0 while deleting
nothing.

These tests drive the real ``_rollback_project_dir``/``main`` code paths and the
real PowerShell cleanup command against synthetic read-only ``.git`` trees.
Everything is offline: no network, no full scaffolds - the workspace-isolation
regression runs the real dependency-free ``uv init``/``uv sync`` pair, which
resolves without any registry access.
"""

from __future__ import annotations

import importlib.util
import inspect
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP_PY = ROOT / "bootstrap.py"
BOOTSTRAP_PS1 = ROOT / "bootstrap.ps1"

# bootstrap.ps1's rollback statement, extracted verbatim so these tests exercise
# the command that actually ships rather than a hand-written copy of it.
PS1_ROLLBACK_CMD = "Remove-Item -LiteralPath $ProjectDir -Recurse -Force"


@pytest.fixture(scope="module")
def bootstrap_module():
    """Import bootstrap.py once, without running main()."""
    spec = importlib.util.spec_from_file_location("bootstrap_lifecycle_under_test", BOOTSTRAP_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _make_readonly_git_tree(root: Path) -> Path:
    """Populate ``root/.git/objects/xx/<sha>`` the way ``git add`` does.

    ``git add`` stores staged blobs as loose objects with mode 0444. On Windows
    that clears the write bit and sets FILE_ATTRIBUTE_READONLY, which is what
    makes ``os.unlink`` raise ``PermissionError``.
    """
    objects = root / ".git" / "objects" / "ab"
    objects.mkdir(parents=True)
    blob = objects / "cd0000000000000000000000000000000000000"
    blob.write_bytes(b"loose blob content")
    blob.chmod(0o444)
    return root


def _find_powershell() -> str:
    """Return a PowerShell binary, failing hard on Windows instead of skipping."""
    for candidate in ("powershell", "pwsh"):
        found = shutil.which(candidate)
        if found:
            return found
    if os.name == "nt":
        pytest.fail(
            "the bootstrap.ps1 rollback guard needs PowerShell on Windows; "
            "refusing to report a silent pass"
        )
    pytest.skip("no PowerShell (powershell/pwsh) on this host for the ps1 rollback guard")
    raise AssertionError("unreachable")


def test_rollback_removes_readonly_git_objects(tmp_path: Path, bootstrap_module) -> None:
    """H-A: a read-only ``.git/objects`` tree must not survive the rollback."""
    project = tmp_path / "victim"
    project.mkdir()
    _make_readonly_git_tree(project)

    if os.name == "nt":
        # Prove the fixture is genuinely undeletable without attribute clearing.
        with pytest.raises(PermissionError):
            shutil.rmtree(project)
        assert project.exists()

    bootstrap_module._rollback_project_dir(project)
    assert not project.exists(), "rollback left the read-only .git tree behind"


def test_manual_cleanup_hint_actually_removes_the_tree(tmp_path: Path, bootstrap_module) -> None:
    """H-A: the printed remediation must not be another silent no-op."""
    project = tmp_path / "victim"
    project.mkdir()
    _make_readonly_git_tree(project)

    hint = bootstrap_module._manual_cleanup_command(project)
    result = subprocess.run(
        hint,
        shell=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, f"{hint!r} failed: {result.stderr}"
    assert not project.exists(), f"{hint!r} reported success but left the tree behind"


def test_failed_scaffold_leaves_no_project_dir(
    tmp_path: Path, bootstrap_module, monkeypatch: pytest.MonkeyPatch
) -> None:
    """H-2: a failure inside ``_scaffold_project`` must roll the directory away."""
    out_dir = tmp_path / "out"

    def _boom(args, platform_label, ci_matrix, base_dir, project_dir):
        project_dir.mkdir(parents=True, exist_ok=True)
        _make_readonly_git_tree(project_dir)
        (project_dir / "half-written.py").write_text("x = 1\n", encoding="utf-8")
        raise RuntimeError("injected mid-scaffold failure")

    monkeypatch.setattr(bootstrap_module, "_preflight_uv", lambda: None)
    monkeypatch.setattr(bootstrap_module, "_preflight_git_identity", lambda: None)
    monkeypatch.setattr(bootstrap_module, "_run", lambda cmd, *, cwd: None)
    monkeypatch.setattr(bootstrap_module, "_scaffold_project", _boom)

    with pytest.raises(RuntimeError, match="injected mid-scaffold failure"):
        bootstrap_module.main(["victim", "--output-dir", str(out_dir)])

    assert not (out_dir / "victim").exists(), "a failed scaffold left a project behind"

    # The name must be immediately reusable: main() rejects existing directories.
    monkeypatch.setattr(bootstrap_module, "_scaffold_project", lambda *a, **k: None)
    bootstrap_module.main(["victim", "--output-dir", str(out_dir)])


def test_ps1_rollback_deletes_readonly_git_objects(tmp_path: Path) -> None:
    """H-A: bootstrap.ps1's own cleanup must clear read-only ``.git`` objects."""
    powershell = _find_powershell()
    ps1 = BOOTSTRAP_PS1.read_text(encoding="utf-8")
    assert PS1_ROLLBACK_CMD in ps1, (
        "bootstrap.ps1 no longer contains the read-only-safe cleanup command "
        f"{PS1_ROLLBACK_CMD!r}; the H-A rollback guard is gone"
    )

    project = tmp_path / "victim"
    project.mkdir()
    _make_readonly_git_tree(project)

    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$ProjectDir = '{project}'; "
        f"{PS1_ROLLBACK_CMD} -ErrorAction SilentlyContinue; "
        "if (Test-Path -LiteralPath $ProjectDir) { 'STILL-EXISTS' } else { 'DELETED' }"
    )
    result = subprocess.run(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "DELETED" in result.stdout, result.stdout
    assert not project.exists()


def test_preflight_runs_before_any_directory_is_created(
    bootstrap_module,
) -> None:
    """L-B/L-K: uv and git are preflighted before the output directory exists."""
    main_src = inspect.getsource(bootstrap_module.main)
    assert "_preflight_uv()" in main_src, "bootstrap.py no longer preflights uv (L-K)"
    assert main_src.index("_preflight_uv()") < main_src.index("base_dir.mkdir(")
    assert main_src.index("_preflight_git_identity()") < main_src.index("base_dir.mkdir(")

    ps1 = BOOTSTRAP_PS1.read_text(encoding="utf-8")
    scaffold = ps1[ps1.index("# Scaffold") :]
    mkdir = scaffold.index("New-Item -ItemType Directory -Force -Path $BaseDir")
    assert scaffold.index("Assert-UvAvailable") < mkdir, (
        "ps1 creates -OutputDir before uv preflight"
    )
    assert scaffold.index("Assert-GitIdentity") < mkdir, (
        "ps1 creates -OutputDir before git preflight"
    )


def _build_parent_workspace_sandbox(root: Path) -> tuple[Path, bytes, bytes]:
    """Create ``root`` as a stand-in for a uv-workspace parent repo.

    Mirrors the uv-spark layout that triggered the workspace auto-discovery
    bug: a root ``pyproject.toml`` (uv treats an ancestor pyproject.toml as a
    workspace root while walking up from ``projects/<name>``) plus a tracked
    ``uv.lock``. Both carry sentinels so any parent mutation is byte-detectable.
    Returns ``(projects_dir, pyproject_bytes_before, uv_lock_bytes_before)``.
    """
    projects = root / "projects"
    projects.mkdir(parents=True)
    pyproject = root / "pyproject.toml"
    pyproject.write_text(
        "# PARENT-PYPROJECT-SENTINEL\n"
        '[project]\nname = "parent-repo"\nversion = "0.1.0"\n'
        'requires-python = ">=3.12"\ndependencies = []\n\n[tool.uv]\npackage = false\n',
        encoding="utf-8",
    )
    lock = root / "uv.lock"
    lock.write_text("# PARENT-LOCK-SENTINEL\n", encoding="utf-8")
    return projects, pyproject.read_bytes(), lock.read_bytes()


def test_scaffold_inside_parent_workspace_stays_isolated(
    tmp_path: Path, bootstrap_module, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Workspace auto-discovery regression: scaffolding inside a parent repo.

    uv discovers a workspace root by walking up from the working directory, so
    ``uv run bootstrap.py my-api`` inside uv-spark (whose root gained a
    pyproject.toml) used to make ``uv init``/``uv add`` register the new project
    as a workspace member ("Adding my-api as member of workspace ..."):
    .venv and uv.lock were created in the PARENT repo - polluting its
    pyproject.toml/uv.lock - while projects/my-api never got its own lock and
    the scaffold died on "uv.lock was not generated!".

    This guard drives the REAL main() path (real ``uv init`` through the real
    ``_run`` - which must inject UV_NO_WORKSPACE=1 - with only the template
    copying stubbed out for its lock/venv-generating core, so the test stays
    offline) inside a sandbox whose parent pyproject.toml/uv.lock carry
    sentinels, then proves the parent is byte-identical afterwards while the
    project owns an isolated uv.lock and .venv.
    """
    if shutil.which("uv") is None:
        pytest.fail(
            "the workspace-isolation regression guard needs uv on PATH; "
            "refusing to report a silent pass"
        )

    parent = tmp_path / "parent-repo"
    projects_dir, pyproject_before, lock_before = _build_parent_workspace_sandbox(parent)

    # An ambient UV_NO_WORKSPACE would mask a removal of _run()'s injection.
    monkeypatch.delenv("UV_NO_WORKSPACE", raising=False)
    monkeypatch.setattr(bootstrap_module, "_preflight_uv", lambda: None)
    monkeypatch.setattr(bootstrap_module, "_preflight_git_identity", lambda: None)

    def _isolation_scaffold(args, platform_label, ci_matrix, base_dir, project_dir):
        # The isolation-critical core of the real scaffold: ``uv add`` creates
        # the project's own .venv and uv.lock. ``uv sync`` is that step without
        # registry traffic (dependency-free project -> resolves offline).
        bootstrap_module._run(["uv", "sync"], cwd=project_dir)

    monkeypatch.setattr(bootstrap_module, "_scaffold_project", _isolation_scaffold)
    assert bootstrap_module.main(["iso-demo", "--output-dir", str(projects_dir)]) == 0

    project_dir = projects_dir / "iso-demo"
    lock = project_dir / "uv.lock"
    assert lock.is_file(), "the scaffolded project did not get its own uv.lock"
    lock_text = lock.read_text(encoding="utf-8")
    assert 'name = "iso-demo"' in lock_text, f"unexpected project lock:\n{lock_text}"
    assert (project_dir / ".venv").exists(), "the scaffolded project did not get its own .venv"

    # The parent workspace must be untouched, byte for byte ...
    assert (parent / "pyproject.toml").read_bytes() == pyproject_before, (
        "the scaffold mutated the parent pyproject.toml (workspace member pollution)"
    )
    assert (parent / "uv.lock").read_bytes() == lock_before, (
        "the scaffold overwrote the parent uv.lock (workspace member pollution)"
    )
    assert not (parent / ".venv").exists(), "the scaffold created a .venv in the parent workspace"
    known = {"projects", "pyproject.toml", "uv.lock"}
    leaked = sorted(entry.name for entry in parent.iterdir() if entry.name not in known)
    assert not leaked, f"the scaffold leaked {leaked} into the parent workspace root"


def test_missing_tool_guidance_matches_across_entrypoints() -> None:
    """L-C: both entrypoints must print identical remediation guidance."""
    spec = importlib.util.spec_from_file_location("bootstrap_msg_probe", BOOTSTRAP_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    ps1 = BOOTSTRAP_PS1.read_text(encoding="utf-8")

    assert module._UV_MISSING_HINT in ps1, "ps1 no longer prints bootstrap.py's uv hint"
    for line in module._GIT_IDENTITY_HINT.split("\n"):
        assert line in ps1, f"ps1 no longer prints this git-identity hint line: {line!r}"
