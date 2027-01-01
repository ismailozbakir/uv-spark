"""M-4 guardrail: bootstrap.py and bootstrap.ps1 must stay in lockstep.

Both entrypoints scaffold projects from their own embedded template libraries
(Python string constants vs. PowerShell here-strings). This test proves the
two implementations still emit 100% byte-identical files across every UI
stack, every desktop release mode, both worker-pool flag values, and the
mobile MOBILE_FLET_TOML block - without running a single full scaffold.

Strategy: the PowerShell side loads the *template library prefix* of
bootstrap.ps1 (everything before its CLI-validation section - pure function
and here-string definitions, no side effects) in a real PowerShell process,
renders every template map exactly like the scaffolder does (Render-Tokens,
Write-Utf8NoBom's LF normalization, and the AGENTS.md / worker-pool file
copies) and dumps the result as JSON. The Python side imports bootstrap.py
and calls the same pure builders. Any drift fails the test with a diff.
"""

from __future__ import annotations

import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP_PY = ROOT / "bootstrap.py"
BOOTSTRAP_PS1 = ROOT / "bootstrap.ps1"

# bootstrap.ps1 keeps its CLI logic after this marker; everything before it is
# the side-effect-free template library the parity driver is allowed to run.
CLI_MARKER = "# CLI validation (mirrors bootstrap.py _parse_args)"

# Fixed scaffold context shared by both sides.
PKG_NAME = "parity-check"
PLATFORM_LABEL = "Windows, Linux, macOS"
CI_MATRIX = "[windows-latest, ubuntu-latest, macos-latest]"

UI_STACKS = ("none", "streamlit", "textual", "fastapi", "desktop", "mobile", "gradio")
DESKTOP_RELEASE_MODES = ("onefile", "onedir", "nuitka-onefile", "nuitka-onedir")

# Appended to the bootstrap.ps1 prefix: renders every (ui, release mode,
# worker-pool) combination the CLI can produce and writes one JSON payload.
# Must stay compatible with Windows PowerShell 5.1 (no ternary/?? operators).
_DRIVER_CODE = r"""
$script:Today = $env:PARITY_TODAY
$script:PkgName = "parity-check"
$script:PlatformLabel = "Windows, Linux, macOS"
$script:CiMatrix = "[windows-latest, ubuntu-latest, macos-latest]"

# Mirrors Write-Utf8NoBom: LF endings, exactly like the written files get.
$norm = {
    param($Text)
    return $Text.Replace("`r`n", "`n").Replace("`r", "`n")
}

$uis = @("none", "streamlit", "textual", "fastapi", "desktop", "mobile", "gradio")
$desktopModes = @("onefile", "onedir", "nuitka-onefile", "nuitka-onedir")
$wpFlags = @($true, $false)

$result = [ordered]@{}
foreach ($ui in $uis) {
    if ($ui -eq "desktop") { $modes = $desktopModes } else { $modes = @("onefile") }
    foreach ($mode in $modes) {
        foreach ($wp in $wpFlags) {
            $wpLabel = "false"
            if ($wp) { $wpLabel = "true" }
            $key = "$ui|$mode|$wpLabel"
            $files = [ordered]@{}
            $baseMap = Get-BaseTemplateMap -Ui $ui -ReleaseMode $mode
            foreach ($k in $baseMap.Keys) { $files[$k] = & $norm (Render-Tokens $baseMap[$k]) }
            $uiMap = Get-UiFileMap -Ui $ui
            foreach ($k in $uiMap.Keys) { $files[$k] = & $norm (Render-Tokens $uiMap[$k]) }
            $files["README.md"] = & $norm (Render-Tokens (Get-ReadmeTemplate -Ui $ui -WithWorkerPool:$wp))
            if ($wp) {
                $files["core/worker_pool.py"] = Read-Utf8TextNormalized (Join-Path $env:PARITY_TEMPLATE_DIR "worker_pool.py")
                $files["tests/test_worker_pool.py"] = Read-Utf8TextNormalized (Join-Path $env:PARITY_TEMPLATE_DIR "test_worker_pool.py")
            }
            $agentsPath = Join-Path $env:PARITY_TEMPLATE_DIR "AGENTS.md"
            if (Test-Path -LiteralPath $agentsPath -PathType Leaf) {
                $files["AGENTS.md"] = Read-Utf8TextNormalized $agentsPath
            }
            $flet = $null
            if ($ui -eq "mobile") { $flet = & $norm (Render-Tokens $script:MobileFletToml) }
            $result[$key] = [ordered]@{ files = $files; mobile_flet_toml = $flet }
        }
    }
}

$json = $result | ConvertTo-Json -Depth 8 -Compress
[System.IO.File]::WriteAllText($env:PARITY_OUT, $json, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "PARITY-DRIVER-OK"
"""


