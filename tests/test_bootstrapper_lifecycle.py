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
Everything is offline: no ``uv init``, no network, no scaffolding.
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
