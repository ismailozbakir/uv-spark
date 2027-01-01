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
import re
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
    """Run side-effect-free bootstrap.ps1 prefix + driver, return stdout.

    ``env_extra`` is merged over ``os.environ``, so a key mapped to "" really is
    forwarded to the child as an empty entry - and the two PowerShell hosts do
    not agree on what that means: pwsh 7+ reports it as a DEFINED variable with
    a blank value, Windows PowerShell 5.1 drops it and reports it as unset. A
    driver must never assume "" and "absent" are interchangeable across hosts.
    """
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


# ---------------------------------------------------------------------------
# Offline telemetry guard (streamlit stack)
# ---------------------------------------------------------------------------


def test_streamlit_config_disables_telemetry_in_both_bootstrappers() -> None:
    """Offline-telemetry guard: the generated .streamlit/config.toml opts out.

    The streamlit twin of the Gradio stack's ``analytics_enabled=False``: without
    ``[browser] gatherUsageStats = false`` a scaffolded app phones home to
    Streamlit's usage-stats backend on first run. Both entrypoints are rendered
    for real - bootstrap.py's own builder vs. bootstrap.ps1's template library
    through PowerShell - and both must carry the opt-out, verified semantically
    through ``tomllib`` (valid TOML, ``browser.gatherUsageStats is False``) and
    byte-for-byte identical across the two bootstrappers.
    """
    import base64
    import importlib.util
    import tomllib

    spec = importlib.util.spec_from_file_location("bootstrap_telemetry_probe", BOOTSTRAP_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    py_config = module._build_ui_files("streamlit", PKG_NAME, PLATFORM_LABEL)[
        ".streamlit/config.toml"
    ]

    driver = r"""
$norm = { param($Text) return $Text.Replace("`r`n", "`n").Replace("`r", "`n") }
$files = Get-UiFileMap -Ui "streamlit"
$text = & $norm $files[".streamlit/config.toml"]
$bytes = [System.Text.Encoding]::UTF8.GetBytes($text)
[Convert]::ToBase64String($bytes)
"""
    stdout = _run_powershell_prefix(driver)
    ps_config = base64.b64decode(stdout.strip()).decode("utf-8")

    for side, config in (("bootstrap.py", py_config), ("bootstrap.ps1", ps_config)):
        assert "gatherUsageStats = false" in config, (
            f"{side}'s generated .streamlit/config.toml lost the telemetry opt-out:\n{config}"
        )
        parsed = tomllib.loads(config)
        assert parsed["browser"]["gatherUsageStats"] is False, (
            f"{side}'s .streamlit/config.toml does not disable telemetry:\n{config}"
        )
    assert py_config == ps_config, (
        "streamlit .streamlit/config.toml drift between the bootstrappers:\n"
        f"bootstrap.py:  {py_config!r}\nbootstrap.ps1: {ps_config!r}"
    )


# ---------------------------------------------------------------------------
# Platform-flag dedup guard (--platforms windows,windows)
# ---------------------------------------------------------------------------

# The PS1 platform-resolution block, extracted verbatim from bootstrap.ps1 so
# the guard exercises the code that actually ships (the same pattern the
# lifecycle tests use for PS1_ROLLBACK_CMD). It spans the comma-split of
# -Platforms through the CI-matrix join; the driver below supplies the only
# inputs it needs ($RawPlatforms plus a Fail-Usage stub, because Fail-Usage
# itself lives after the CLI marker the prefix cut stops at).
# The trailing [^\r\n]* (not .*$) is load-bearing: with re.DOTALL a greedy
# .*$ would swallow the rest of bootstrap.ps1 - including the scaffold's
# Assert-GitIdentity call - into the captured block.
PS1_PLATFORM_BLOCK_RE = re.compile(
    r"^\$Parts = @\(\$RawPlatforms\.Split.*?^\$CiMatrix = [^\r\n]*",
    re.DOTALL | re.MULTILINE,
)


def test_platform_flag_dedupes_ci_matrix_in_both_bootstrappers() -> None:
    """``--platforms windows,windows`` must yield the deduplicated [windows-latest].

    Duplicate platform tokens must not leak into the generated CI matrix
    (``[windows-latest, windows-latest]``): the runner append has to stay
    inside the seen-label guard in both entrypoints. bootstrap.py is driven
    through ``_resolve_platforms`` itself; bootstrap.ps1 by executing its own
    verbatim resolution block in a real PowerShell process.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("bootstrap_platforms_probe", BOOTSTRAP_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    py_targets, py_label, py_matrix = module._resolve_platforms("windows,windows")
    assert py_targets == ["Windows"], py_targets
    assert py_label == "Windows", py_label
    assert py_matrix == "[windows-latest]", py_matrix

    ps1_text = BOOTSTRAP_PS1.read_text(encoding="utf-8")
    match = PS1_PLATFORM_BLOCK_RE.search(ps1_text)
    assert match is not None, "bootstrap.ps1 no longer contains the platform-resolution block"
    block = match.group(0)
    assert "if (-not $TargetLabels.Contains($labelName)) {" in block, (
        "bootstrap.ps1's platform dedup guard moved or changed shape; update "
        "PS1_PLATFORM_BLOCK_RE and this guard together"
    )
    driver = (
        'function Fail-Usage { param($Message) throw "usage: $Message" }\n'
        '$RawPlatforms = "windows,windows"\n' + block + "\n"
        '[Console]::Out.WriteLine("LABELS=" + $PlatformLabel)\n'
        '[Console]::Out.WriteLine("CI=" + $CiMatrix)\n'
    )
    stdout = _run_powershell_prefix(driver)
    assert "LABELS=Windows" in stdout, stdout
    # The closing bracket matters: a regressed duplicate would print
    # "CI=[windows-latest, windows-latest]" and must not pass this check.
    assert "CI=[windows-latest]" in stdout, (
        "bootstrap.ps1 emitted a non-deduplicated CI matrix:\n" + stdout
    )


# ---------------------------------------------------------------------------
# Workspace auto-discovery regression guards (uv-spark root pyproject.toml)
# ---------------------------------------------------------------------------

# The single `uv init` call site in each bootstrapper. bootstrap.py wraps the
# argv in _run([...]); bootstrap.ps1 wraps it in Invoke-BootstrapTool's
# -ToolArgs @(...). Both captures stop before the project-name placeholder.
UV_INIT_PY_RE = re.compile(r'\[\s*"uv",\s*"init",(.*?)\]', re.DOTALL)
UV_INIT_PS1_RE = re.compile(
    r'-ToolArgs\s*@\(\s*"uv",\s*"init",(.*?)\)\s*-WorkingDirectory', re.DOTALL
)


def _uv_init_tokens(body: str) -> list[str]:
    """Split an extracted argv body into its quoted strings and bare names."""
    return [quoted or bare for quoted, bare in re.findall(r'"([^"]+)"|(\$?[A-Za-z_][\w.]*)', body)]


def test_uv_init_workspace_flags_parity_between_entrypoints() -> None:
    """The ``uv init`` argv must be flag-for-flag identical in both entrypoints.

    Workspace auto-discovery regression guard: uv-spark's root pyproject.toml
    makes ``uv init``/``uv add`` register scaffolded projects as members of the
    parent workspace (.venv/uv.lock pollution in the parent plus
    "uv.lock was not generated!" in the project). Both bootstrappers must keep
    --no-workspace on the init call, and their subprocess helpers must export
    UV_NO_WORKSPACE=1 - the runtime half is proven by
    test_uv_no_workspace_environment_parity_between_entrypoints.
    """
    py_matches = UV_INIT_PY_RE.findall(BOOTSTRAP_PY.read_text(encoding="utf-8"))
    ps_matches = UV_INIT_PS1_RE.findall(BOOTSTRAP_PS1.read_text(encoding="utf-8"))
    assert len(py_matches) == 1, (
        f"expected exactly one `uv init` call in bootstrap.py, found {len(py_matches)}"
    )
    assert len(ps_matches) == 1, (
        f"expected exactly one `uv init` call in bootstrap.ps1, found {len(ps_matches)}"
    )

    py_argv = _uv_init_tokens(py_matches[0])
    ps_argv = _uv_init_tokens(ps_matches[0])
    assert py_argv[-1] == "args.project_name", f"unexpected bootstrap.py init name: {py_argv}"
    assert ps_argv[-1] == "$ProjectName", f"unexpected bootstrap.ps1 init name: {ps_argv}"
    assert py_argv[:-1] == ps_argv[:-1], (
        "uv init flag drift between the bootstrappers:\n"
        f"  bootstrap.py:  {py_argv}\n"
        f"  bootstrap.ps1: {ps_argv}"
    )
    flags = py_argv[:-1]
    assert "--no-workspace" in flags, (
        "bootstrap.py's uv init lost --no-workspace; scaffolded projects would be "
        "absorbed into a parent uv workspace"
    )
    # Pin the full fixed argv so a silent flag swap cannot slip through the
    # cross-file comparison above.
    assert flags == ["--no-package", "--no-workspace", "--vcs", "git"], flags


# Drives Invoke-BootstrapTool once and reports what the parent's process
# environment holds afterwards. The child command must not contain double
# quotes: PowerShell 5.1 native argument passing strips embedded quotes, so the
# child writes the value it inherits to a marker file instead of echoing a
# string literal.
#
# The parent maps each distinct end state to its own token, because collapsing
# them is precisely what let the "AFTER=" regression through: UNSET is $null,
# while a variable that was merely BLANKED is still DEFINED with "". On
# PowerShell 7+ those are easy to produce by accident -
# [Environment]::SetEnvironmentVariable($name, $null, "Process") deletes on
# Windows PowerShell 5.1 but only blanks on .NET Core+, so the Windows/macOS
# runners (which pick pwsh) keep an empty UV_NO_WORKSPACE alive while a local
# 5.1 run deletes it and looks green. <empty-entry> therefore means "the
# helper did not really delete it", which is why this probe keeps reporting the
# two states separately instead of folding "" into "<unset>".
_PS1_ENV_PROBE = r"""
Invoke-BootstrapTool -ToolArgs @($env:PARITY_PSEXAE, '-NoProfile', '-Command', '[System.IO.File]::WriteAllText($env:PARITY_MARKER, $env:UV_NO_WORKSPACE)') -WorkingDirectory $env:PARITY_WORKDIR
$after = [Environment]::GetEnvironmentVariable("UV_NO_WORKSPACE", "Process")
if ($null -eq $after) { $after = "<unset>" }
elseif ([string]::IsNullOrEmpty($after)) { $after = "<empty-entry>" }
[Console]::Out.WriteLine("AFTER=" + $after)
"""

# End states the probe reports; <empty-entry> is defined-but-blank, NOT unset.
UNSET = "<unset>"
EMPTY_ENTRY = "<empty-entry>"

# Ambient value for the restore half of the guard: deliberately not "1", so a
# helper that merely re-injects the constant cannot pass for one that restores
# whatever the caller had.
AMBIENT_NO_WORKSPACE = "custom_val"


def _ps1_uv_no_workspace_probe(
    tmp_path: Path,
    marker_name: str,
    clear_ambient: bool,
    env_extra: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Run the ps1 probe once; return (value the child saw, parent stdout).

    ``clear_ambient`` deletes any inherited UV_NO_WORKSPACE before the call so a
    stray value cannot mask a missing injection; leave it off to hand the helper
    a known ambient value through ``env_extra``.
    """
    driver = ""
    if clear_ambient:
        # Clean slate, so an ambient value cannot mask a missing injection. The
        # provider is the right tool here and the .NET call is not: only
        # Remove-Item Env:<name> deletes on pwsh 7+ AND on Windows PowerShell
        # 5.1, while SetEnvironmentVariable($null) alone leaves a blank entry on
        # pwsh 7+ (see Remove-ProcessEnvironmentVariable in bootstrap.ps1).
        driver = "Remove-Item Env:UV_NO_WORKSPACE -ErrorAction SilentlyContinue\n"
    stdout = _run_powershell_prefix(
        driver + _PS1_ENV_PROBE,
        {
            "PARITY_PSEXAE": _find_powershell(),
            "PARITY_WORKDIR": str(tmp_path),
            "PARITY_MARKER": str(tmp_path / marker_name),
            **(env_extra or {}),
        },
    )
    marker = tmp_path / marker_name
    child_value = marker.read_text(encoding="utf-8") if marker.is_file() else "<missing>"
    return child_value, stdout


def test_uv_no_workspace_environment_parity_between_entrypoints(tmp_path: Path) -> None:
    """Both subprocess helpers must export UV_NO_WORKSPACE=1 to their children.

    bootstrap.py does it in ``_run`` (fresh env per call), bootstrap.ps1 in
    ``Invoke-BootstrapTool`` (process env, saved and restored). Both are driven
    for real, and the ps1 side is driven three times because the end states of
    save/restore fail differently, and differently again per PowerShell host:

    * no ambient value -> the child sees 1 and the variable must be genuinely
      DELETED again (``AFTER=<unset>``). Blanking it instead
      (``AFTER=<empty-entry>``) leaves a defined-but-empty UV_NO_WORKSPACE
      behind, and an empty value is not an unset one for uv, for a shell or for
      GetEnvironmentVariable. This is the host-dependent half: pwsh 7+ blanks,
      Windows PowerShell 5.1 deletes.
    * ambient value -> the child still sees 1 and the ambient value must come
      back verbatim (``AFTER=custom_val``), so the isolation is not bought by
      clobbering the caller's own environment.
    * ambient EMPTY value -> treated exactly like the absent case and deleted
      (``AFTER=<unset>``), never kept as a blank entry. Host-dependent too: only
      pwsh 7+ can even surface an empty ambient value.
    """
    # --- bootstrap.py side --------------------------------------------------
    import importlib.util

    spec = importlib.util.spec_from_file_location("bootstrap_env_probe", BOOTSTRAP_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    py_marker = tmp_path / "py_child_env.txt"
    module._run(
        [
            sys.executable,
            "-c",
            "import os, sys; open(sys.argv[1], 'w').write(os.environ.get('UV_NO_WORKSPACE', ''))",
            str(py_marker),
        ],
        cwd=tmp_path,
    )
    assert py_marker.read_text(encoding="utf-8") == "1", (
        "bootstrap.py _run() no longer exports UV_NO_WORKSPACE=1 to uv children"
    )

    # --- bootstrap.ps1 side, no ambient value: deleted, never blanked ---------
    child_value, stdout = _ps1_uv_no_workspace_probe(
        tmp_path, "ps_child_env.txt", clear_ambient=True
    )
    assert child_value == "1", (
        "Invoke-BootstrapTool children do not see UV_NO_WORKSPACE=1:\n"
        f"marker={child_value}\nstdout:\n{stdout}"
    )
    assert f"AFTER={UNSET}" in stdout, (
        "Invoke-BootstrapTool did not leave UV_NO_WORKSPACE genuinely unset. "
        f"AFTER={EMPTY_ENTRY} means it is still DEFINED but blank, which on "
        "PowerShell 7+ is what SetEnvironmentVariable(name, null, Process) leaves "
        "behind on its own: the provider deletion has to run AFTER the .NET call "
        "(see Remove-ProcessEnvironmentVariable in bootstrap.ps1).\n" + stdout
    )

    # --- bootstrap.ps1 side, ambient value: restored verbatim -----------------
    child_value, stdout = _ps1_uv_no_workspace_probe(
        tmp_path,
        "ps_child_env_ambient.txt",
        clear_ambient=False,
        env_extra={"UV_NO_WORKSPACE": AMBIENT_NO_WORKSPACE},
    )
    assert child_value == "1", (
        "Invoke-BootstrapTool stopped injecting UV_NO_WORKSPACE=1 over an ambient "
        f"value:\nmarker={child_value}\nstdout:\n{stdout}"
    )
    assert f"AFTER={AMBIENT_NO_WORKSPACE}" in stdout, (
        "Invoke-BootstrapTool clobbered the ambient UV_NO_WORKSPACE instead of "
        "restoring it:\n" + stdout
    )

    # --- bootstrap.ps1 side, ambient EMPTY value: deleted, not kept blank -----
    # Only pwsh 7+ can surface an empty ambient entry (5.1 drops it), so on 5.1
    # this degenerates into the no-ambient case above - which is fine, the point
    # is that neither host may leave the variable defined.
    child_value, stdout = _ps1_uv_no_workspace_probe(
        tmp_path,
        "ps_child_env_blank.txt",
        clear_ambient=False,
        env_extra={"UV_NO_WORKSPACE": ""},
    )
    assert child_value == "1", (
        "Invoke-BootstrapTool stopped injecting UV_NO_WORKSPACE=1 over an empty "
        f"ambient value:\nmarker={child_value}\nstdout:\n{stdout}"
    )
    assert f"AFTER={UNSET}" in stdout, (
        "Invoke-BootstrapTool kept an empty UV_NO_WORKSPACE defined instead of "
        f"treating a blank ambient value as absent (look for AFTER={EMPTY_ENTRY}):\n" + stdout
    )


def test_ps1_uv_init_isolates_from_parent_workspace(tmp_path: Path) -> None:
    """Run bootstrap.ps1's OWN uv-init argv through Invoke-BootstrapTool for real.

    Complements the flag-parity guard: inside a sandbox parent workspace
    (sentinel pyproject.toml/uv.lock, exactly the uv-spark shape) the ps1
    entry point must leave the parent byte-identical and produce an isolated
    project with its own uv.lock and .venv - the live symptom of the
    auto-discovery bug was .venv/uv.lock appearing in the parent repo.
    """
    if shutil.which("uv") is None:
        pytest.fail(
            "the ps1 workspace-isolation guard needs uv on PATH; refusing to report a silent pass"
        )

    match = UV_INIT_PS1_RE.search(BOOTSTRAP_PS1.read_text(encoding="utf-8"))
    assert match is not None, "bootstrap.ps1 no longer contains a `uv init` call"
    # The regex captures the argv body after the leading "uv", "init" tokens.
    argv = ["uv", "init", *_uv_init_tokens(match.group(1))]
    assert argv[-1] == "$ProjectName", argv
    argv[-1] = "iso-ps1"
    # The driver runs the argv exactly as bootstrap.ps1's scaffold line spells it.
    ps_argv_literal = "@(" + ", ".join(f"'{token}'" for token in argv) + ")"

    parent = tmp_path / "parent-repo"
    projects = parent / "projects"
    projects.mkdir(parents=True)
    pyproject = parent / "pyproject.toml"
    pyproject.write_text(
        "# PARENT-PYPROJECT-SENTINEL\n"
        '[project]\nname = "parent-repo"\nversion = "0.1.0"\n'
        'requires-python = ">=3.12"\ndependencies = []\n\n[tool.uv]\npackage = false\n',
        encoding="utf-8",
    )
    parent_lock = parent / "uv.lock"
    parent_lock.write_text("# PARENT-LOCK-SENTINEL\n", encoding="utf-8")
    pyproject_before = pyproject.read_bytes()
    lock_before = parent_lock.read_bytes()

    driver = f"""
Invoke-BootstrapTool -ToolArgs {ps_argv_literal} -WorkingDirectory $env:PARITY_PROJECTS
Invoke-BootstrapTool -ToolArgs @('uv', 'sync') -WorkingDirectory (Join-Path $env:PARITY_PROJECTS 'iso-ps1')
"""
    _run_powershell_prefix(driver, {"PARITY_PROJECTS": str(projects)})

    project_dir = projects / "iso-ps1"
    lock = project_dir / "uv.lock"
    assert lock.is_file(), "bootstrap.ps1's uv init did not yield an isolated uv.lock"
    lock_text = lock.read_text(encoding="utf-8")
    assert 'name = "iso-ps1"' in lock_text, f"unexpected project lock:\n{lock_text}"
    assert (project_dir / ".venv").exists(), "bootstrap.ps1's scaffold left no project .venv"
    assert pyproject.read_bytes() == pyproject_before, (
        "bootstrap.ps1's scaffold mutated the parent pyproject.toml"
    )
    assert parent_lock.read_bytes() == lock_before, (
        "bootstrap.ps1's scaffold overwrote the parent uv.lock"
    )
    assert not (parent / ".venv").exists(), (
        "bootstrap.ps1's scaffold created a .venv in the parent workspace"
    )