def _find_powershell() -> str:
    """Return pwsh/powershell, or fail loudly instead of hiding a skipped guard.

    Audit L-F: a guard that silently skips reports a green run while proving
    nothing. Windows ships PowerShell, so a missing binary there is a broken
    environment rather than a reason to pass.
    """
    for candidate in ("pwsh", "powershell"):
        found = shutil.which(candidate)
        if found:
            return found
    if sys.platform == "win32":
        pytest.fail(
            "the M-4 parity guard needs PowerShell on Windows; "
            "refusing to report a silent skip as a pass"
        )
    pytest.skip("no PowerShell (pwsh/powershell) available for the parity guard on this host")
    raise AssertionError("unreachable")


def _read_lf(path: Path) -> str:
    """Read a template file the way both bootstrappers do (UTF-8, LF endings)."""
    return path.read_text(encoding="utf-8")


def _load_python_side() -> dict[str, dict[str, object]]:
    """Render every configuration through bootstrap.py's own builders."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("bootstrap_under_test", BOOTSTRAP_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("bootstrap_under_test", module)
    spec.loader.exec_module(module)

    configs: dict[str, dict[str, object]] = {}
    for ui in UI_STACKS:
        modes = DESKTOP_RELEASE_MODES if ui == "desktop" else ("onefile",)
        for mode in modes:
            for with_worker_pool in (True, False):
                files = dict(module._build_templates(PKG_NAME, PLATFORM_LABEL, CI_MATRIX, ui, mode))
                files.update(module._build_ui_files(ui, PKG_NAME, PLATFORM_LABEL))
                files["README.md"] = module._build_readme(
                    PKG_NAME, PLATFORM_LABEL, ui=ui, with_worker_pool=with_worker_pool
                )
                if with_worker_pool:
                    files["core/worker_pool.py"] = _read_lf(ROOT / "worker_pool.py")
                    files["tests/test_worker_pool.py"] = _read_lf(ROOT / "test_worker_pool.py")
                agents_path = ROOT / "AGENTS.md"
                if agents_path.is_file():
                    files["AGENTS.md"] = _read_lf(agents_path)
                flet_toml = (
                    module.MOBILE_FLET_TOML.replace("@@PKG@@", PKG_NAME) if ui == "mobile" else None
                )
                configs[f"{ui}|{mode}|{str(with_worker_pool).lower()}"] = {
                    "files": files,
                    "mobile_flet_toml": flet_toml,
                }
    return configs


def _load_powershell_side() -> dict[str, dict[str, object]]:
    """Render every configuration through bootstrap.ps1's template library."""
    powershell = _find_powershell()
    ps1_text = BOOTSTRAP_PS1.read_text(encoding="utf-8")
    prefix = ps1_text[: ps1_text.index(CLI_MARKER)]
    combined = (prefix + _DRIVER_CODE).replace("\r\n", "\n").replace("\r", "\n")

    with tempfile.TemporaryDirectory() as tmp_dir:
        script_path = Path(tmp_dir) / "parity_driver.ps1"
        out_path = Path(tmp_dir) / "parity_out.json"
        # UTF-8 BOM so Windows PowerShell 5.1 reads the templates as UTF-8.
        script_path.write_bytes(combined.encode("utf-8-sig"))
        env = {
            **os.environ,
            "PARITY_TODAY": date.today().isoformat(),
            "PARITY_OUT": str(out_path),
            "PARITY_TEMPLATE_DIR": str(ROOT),
        }
        result = subprocess.run(
            [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=600,
        )
        if result.returncode != 0 or not out_path.is_file():
            pytest.fail(
                "bootstrap.ps1 parity driver failed "
                f"(rc={result.returncode}):\n{result.stderr[-3000:]}"
            )
        payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _check_lf(text: str, label: str) -> str | None:
    """Return a failure message when ``text`` is not pure LF (audit L-E).

    Both bootstrappers write LF unconditionally - bootstrap.py through
    ``_write_utf8(..., newline="\\n")`` and bootstrap.ps1 through
    ``Write-Utf8NoBom`` - so normalising both sides before comparing, as this
    guard used to do, would mask exactly the line-ending drift it exists to
    catch. CPython normalises source newlines on read, so these literals are LF
    even when bootstrap.py itself is checked out with CRLF.
    """
    offset = text.find("\r")
    if offset >= 0:
        return f"{label}: contains a CR at offset {offset}; generated files must be pure LF"
    return None


def test_bootstrapper_template_parity_every_stack() -> None:
    """bootstrap.py and bootstrap.ps1 emit byte-identical files everywhere."""
    py_side = _load_python_side()
    ps_side = _load_powershell_side()

    assert set(py_side) == set(ps_side), (
        "config matrix drift: "
        f"py-only={sorted(set(py_side) - set(ps_side))} "
        f"ps1-only={sorted(set(ps_side) - set(py_side))}"
    )

    failures: list[str] = []
    for key in sorted(py_side):
        py_files = dict(py_side[key]["files"])  # type: ignore[arg-type]
        ps_files = dict(ps_side[key]["files"])  # type: ignore[arg-type]

        py_only = sorted(set(py_files) - set(ps_files))
        ps_only = sorted(set(ps_files) - set(py_files))
        if py_only or ps_only:
            failures.append(f"[{key}] file set drift: py-only={py_only} ps1-only={ps_only}")
            continue

        for rel in sorted(py_files):
            py_text = py_files[rel]
            ps_text = ps_files[rel]
            for side, text in (("bootstrap.py", py_text), ("bootstrap.ps1", ps_text)):
                problem = _check_lf(text, f"[{key}] {side}/{rel}")
                if problem is not None:
                    failures.append(problem)
            if py_text != ps_text:
                diff = "\n".join(
                    difflib.unified_diff(
                        py_text.splitlines(),
                        ps_text.splitlines(),
                        fromfile=f"bootstrap.py:{key}/{rel}",
                        tofile=f"bootstrap.ps1:{key}/{rel}",
                        lineterm="",
                    )
                )
                failures.append(diff[:6000])

        py_flet = py_side[key]["mobile_flet_toml"]
        ps_flet = ps_side[key]["mobile_flet_toml"]
        if (py_flet or "") != (ps_flet or ""):
            failures.append(f"[{key}] MOBILE_FLET_TOML drift between the bootstrappers")
        for side, text in (("bootstrap.py", py_flet), ("bootstrap.ps1", ps_flet)):
            if text is None:
                continue
            problem = _check_lf(text, f"[{key}] MOBILE_FLET_TOML ({side})")
            if problem is not None:
                failures.append(problem)

    assert not failures, "bootstrapper parity broken:\n\n" + "\n\n".join(failures[:5])


def _run_powershell_prefix(driver_code: str, env_extra: dict[str, str] | None = None) -> str:
    """Run side-effect-free bootstrap.ps1 prefix + driver, return stdout."""
    powershell = _find_powershell()
    ps1_text = BOOTSTRAP_PS1.read_text(encoding="utf-8")
    prefix = ps1_text[: ps1_text.index(CLI_MARKER)]
    combined = (prefix + driver_code).replace("\r\n", "\n").replace("\r", "\n")
    with tempfile.TemporaryDirectory() as tmp_dir:
        script_path = Path(tmp_dir) / "prefix_driver.ps1"
        script_path.write_bytes(combined.encode("utf-8-sig"))
        env = {**os.environ, **(env_extra or {})}
        result = subprocess.run(
            [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=600,
        )
        if result.returncode != 0:
            pytest.fail(
                f"PowerShell driver failed (rc={result.returncode}):\n{result.stderr[-3000:]}"
            )
        return result.stdout


def test_write_utf8_no_bom_normalizes_crlf_to_lf(tmp_path: Path) -> None:
    """L-5: Write-Utf8NoBom must emit LF bytes even for CRLF/CR input."""
    import base64

    out_path = tmp_path / "normalized.txt"
    driver = f"""
$content = "line1`r`nline2`rline3`n"
Write-Utf8NoBom -Path '{out_path}' -Content $content
$bytes = [System.IO.File]::ReadAllBytes('{out_path}')
[Convert]::ToBase64String($bytes)
"""
    stdout = _run_powershell_prefix(driver)
    data = base64.b64decode(stdout.strip())
    assert data == b"line1\nline2\nline3\n", data


def test_pyproject_append_logic_parity() -> None:
    """L-5: bootstrap.py and bootstrap.ps1 append identical pyproject config."""
    import base64
    import importlib.util

    spec = importlib.util.spec_from_file_location("bootstrap_pyproject_under_test", BOOTSTRAP_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    sample = 'name = "demo"\nrequires-python = ">=3.11"\nversion = "0.1.0"\n'
    py_out = module._append_pyproject_config(sample)
    driver = """
$out = Update-PyProjectConfig -Text $env:PARITY_PYPROJECT_SAMPLE
$bytes = [System.Text.Encoding]::UTF8.GetBytes($out)
[Convert]::ToBase64String($bytes)
"""
    stdout = _run_powershell_prefix(driver, {"PARITY_PYPROJECT_SAMPLE": sample})
    ps_out = base64.b64decode(stdout.strip()).decode("utf-8")
    assert ps_out == py_out, (ps_out, py_out)
