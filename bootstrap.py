#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# ///
"""Cross-platform project bootstrapper using uv and Engineering Guardrails."""

from __future__ import annotations


import argparse
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from datetime import date
from pathlib import Path

PROJECT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DEFAULT_TEMPLATE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = DEFAULT_TEMPLATE_DIR / "projects"

# Windows device names that can never name a project directory - matched
# case-insensitively on the stem before the first dot ("CON", "con.txt",
# "COM1" ... are all reserved by the OS).
WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

# Unified UI stack selection. Kept in lockstep with bootstrap.ps1 ($UiChoices)
# so both entrypoints scaffold byte-identical projects. "none" is the internal
# no-UI default: it is still accepted on the command line, but it is kept out of
# the choices advertised by --help and the docs (see UI_STACK_CHOICES).
UI_CHOICES = ("none", "streamlit", "textual", "fastapi", "desktop", "mobile", "gradio")

# UI frameworks only - the advertised subset of UI_CHOICES rendered as the
# --ui metavar, mirroring bootstrap.ps1 ($UiStackChoices).
UI_STACK_CHOICES = ("streamlit", "textual", "fastapi", "desktop", "mobile", "gradio")

# Body of the generated `just run` recipe, one per UI stack.
UI_LAUNCH = {
    "none": "uv run python main.py",
    "streamlit": "uv run streamlit run app.py",
    "textual": "uv run python -m tui.app",
    "fastapi": "uv run uvicorn web.app:app --host 127.0.0.1 --port 8000",
    "desktop": "uv run python -m desktop.app",
    "mobile": "uv run flet run mobile/app.py",
    "gradio": "uv run python -m ui.app",
}

# Runtime packages added per UI stack (installed before the dev toolchain).
UI_PACKAGES = {
    "none": (),
    "streamlit": ("streamlit",),
    "textual": ("textual",),
    "fastapi": ("fastapi[standard]", "jinja2"),
    "desktop": ("PySide6",),
    "mobile": ("flet",),
    "gradio": ("gradio",),
}

# Extra compileall targets so UI code gets the same SyntaxWarning gate as core.
UI_COMPILE_TARGETS = {
    "none": (),
    "streamlit": ("app.py",),
    "textual": ("tui",),
    "fastapi": ("web",),
    "desktop": ("desktop",),
    "mobile": ("mobile",),
    "gradio": ("ui",),
}

BASE_COMPILE_TARGETS = ("main.py", "core", "scripts", "tests")

# [tool.flet] hardware & permissions block appended to pyproject.toml for
# --ui mobile projects. Plain raw string with the @@PKG@@ placeholder (never
# an f-string) so bootstrap.py/bootstrap.ps1 emit the same bytes. Only `org`
# and `product` are active config; every hardware tier below is a commented,
# copy-paste-ready recipe (Tier 1 built-in Flet sensor plugins, Tier 2
# Pyjnius/Pyobjus native OS bridges, Tier 3 custom Flutter extensions).
MOBILE_FLET_TOML = r"""
# ---------------------------------------------------------------------------
# [tool.flet] - Flet build configuration (--ui mobile projects only).
# Only `org` and `product` are active: they stamp the Android application ID
# and the launcher display name. The three hardware tiers below are commented,
# copy-paste-ready recipes - uncomment what the device needs, then rebuild
# with `uv run just build-mobile <target>`.
# ---------------------------------------------------------------------------
[tool.flet]
org = "com.example"
product = "@@PKG@@"

# --- Tier 1: built-in Flet sensor plugins -----------------------------------
# Flet first-party plugins cover the common device sensors. Uncomment the
# permission(s) you need, install the plugin with `uv add flet-camera` or
# `uv add flet-geolocator`, then call it from mobile/app.py; `flet build`
# merges these into the Android manifest / iOS Info.plist automatically.
# permissions = ["camera", "location", "microphone"]
# dependencies = ["flet-camera", "flet-geolocator"]

# --- Tier 2: native OS bridges for Bluetooth / NFC ---------------------------
# Pyjnius (Android JVM) and Pyobjus (iOS) call native SDK classes straight
# from Python. Enable the platform table you target, list the bridge, and
# declare the raw OS permissions so the runtime consent prompts appear.
# [tool.flet.android]
# dependencies = ["pyjnius"]
# # Android manifest permissions merged into the APK/AAB:
# #   BLUETOOTH_SCAN, BLUETOOTH_CONNECT, NFC
# [tool.flet.ios]
# dependencies = ["pyobjus"]
# # iOS Info.plist usage descriptions (iOS kills apps that miss these):
# #   NSBluetoothAlwaysUsageDescription, NFCReaderUsageDescription

# --- Tier 3: custom Flutter extensions ---------------------------------------
# Drop hand-written Dart/Flutter plugin code under mobile/extensions/ (tracked
# through its .gitkeep) for hardware Flet does not expose yet - BLE meshes,
# UWB, custom serial protocols, vendor SDKs - and wire it into the generated
# Flutter project at `flet build` time.
"""

# .pre-commit-config.yaml generated into every scaffolded project. Plain raw
# string (never an f-string) so bootstrap.py/bootstrap.ps1 emit the same bytes.
# Both hooks use `language: system`: pre-commit runs the project's own ruff via
# `uv run` (resolved from uv.lock inside .venv), so the gates work 100% offline
# without cloning any external hook repository.
PRE_COMMIT_CONFIG = r"""# Pre-commit quality gates for this project's own toolchain.
#
# Both hooks use `language: system`, so pre-commit never clones external hook
# repositories: with `uv sync` done once, every hook runs 100% offline against
# the project's .venv (uv run resolves ruff from uv.lock, no network needed).
#
# One-time setup (pre-commit ships as a dev dependency):
#   uv sync
#   uv run pre-commit install
#
# Manual full-repo run:
#   uv run pre-commit run --all-files
repos:
  - repo: local
    hooks:
      - id: ruff-check
        name: ruff check
        entry: uv run ruff check
        language: system
        types_or: [python, pyi]
      - id: ruff-format-check
        name: ruff format --check
        entry: uv run ruff format --check
        language: system
        types_or: [python, pyi]
"""

# Desktop release packaging modes advertised by --release-mode. Every mode names a
# backend (pyinstaller | nuitka) and a bundle layout (onefile | onedir), so the
# four combinations stay symmetric and map 1:1 onto workflow_dispatch inputs.
RELEASE_MODES = ("onefile", "onedir", "nuitka-onefile", "nuitka-onedir")
DEFAULT_RELEASE_MODE = "onefile"

# release.yml for --ui desktop projects. Plain raw string with @@TOKEN@@
# placeholders (never an f-string) so ${{ ... }} GitHub expressions and the awk
# regex backslashes stay literal and bootstrap.py/bootstrap.ps1 emit the same
# bytes. @@BACKEND@@ / @@BUNDLE@@ are the workflow_dispatch defaults derived
# from --release-mode; @@RUNNERS@@ mirrors the ci.yml matrix.
DESKTOP_RELEASE_YML = r"""name: Release
on:
  push:
    branches: [main, master]
    paths: ["pyproject.toml"]
  workflow_dispatch:
    inputs:
      backend:
        description: Packaging backend used for the desktop bundle
        type: choice
        default: "@@BACKEND@@"
        options:
          - pyinstaller
          - nuitka
      bundle_mode:
        description: Bundle layout produced for the desktop release
        type: choice
        default: "@@BUNDLE@@"
        options:
          - onefile
          - onedir
permissions:
  contents: read
jobs:
  build-desktop:
    strategy:
      fail-fast: false
      matrix:
        os: @@RUNNERS@@
    runs-on: ${{ matrix.os }}
    defaults:
      run:
        shell: bash
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2
      - name: Install Linux Qt runtime libraries
        if: runner.os == 'Linux'
        run: |
          sudo apt-get update
          sudo apt-get install -y libegl1 libxkbcommon-x11-0 libxcb-cursor0
      - name: Install dependencies
        run: uv sync --locked --dev
      - name: Resolve packaging options
        id: opts
        env:
          INPUT_BACKEND: ${{ inputs.backend || '@@BACKEND@@' }}
          INPUT_BUNDLE_MODE: ${{ inputs.bundle_mode || '@@BUNDLE@@' }}
        run: |
          echo "backend=$INPUT_BACKEND" >> "$GITHUB_OUTPUT"
          echo "bundle_mode=$INPUT_BUNDLE_MODE" >> "$GITHUB_OUTPUT"
      - name: Install patchelf for Nuitka on Linux
        if: runner.os == 'Linux' && steps.opts.outputs.backend == 'nuitka'
        run: sudo apt-get install -y patchelf
      - name: Build desktop bundle
        env:
          BACKEND: ${{ steps.opts.outputs.backend }}
          BUNDLE_MODE: ${{ steps.opts.outputs.bundle_mode }}
        run: |
          if [ "$BUNDLE_MODE" = "onefile" ]; then
            uv run python scripts/package_desktop.py --backend "$BACKEND" --onefile
          else
            uv run python scripts/package_desktop.py --backend "$BACKEND"
          fi
      - name: Collect release assets
        env:
          BACKEND: ${{ steps.opts.outputs.backend }}
          BUNDLE_MODE: ${{ steps.opts.outputs.bundle_mode }}
        run: |
          set -euo pipefail
          mkdir -p release-assets
          SUFFIX=""
          if [ "$RUNNER_OS" = "Windows" ]; then SUFFIX=".exe"; fi
          if [ "$BUNDLE_MODE" = "onefile" ]; then
            SRC=""
            for CANDIDATE in "dist/@@PKG@@$SUFFIX" "dist/@@PKG@@.bin"; do
              if [ -f "$CANDIDATE" ]; then SRC="$CANDIDATE"; break; fi
            done
            if [ -z "$SRC" ]; then
              echo "::error::no single-file executable found under dist/" >&2
              exit 1
            fi
            cp "$SRC" "release-assets/@@PKG@@-$RUNNER_OS$SUFFIX"
          else
            if [ "$BACKEND" = "nuitka" ]; then SRC_DIR="dist/app.dist"; else SRC_DIR="dist/@@PKG@@"; fi
            uv run python -c "import shutil, sys; shutil.make_archive('release-assets/' + sys.argv[1] + '-' + sys.argv[2], 'zip', root_dir=sys.argv[3])" "@@PKG@@" "$RUNNER_OS" "$SRC_DIR"
          fi
          ls -l release-assets
      - name: Upload release assets
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: release-assets-${{ matrix.os }}
          path: release-assets/*
          if-no-files-found: error
  release:
    needs: build-desktop
    permissions:
      contents: write
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
      - name: Download release assets
        uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2
        with:
          pattern: release-assets-*
          path: release-assets
          merge-multiple: true
      - name: Extract version and release notes
        id: meta
        run: |
          VERSION=$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')
          if ! grep -q "^## \[v${VERSION}\]" CHANGELOG.md; then
            echo "CHANGELOG.md has no '## [v${VERSION}]' section; skipping the release."
            echo "skip=true" >> "$GITHUB_OUTPUT"
            exit 0
          fi
          echo "version=$VERSION" >> "$GITHUB_OUTPUT"
          awk -v ver="$VERSION" '$0 ~ "^## \\[v"ver"\\]" {p=1; next} /^## \[v/ && p {exit} p {print}' CHANGELOG.md | { grep -v '^TODO:' || true; } > release-notes.md
          [ -s release-notes.md ] || echo "Release v$VERSION" > release-notes.md
      - name: Publish GitHub Release
        if: steps.meta.outputs.skip != 'true'
        uses: softprops/action-gh-release@4b16ca36ffa01f3b44351ceb81325d21f48602d5 # v3.1.1
        with:
          tag_name: v${{ steps.meta.outputs.version }}
          name: v${{ steps.meta.outputs.version }}
          body_path: release-notes.md
          fail_on_unmatched_files: true
          files: |
            release-assets/*
"""


def _compile_targets(ui: str) -> list[str]:
    """Return compileall targets for the chosen UI stack."""
    return [*BASE_COMPILE_TARGETS, *UI_COMPILE_TARGETS[ui]]


def _run(cmd: list[str], *, cwd: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    # Strict workspace isolation (mirrored by bootstrap.ps1's Invoke-BootstrapTool):
    # uv auto-discovers a workspace root by walking up from ``cwd``, so scaffolding
    # inside a repo whose root pyproject.toml acts as a workspace (uv-spark itself!)
    # turns every ``uv init``/``uv add`` into "Adding <name> as member of workspace
    # ...": .venv and uv.lock are then created in the PARENT repo - polluting its
    # pyproject.toml/uv.lock - while the project never gets its own lock and the
    # scaffold's "uv.lock was not generated!" guard fires. UV_NO_WORKSPACE=1 makes
    # every uv subprocess ignore ancestor workspaces entirely; the ``uv init`` call
    # in main() additionally passes --no-workspace explicitly.
    env["UV_NO_WORKSPACE"] = "1"
    res = subprocess.run(cmd, cwd=cwd, env=env, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({' '.join(cmd)}) with exit code {res.returncode}")


def _write_utf8(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def _resolve_platforms(raw: str) -> tuple[list[str], str, str]:
    aliases = {
        "windows": ("Windows", "windows-latest"),
        "linux": ("Linux", "ubuntu-latest"),
        "macos": ("macOS", "macos-latest"),
    }
    parts = [p.strip().lower() for p in raw.split(",") if p.strip()]
    if not parts:
        raise ValueError("--platforms cannot be empty")
    if "all" in parts:
        parts = ["windows", "linux", "macos"]

    targets: list[str] = []
    runners: list[str] = []
    for part in parts:
        if part not in aliases:
            raise ValueError(
                f"Invalid platform {part!r}. Valid options: windows, linux, macos, all"
            )
        label_name, runner = aliases[part]
        if label_name not in targets:
            targets.append(label_name)
            runners.append(runner)

    return targets, ", ".join(targets), f"[{', '.join(runners)}]"


def _resolve_ui(raw: str) -> str:
    """Normalize the --ui value (case-insensitive) or raise ValueError."""
    value = raw.strip().lower()
    if value not in UI_CHOICES:
        raise ValueError(f"Invalid UI stack {raw!r}. Valid options: {', '.join(UI_CHOICES)}")
    return value


def _resolve_release_mode(raw: str) -> str:
    """Normalize the --release-mode value (case-insensitive) or raise ValueError."""
    value = raw.strip().lower()
    if value not in RELEASE_MODES:
        raise ValueError(f"Invalid release mode {raw!r}. Valid options: {', '.join(RELEASE_MODES)}")
    return value


def _release_mode_parts(release_mode: str) -> tuple[str, str]:
    """Split a release mode into the (backend, bundle layout) pair it selects."""
    backend = "nuitka" if release_mode.startswith("nuitka") else "pyinstaller"
    bundle = "onedir" if release_mode.endswith("onedir") else "onefile"
    return backend, bundle


def _reject_unsafe_project_name(name: str) -> None:
    """Reject project names Windows cannot represent as directories (audit L-1)."""
    stem = name.split(".", 1)[0].upper()
    if stem in WINDOWS_RESERVED_NAMES:
        raise ValueError(
            f"Invalid project_name {name!r}: {stem} is a reserved Windows device name "
            "(CON, PRN, AUX, NUL, COM1-COM9, LPT1-LPT9)."
        )
    if name != name.rstrip(". "):
        raise ValueError(
            f"Invalid project_name {name!r}: trailing dots/spaces are not allowed "
            "(Windows silently strips them and would alias the directory)."
        )


_GIT_IDENTITY_HINT = (
    "Configure a git identity and re-run, e.g.:\n"
    '    git config --global user.name "Your Name"\n'
    '    git config --global user.email "you@example.com"'
)


def _git_config_get(key: str) -> str | None:
    """Return the effective git config value for key, or None when unset."""
    try:
        res = subprocess.run(
            ["git", "config", "--get", key],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError:
        raise RuntimeError(
            "git was not found on PATH; install Git and re-run.\n    " + _GIT_IDENTITY_HINT
        ) from None
    if res.returncode != 0:
        return None
    return res.stdout.strip() or None


def _preflight_git_identity() -> None:
    """Fail fast (before creating anything) when git cannot stamp the bootstrap commit.

    The scaffold ends with `git add . && git commit`, which needs a committer
    identity; checking it up front turns a half-finished project directory into
    an immediate, actionable error. The environment-variable fallbacks mirror
    git's own identity resolution so CI jobs exporting GIT_AUTHOR_*/
    GIT_COMMITTER_* still pass without a global git config.
    """
    identity_sources = {
        "user.name": ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"),
        "user.email": ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL", "EMAIL"),
    }
    missing: list[str] = []
    for key, env_keys in identity_sources.items():
        if _git_config_get(key) is not None:
            continue
        if any(os.environ.get(env_key, "").strip() for env_key in env_keys):
            continue
        missing.append(key)
    if missing:
        raise RuntimeError(
            "Missing git configuration: " + ", ".join(missing) + ".\n    " + _GIT_IDENTITY_HINT
        )


_UV_MISSING_HINT = (
    "uv was not found on PATH; install it from https://docs.astral.sh/uv/ and re-run."
)


def _preflight_uv() -> None:
    """Fail fast (before any disk write) when uv is not on PATH (audit L-K).

    ``_scaffold_project`` shells out to ``uv init`` as its very first step, so a
    missing uv used to surface as a bare ``FileNotFoundError`` traceback from
    deep inside the scaffold. Mirrored by bootstrap.ps1's ``Assert-UvAvailable``.
    """
    if shutil.which("uv") is None:
        raise RuntimeError(_UV_MISSING_HINT)


def _on_rmtree_error(func, path, exc):
    """Clear Windows' read-only bit and retry the removal (audit H-A).

    ``git add`` writes loose objects under ``.git/objects/`` with mode 0444,
    which Windows surfaces as FILE_ATTRIBUTE_READONLY. ``os.unlink`` on such a
    file raises ``PermissionError``, so a bare
    ``shutil.rmtree(..., ignore_errors=True)`` swallows the error and leaves the
    whole tree behind - after which every retry dies with ``FileExistsError``.
    """
    if not isinstance(exc, PermissionError):
        raise exc
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _manual_cleanup_command(project_dir: Path) -> str:
    """Return a copy-pasteable command that really removes ``project_dir``.

    The previous hint re-ran ``shutil.rmtree(..., ignore_errors=True)``, which
    fails on exactly the read-only ``.git/objects`` files that broke the
    rollback in the first place: it exited 0 while leaving the tree intact.
    """
    path_text = str(project_dir)
    if os.name == "nt":
        escaped = path_text.replace("'", "''")
        inner = f"Remove-Item -LiteralPath '{escaped}' -Recurse -Force"
        return f'powershell -NoProfile -Command "{inner}"'
    return f"rm -rf -- {shlex.quote(path_text)}"


def _rollback_project_dir(project_dir: Path) -> None:
    """Remove a partially scaffolded project so retries start from a clean slate."""
    if not project_dir.exists():
        return
    try:
        shutil.rmtree(project_dir, onexc=_on_rmtree_error)
    except Exception as exc:  # never mask the scaffold error that triggered this
        print(f"[!] Rollback error: {exc}", file=sys.stderr)
    if project_dir.exists():
        print(
            f"[!] Rollback could not remove {project_dir}; remove it manually before retrying:",
            file=sys.stderr,
        )
        print(f"    {_manual_cleanup_command(project_dir)}", file=sys.stderr)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="bootstrap.py",
        description="Bootstrap a standardized Python project with uv and Engineering Guardrails.",
        epilog=(
            "Examples:\n"
            "  uv run bootstrap.py my-api\n"
            "  uv run bootstrap.py batch-eval --platforms windows,linux --with-worker-pool\n"
            "  uv run bootstrap.py web-portal --ui fastapi\n"
            "  uv run bootstrap.py mac-win-tool --platforms windows,macos --ui textual\n"
            "  uv run bootstrap.py desktop-tool --ui desktop --release-mode nuitka-onedir\n"
            "  uv run bootstrap.py field-app --ui mobile\n"
            "  uv run bootstrap.py echo-bot --ui gradio\n"
            "  uv run bootstrap.py ai-studio --platforms all --ui streamlit --with-worker-pool"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "project_name",
        help="New project directory name (alphanumeric, dots, underscores, hyphens).",
    )

    parser.add_argument(
        "--platforms",
        nargs="+",
        default=["Windows"],
        help="Target OSes: windows, linux, macos, or all (comma or space separated, default: Windows).",
    )

    parser.add_argument(
        "--with-worker-pool",
        action="store_true",
        help="Include SQLite persistent AsyncWorkerPool and its test suite.",
    )
    parser.add_argument(
        "--ui",
        default="none",
        metavar="{" + ",".join(UI_STACK_CHOICES) + "}",
        help=(
            "Optional UI stack to scaffold (case-insensitive): streamlit, textual, "
            "fastapi, desktop, mobile, or gradio (default: no UI)."
        ),
    )
    parser.add_argument(
        "--release-mode",
        default=None,
        metavar="{" + ",".join(RELEASE_MODES) + "}",
        help=(
            "Desktop release packaging mode (case-insensitive, requires --ui desktop): "
            "onefile (default), onedir, nuitka-onefile, or nuitka-onedir."
        ),
    )
    parser.add_argument(
        "--template-dir",
        type=Path,
        default=DEFAULT_TEMPLATE_DIR,
        help="Directory containing template files (AGENTS.md, worker_pool.py, test_worker_pool.py).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Parent directory where the new project folder will be created (default: <script_dir>/projects).",
    )

    args = parser.parse_args(argv)
    if not PROJECT_NAME_RE.match(args.project_name):
        parser.error(
            f"Invalid project_name {args.project_name!r}. Must match {PROJECT_NAME_RE.pattern}"
        )
    try:
        _reject_unsafe_project_name(args.project_name)
    except ValueError as exc:
        parser.error(str(exc))
    raw_platforms = ",".join(args.platforms)
    try:
        _resolve_platforms(raw_platforms)
    except ValueError as exc:
        parser.error(str(exc))
    args.platforms = raw_platforms
    try:
        args.ui = _resolve_ui(args.ui)
    except ValueError as exc:
        parser.error(str(exc))
    # None means the flag was not passed; the scaffolded default is "onefile".
    if args.release_mode is None:
        args.release_mode = DEFAULT_RELEASE_MODE
    else:
        try:
            args.release_mode = _resolve_release_mode(args.release_mode)
        except ValueError as exc:
            parser.error(str(exc))
        if args.ui != "desktop":
            parser.error(
                f"--release-mode {args.release_mode!r} requires --ui desktop; "
                "the selected UI stack produces no desktop bundle to release."
            )
    return args


def _append_pyproject_config(pyproject_text: str) -> str:
    """Pin requires-python and append the pytest/ruff config blocks (audit L-5)."""
    pyproject_text = re.sub(
        r'requires-python\s*=\s*"[^"]+"',
        'requires-python = ">=3.12"',
        pyproject_text,
    )
    pyproject_text += (
        '\n[tool.pytest.ini_options]\npythonpath = ["."]\ntestpaths = ["tests"]\n\n'
        '[tool.ruff]\nline-length = 100\ntarget-version = "py312"\n'
    )
    return pyproject_text


def _render(template: str, pkg_name: str, platform_label: str) -> str:
    """Substitute project tokens.

    Both entrypoints template with plain strings plus these tokens (never f-strings
    or interpolated here-strings) so bootstrap.py and bootstrap.ps1 emit
    byte-identical files without brace/dollar escaping drift.
    """
    return template.replace("@@PKG@@", pkg_name).replace("@@PLATFORMS@@", platform_label)


def _build_ui_files(ui: str, pkg_name: str, platform_label: str) -> dict[str, str]:
    """Return the files contributed by the chosen UI stack (empty for `none`).

    Every entrypoint enables faulthandler, resolves its version through
    core.version.get_app_version(), and keeps business logic out of the UI layer.
    """
    files: dict[str, str] = {}

    if ui == "streamlit":
        files[".streamlit/config.toml"] = (
            '[theme]\nbase = "dark"\nbaseFontSize = 16\n\n[server]\n'
            'address = "127.0.0.1"\nheadless = true\n\n[browser]\n'
            "gatherUsageStats = false\n"
        )
        files["app.py"] = _render(
            """from __future__ import annotations

import faulthandler

import streamlit as st

from core.version import get_app_version

faulthandler.enable()

APP_NAME = "@@PKG@@"
PLATFORMS = "@@PLATFORMS@@"

st.set_page_config(page_title=APP_NAME, layout="wide")

st.title(APP_NAME)
st.caption(f"Version {get_app_version()} - target platforms: {PLATFORMS}")
st.info("Add views under `pages/`. Keep business logic in UI-free `core/` modules.")
""",
            pkg_name,
            platform_label,
        )

    elif ui == "textual":
        files["tui/__init__.py"] = ""
        files["tui/app.py"] = _render(
            '''from __future__ import annotations

import faulthandler

from textual.app import App, ComposeResult
from textual.widgets import Footer, Header, Static

from core.version import get_app_version

faulthandler.enable()

APP_NAME = "@@PKG@@"
PLATFORMS = "@@PLATFORMS@@"


class ProjectApp(App[None]):
    """Minimal Textual shell showing project identity."""

    TITLE = APP_NAME

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self._summary(), id="summary")
        yield Footer()

    def _summary(self) -> str:
        return f"[b]{APP_NAME}[/b]\\nVersion: {get_app_version()}\\nPlatforms: {PLATFORMS}"


if __name__ == "__main__":
    ProjectApp().run()
''',
            pkg_name,
            platform_label,
        )

    elif ui == "fastapi":
        files["web/__init__.py"] = ""
        files["web/app.py"] = _render(
            '''from __future__ import annotations

import faulthandler
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from core.version import get_app_version

faulthandler.enable()

APP_NAME = "@@PKG@@"
PLATFORMS = "@@PLATFORMS@@"
TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

app = FastAPI(title=APP_NAME, version=get_app_version())
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    """Render the landing page from web/templates/index.html."""
    return templates.TemplateResponse(
        request,
        "index.html",
        {"app_name": APP_NAME, "version": get_app_version(), "platforms": PLATFORMS},
    )


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    """Offline health probe returning status plus the resolved version."""
    return {"status": "ok", "version": get_app_version(), "platforms": PLATFORMS}
''',
            pkg_name,
            platform_label,
        )
        files["web/templates/index.html"] = _render(
            """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>@@PKG@@</title>
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    min-height: 100vh;
    display: grid;
    place-items: center;
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    background: #0f1115;
    color: #e6e6e6;
  }
  main {
    width: min(42rem, 92vw);
    padding: 2rem;
    border: 1px solid #262b33;
    border-radius: 12px;
    background: #151922;
  }
  h1 { margin: 0 0 0.25rem; font-size: 1.75rem; }
  p { margin: 0.35rem 0; color: #a8b3c4; }
  code { color: #7ee787; }
  footer { margin-top: 1.5rem; font-size: 0.85rem; color: #6b7688; }
</style>
</head>
<body>
<main>
  <h1>@@PKG@@</h1>
  <p>Version <code>{{ version }}</code></p>
  <p>Target platforms: <code>{{ platforms }}</code></p>
  <footer>API health: <code>GET /api/v1/health</code></footer>
</main>
</body>
</html>
""",
            pkg_name,
            platform_label,
        )
        files["tests/test_web_api.py"] = """from __future__ import annotations

from fastapi.testclient import TestClient

from web.app import app


def test_index_renders_html() -> None:
    with TestClient(app) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_health_endpoint_reports_status_and_version() -> None:
    with TestClient(app) as client:
        payload = client.get("/api/v1/health").json()
    assert payload["status"] == "ok"
    assert payload["version"]
"""

    elif ui == "desktop":
        files["desktop/__init__.py"] = ""
        files["desktop/app.py"] = _render(
            '''from __future__ import annotations

import faulthandler
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QVBoxLayout, QWidget

from core.version import get_app_version

# PyInstaller --windowed builds on Windows run with sys.stderr = None, where
# a bare faulthandler.enable() raises RuntimeError; guard it for frozen builds.
if sys.stderr is not None:
    faulthandler.enable()

APP_NAME = "@@PKG@@"
PLATFORMS = "@@PLATFORMS@@"


class MainWindow(QMainWindow):
    """Main application window showing project identity."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{get_app_version()}")
        self.resize(560, 320)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(8)

        heading = QLabel(APP_NAME)
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.setStyleSheet("font-size: 20px; font-weight: 600;")

        details = QLabel(f"Version: {get_app_version()}\\nPlatforms: {PLATFORMS}")
        details.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(heading)
        layout.addWidget(details)
        self.setCentralWidget(central)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
''',
            pkg_name,
            platform_label,
        )
        files["tests/test_desktop_smoke.py"] = '''from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_desktop_window_builds_offscreen() -> None:
    """Import desktop.app and construct the window without entering app.exec()."""
    code = (
        "from PySide6.QtWidgets import QApplication; "
        "from desktop.app import MainWindow; "
        "app = QApplication.instance() or QApplication([]); "
        "window = MainWindow(); "
        "assert window.windowTitle(); "
        "assert window.centralWidget() is not None; "
        "app.processEvents()"
    )
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )

    assert res.returncode == 0, res.stderr
'''

        files["scripts/package_desktop.py"] = _render(
            '''from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG_NAME = "@@PKG@@"
ENTRY_SCRIPT = ROOT / "desktop" / "app.py"

BACKENDS = ("pyinstaller", "nuitka")
# Unified packaging modes for the optional positional argument: each mode names
# the backend (pyinstaller | nuitka) and the bundle layout (onefile | onedir).
MODES = ("onedir", "onefile", "nuitka-onedir", "nuitka-onefile")
DEFAULT_MODE = "onedir"
IS_WINDOWS = os.name == "nt"
EXE_SUFFIX = ".exe" if IS_WINDOWS else ""
DIST_DIR = ROOT / "dist"

# Heavy Qt add-ons PySide6 would drag into the bundle without being used.
EXCLUDED_MODULES = (
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
)


def mode_parts(mode: str) -> tuple[str, bool]:
    """Split a packaging mode into the (backend, onefile) pair it selects."""
    backend = "nuitka" if mode.startswith("nuitka") else "pyinstaller"
    return backend, mode.endswith("onefile")


def add_data_arg() -> str:
    """Return the --add-data payload for assets/ with the platform separator."""
    separator = ";" if IS_WINDOWS else ":"
    return f"assets{separator}assets"


def build_command(*, backend: str, onefile: bool) -> list[str]:
    """Assemble the packaging command line for the selected backend."""
    if backend == "nuitka":
        return _nuitka_command(onefile=onefile)
    return _pyinstaller_command(onefile=onefile)


def _pyinstaller_command(*, onefile: bool) -> list[str]:
    """PyInstaller bundle: the fastest iteration loop, no C toolchain needed."""
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile" if onefile else "--onedir",
        "--windowed",
        "--noconfirm",
        "--clean",
        "--name",
        PKG_NAME,
        "--add-data",
        add_data_arg(),
        "--paths",
        str(ROOT),
        str(ENTRY_SCRIPT),
    ]
    for module in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", module])
    return cmd


def _nuitka_command(*, onefile: bool) -> list[str]:
    """Nuitka native C build: compiled artifact, needs a local C compiler."""
    cmd = [
        sys.executable,
        "-m",
        "nuitka",
        "--onefile" if onefile else "--standalone",
        "--assume-yes-for-downloads",
        "--enable-plugin=pyside6",
        f"--output-filename={PKG_NAME}{EXE_SUFFIX}",
        f"--output-dir={DIST_DIR.name}",
        "--include-data-dir=assets=assets",
    ]
    if IS_WINDOWS:
        cmd.append("--windows-console-mode=disable")
    cmd.append(str(ENTRY_SCRIPT))
    return cmd


def resolve_artifact(dist_dir: Path, pkg_name: str, *, backend: str, onefile: bool) -> Path:
    """Return the executable a finished build leaves behind under dist_dir."""
    executable = f"{pkg_name}{EXE_SUFFIX}"
    if onefile:
        return dist_dir / executable
    if backend == "nuitka":
        return dist_dir / "app.dist" / executable
    return dist_dir / pkg_name / executable


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=f"Build the portable {PKG_NAME} desktop bundle (PyInstaller or Nuitka).",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default=DEFAULT_MODE,
        choices=MODES,
        type=str.lower,
        help=(
            "Packaging mode (case-insensitive): onedir (default), onefile, "
            "nuitka-onedir, or nuitka-onefile."
        ),
    )
    parser.add_argument(
        "--backend",
        choices=BACKENDS,
        default=None,
        help="Packaging backend override; defaults to the backend implied by the mode.",
    )
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="Build one self-contained executable instead of a folder bundle.",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="Launch the packaged executable immediately after building.",
    )
    args = parser.parse_args(argv)

    mode_backend, mode_onefile = mode_parts(args.mode)
    # Explicit --backend / --onefile flags override the mode-derived values, so
    # release.yml and legacy scripts keep working unchanged.
    backend = args.backend if args.backend is not None else mode_backend
    onefile = args.onefile or mode_onefile
    print(f"[+] Building {backend} {args.mode} bundle for {PKG_NAME} (assets bundled)...")
    result = subprocess.run(build_command(backend=backend, onefile=onefile), cwd=ROOT, check=False)
    if result.returncode != 0:
        return result.returncode

    artifact = resolve_artifact(DIST_DIR, PKG_NAME, backend=backend, onefile=onefile)
    print(f"[OK] Portable executable: {artifact}")
    if args.run:
        if not artifact.exists():
            raise FileNotFoundError(f"Build artifact not found: {artifact}")
        print(f"[>] Launching {artifact}")
        subprocess.run([str(artifact)], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            pkg_name,
            platform_label,
        )

        # Raw string: the Inno Setup script carries literal backslashes
        # (..\dist, {#SourceDir}\*) that must never be treated as escapes.
        files["scripts/installer.iss"] = _render(
            r"""; Inno Setup installer script for @@PKG@@.
;
; Generated for --ui desktop projects and compiled by scripts/build_installer.py,
; which passes /DAppName, /DAppVersion and /DSourceDir on the ISCC command line,
; so the very same script packages both PyInstaller onedir bundles (dist\@@PKG@@)
; and Nuitka standalone bundles (dist\app.dist). Manual ISCC runs may override any
; default below by defining the symbol on the command line, e.g.:
;   ISCC.exe installer.iss /DAppName=@@PKG@@ /DAppVersion=1.0.0 /DSourceDir=..\dist\@@PKG@@

#ifndef AppName
  #define AppName "@@PKG@@"
#endif

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#ifndef SourceDir
  #define SourceDir "..\dist\@@PKG@@"
#endif

; Both backends name the Windows executable after the project (PyInstaller --name
; and Nuitka --output-filename), so every bundle contains @@PKG@@.exe.
#define AppExe "@@PKG@@.exe"

[Setup]
; Stable per-project identity derived from AppName: every generated project owns
; its own uninstall registry key instead of sharing one global GUID.
AppId={#AppName}-installer
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
; Per-user or system install: the wizard dialog lets the user choose, and the
; {autopf} / {autoprograms} / {autodesktop} constants adapt to that choice.
DefaultDirName={autopf}\{#AppName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultGroupName={#AppName}
; ISCC resolves relative OutputDir paths against this script's directory, so the
; installer always lands in the project's dist/ no matter where ISCC runs from.
OutputDir=..\dist
OutputBaseFilename={#AppName}-Setup
UninstallDisplayIcon={app}\{#AppExe}
; The bundles are 64-bit (PyInstaller / Nuitka on 64-bit Python).
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
""",
            pkg_name,
            platform_label,
        )

        files["scripts/build_installer.py"] = _render(
            r'''from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG_NAME = "@@PKG@@"
DIST_DIR = ROOT / "dist"
SCRIPTS_DIR = Path(__file__).resolve().parent
IS_WINDOWS = os.name == "nt"
IS_MACOS = sys.platform == "darwin"

BACKENDS = ("pyinstaller", "nuitka")
# (package_desktop.py mode, bundle folder) per backend: the installer always
# wraps the clean onedir bundle each backend leaves behind under dist/.
BACKEND_BUNDLE = {
    "pyinstaller": ("onedir", PKG_NAME),
    "nuitka": ("nuitka-onedir", "app.dist"),
}
INNO_SETUP_URL = "https://jrsoftware.org"
WINGET_PACKAGE_ID = "JRSoftware.InnoSetup"


def resolve_version() -> str:
    """Read the app version through core.version (single source of truth)."""
    sys.path.insert(0, str(ROOT))
    from core.version import get_app_version

    return get_app_version(PKG_NAME)


def build_bundle(backend: str) -> Path:
    """Step 1: build the clean onedir bundle with scripts/package_desktop.py."""
    mode, bundle_name = BACKEND_BUNDLE[backend]
    print(f"[+] Step 1/2: building the {backend} {mode} bundle...")
    result = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "package_desktop.py"), mode], cwd=ROOT, check=False
    )
    if result.returncode != 0:
        raise SystemExit(result.returncode)
    bundle = DIST_DIR / bundle_name
    if not bundle.is_dir():
        raise SystemExit(f"[!] Expected bundle directory not found: {bundle}")
    print(f"[+] Bundle ready: {bundle}")
    return bundle


def find_iscc() -> str | None:
    """Locate ISCC.exe on PATH or in the standard Inno Setup 6 folders."""
    found = shutil.which("ISCC")
    if found:
        return found
    local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Inno Setup 6"
        / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
        Path(local_app_data) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def install_iscc_via_winget() -> bool:
    """Silently install Inno Setup with winget; True when the install ran."""
    if shutil.which("winget") is None:
        print("[!] winget was not found; cannot install Inno Setup automatically.")
        return False
    print("[+] Inno Setup not found; installing via winget...")
    result = subprocess.run(
        [
            "winget",
            "install",
            "--id",
            WINGET_PACKAGE_ID,
            "--exact",
            "--silent",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ],
        check=False,
    )
    if result.returncode != 0:
        print(f"[!] winget exited with code {result.returncode}; install failed.")
        return False
    return True


def build_windows(bundle: Path, *, allow_winget: bool = True) -> int:
    """Step 2 (Windows): compile dist/<pkg>-Setup.exe with Inno Setup's ISCC."""
    iscc = find_iscc()
    # No ISCC yet? Try a silent winget install (opt out with --no-winget), then
    # re-probe PATH and the standard folders so a fresh install is found
    # without a shell restart.
    if iscc is None and allow_winget and install_iscc_via_winget():
        iscc = find_iscc()
    if iscc is None:
        print("[!] Inno Setup was not found (ISCC.exe is not installed).")
        print(f"    Install Inno Setup 6 from {INNO_SETUP_URL} (free), then re-run:")
        print("        uv run just installer")
        return 1
    version = resolve_version()
    print(f"[+] Step 2/2: compiling the Inno Setup installer with {iscc}...")
    result = subprocess.run(
        [
            iscc,
            f"/DAppName={PKG_NAME}",
            f"/DAppVersion={version}",
            f"/DSourceDir={bundle}",
            str(SCRIPTS_DIR / "installer.iss"),
        ],
        cwd=ROOT,
        check=False,
    )
    if result.returncode != 0:
        return result.returncode
    print(f"[OK] Installer ready: {DIST_DIR / (PKG_NAME + '-Setup.exe')}")
    return 0


def build_macos(bundle: Path) -> int:
    """Step 2 (macOS): wrap the standalone bundle into a UDZO .dmg with hdiutil."""
    version = resolve_version()
    dmg = DIST_DIR / f"{PKG_NAME}-{version}.dmg"
    print(f"[+] Step 2/2: creating {dmg.name} with hdiutil...")
    result = subprocess.run(
        [
            "hdiutil",
            "create",
            "-volname",
            PKG_NAME,
            "-srcfolder",
            str(bundle),
            "-ov",
            "-format",
            "UDZO",
            str(dmg),
        ],
        cwd=ROOT,
        check=False,
    )
    if result.returncode != 0:
        return result.returncode
    print(f"[OK] Disk image ready: {dmg}")
    return 0


# Debian architecture names keyed by platform.machine() for the .deb package.
DEBIAN_ARCHITECTURES = {
    "x86_64": "amd64",
    "amd64": "amd64",
    "aarch64": "arm64",
    "arm64": "arm64",
}

# POSIX sh preamble of the self-extracting installer. The compressed .tar.gz
# payload is appended verbatim after the trailing __ARCHIVE_BELOW__ marker line;
# the header locates it with awk + tail, so the file stays a valid shell script.
_LINUX_INSTALLER_SCRIPT = """#!/bin/sh
# @@PKG@@ self-extracting installer.
#
# Generated by scripts/build_installer.py. Zero external dependencies: it only
# needs a POSIX shell plus awk, tail, sha256sum, tar and gzip (present on any
# Linux).
#
#   sh <installer>.sh              install for the current user
#   sudo sh <installer>.sh         install system-wide under /opt
#   sh <installer>.sh --uninstall  remove everything it installed
set -eu

PKG="@@PKG@@"

# Root installs system-wide; ordinary users get a per-user install.
if [ "$(id -u)" = "0" ]; then
    INSTALL_DIR="/opt/$PKG"
    BIN_DIR="/usr/local/bin"
    DESKTOP_DIR="/usr/share/applications"
else
    INSTALL_DIR="$HOME/.local/opt/$PKG"
    BIN_DIR="$HOME/.local/bin"
    DESKTOP_DIR="$HOME/.local/share/applications"
fi
BIN_LINK="$BIN_DIR/$PKG"
DESKTOP_FILE="$DESKTOP_DIR/$PKG.desktop"

uninstall() {
    echo "Removing $PKG ..."
    rm -rf "$INSTALL_DIR"
    rm -f "$BIN_LINK"
    rm -f "$DESKTOP_FILE"
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
    fi
    echo "$PKG has been removed."
}

case "${1:-}" in
    --uninstall)
        uninstall
        exit 0
        ;;
esac

echo "Installing $PKG ..."
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT INT TERM

# The payload is the tar.gz stream that starts right after the marker below.
SKIP="$(awk '/^__ARCHIVE_BELOW__$/{print NR + 1; exit 0;}' "$0")"
PAYLOAD="$WORK_DIR/payload.tar.gz"
tail -n +"$SKIP" "$0" > "$PAYLOAD"

# Integrity gate: verify the payload digest before extracting anything.
EXPECTED_SHA="__PAYLOAD_SHA256__"
ACTUAL_SHA="$(sha256sum "$PAYLOAD" | awk '{print $1}')"
if [ "$EXPECTED_SHA" != "$ACTUAL_SHA" ]; then
    echo "Corrupt installer: payload SHA-256 mismatch." >&2
    echo "  expected: $EXPECTED_SHA" >&2
    echo "  actual:   $ACTUAL_SHA" >&2
    exit 1
fi

tar -xz -f "$PAYLOAD" -C "$WORK_DIR"

mkdir -p "$INSTALL_DIR"
cp -R "$WORK_DIR/$PKG/." "$INSTALL_DIR/"

mkdir -p "$BIN_DIR"
ln -sf "$INSTALL_DIR/$PKG" "$BIN_LINK"

mkdir -p "$DESKTOP_DIR"
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=$PKG
Exec=$BIN_LINK
Terminal=false
Categories=Utility;
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
fi

echo "$PKG installed to $INSTALL_DIR"
echo "Start it with: $BIN_LINK"
exit 0
__ARCHIVE_BELOW__
"""


def linux_deb_arch() -> str:
    """Map the machine architecture to a Debian package architecture name."""
    machine = platform.machine().lower()
    return DEBIAN_ARCHITECTURES.get(machine, machine)


def deb_control(version: str, arch: str) -> str:
    """Return the DEBIAN/control metadata for the generated package."""
    return f"""Package: {PKG_NAME}
Version: {version}
Section: utils
Priority: optional
Architecture: {arch}
Maintainer: {PKG_NAME} maintainers <noreply@example.com>
Description: {PKG_NAME} desktop application
 {PKG_NAME} native desktop build packaged for Linux.
"""


def deb_launcher() -> str:
    """Return the /usr/local/bin/<pkg> wrapper that execs the installed binary."""
    return f"""#!/bin/sh
exec /opt/{PKG_NAME}/{PKG_NAME} "$@"
"""


def deb_desktop_entry() -> str:
    """Return the /usr/share/applications/<pkg>.desktop menu entry."""
    return f"""[Desktop Entry]
Type=Application
Name={PKG_NAME}
Exec=/usr/local/bin/{PKG_NAME}
Terminal=false
Categories=Utility;
"""


def build_debian_package(bundle_dir: Path, version: str, dpkg_deb: str, deb_path: Path) -> int:
    """Stage a Debian tree in a temp dir and compile it with dpkg-deb."""
    arch = linux_deb_arch()
    with tempfile.TemporaryDirectory() as staging:
        deb_root = Path(staging) / "deb_root"
        debian_dir = deb_root / "DEBIAN"
        debian_dir.mkdir(parents=True)
        (debian_dir / "control").write_text(deb_control(version, arch), encoding="ascii")

        (deb_root / "opt").mkdir(parents=True, exist_ok=True)
        shutil.copytree(bundle_dir, deb_root / "opt" / PKG_NAME)

        bin_dir = deb_root / "usr" / "local" / "bin"
        bin_dir.mkdir(parents=True)
        launcher = bin_dir / PKG_NAME
        launcher.write_text(deb_launcher(), encoding="ascii")
        os.chmod(launcher, 0o755)

        apps_dir = deb_root / "usr" / "share" / "applications"
        apps_dir.mkdir(parents=True)
        (apps_dir / f"{PKG_NAME}.desktop").write_text(deb_desktop_entry(), encoding="ascii")

        result = subprocess.run(
            [dpkg_deb, "--build", "--root-owner-group", str(deb_root), str(deb_path)],
            cwd=ROOT,
            check=False,
        )
        return result.returncode


def build_linux(bundle_dir: Path, version: str) -> int:
    """Step 2 (Linux): tarball + self-extracting installer + optional .deb."""
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    base = f"{PKG_NAME}-{version}-linux"

    archive = DIST_DIR / f"{base}.tar.gz"
    print(f"[+] Step 2/2: creating {archive.name}...")
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(bundle_dir, arcname=PKG_NAME)
    print(f"[OK] Archive ready: {archive}")

    installer = DIST_DIR / f"{base}-installer.sh"
    print(f"[+] Step 2/2: creating {installer.name}...")
    payload = archive.read_bytes()
    script = _LINUX_INSTALLER_SCRIPT.replace(
        "__PAYLOAD_SHA256__", hashlib.sha256(payload).hexdigest()
    )
    with installer.open("wb") as handle:
        handle.write(script.encode("ascii"))
        handle.write(payload)
    os.chmod(installer, 0o755)
    print(f"[OK] Self-extracting installer ready: {installer}")

    dpkg_deb = shutil.which("dpkg-deb")
    if dpkg_deb is None:
        print("[i] dpkg-deb not found; skipping the .deb package.")
        return 0
    deb_path = DIST_DIR / f"{PKG_NAME}_{version}_{linux_deb_arch()}.deb"
    print(f"[+] Step 2/2: building {deb_path.name}...")
    code = build_debian_package(bundle_dir, version, dpkg_deb, deb_path)
    if code != 0:
        return code
    print(f"[OK] Debian package ready: {deb_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build a native installer from the desktop bundle: Inno Setup Setup.exe "
            "on Windows, hdiutil .dmg on macOS, and .tar.gz / .sh / .deb on Linux."
        ),
    )
    parser.add_argument(
        "backend",
        nargs="?",
        default="pyinstaller",
        choices=BACKENDS,
        type=str.lower,
        help="Bundle backend (case-insensitive): pyinstaller (default) or nuitka.",
    )
    parser.add_argument(
        "--no-winget",
        action="store_true",
        help="Never install Inno Setup automatically via winget on Windows.",
    )
    args = parser.parse_args(argv)

    bundle = build_bundle(args.backend)
    if IS_WINDOWS:
        return build_windows(bundle, allow_winget=not args.no_winget)
    if IS_MACOS:
        return build_macos(bundle)
    return build_linux(bundle, resolve_version())


if __name__ == "__main__":
    raise SystemExit(main())
''',
            pkg_name,
            platform_label,
        )

        files["tests/test_build_installer.py"] = '''from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_build_installer():
    """Import scripts/build_installer.py (scripts/ is not an importable package)."""
    spec = importlib.util.spec_from_file_location(
        "build_installer", ROOT / "scripts" / "build_installer.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResult:
    """Stand-in for subprocess.CompletedProcess with a fixed return code."""

    def __init__(self, returncode: int) -> None:
        self.returncode = returncode


def isolate_install_folders(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point every standard Inno Setup folder at an empty temp directory."""
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "pf-x86"))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))


def test_find_iscc_locates_iscc_under_program_files_x86(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = load_build_installer()
    iscc = tmp_path / "pf-x86" / "Inno Setup 6" / "ISCC.exe"
    iscc.parent.mkdir(parents=True)
    iscc.write_bytes(b"MZ")
    isolate_install_folders(monkeypatch, tmp_path)
    monkeypatch.setattr(module.shutil, "which", lambda name: None)

    assert module.find_iscc() == str(iscc)


def test_build_windows_auto_installs_iscc_via_winget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = load_build_installer()
    bundle = tmp_path / "dist" / module.PKG_NAME
    bundle.mkdir(parents=True)
    isolate_install_folders(monkeypatch, tmp_path)
    state = {"installed": False}
    winget_calls: list[list[str]] = []
    iscc_calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        if name == "winget":
            return "C:/fake/winget.exe"
        if name == "ISCC" and state["installed"]:
            return str(tmp_path / "Inno Setup 6" / "ISCC.exe")
        return None

    def fake_run(cmd: list[str], **kwargs: object) -> FakeResult:
        if cmd[0] == "winget":
            winget_calls.append(cmd)
            state["installed"] = True  # a successful install makes ISCC visible
            return FakeResult(0)
        iscc_calls.append(cmd)
        return FakeResult(0)

    monkeypatch.setattr(module.shutil, "which", fake_which)
    monkeypatch.setattr(module.subprocess, "run", fake_run)

    rc = module.build_windows(bundle)
    out = capsys.readouterr().out

    assert rc == 0
    assert "[+] Inno Setup not found; installing via winget..." in out
    assert winget_calls == [
        [
            "winget",
            "install",
            "--id",
            module.WINGET_PACKAGE_ID,
            "--exact",
            "--silent",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ]
    ]
    assert len(iscc_calls) == 1
    assert iscc_calls[0][0] == str(tmp_path / "Inno Setup 6" / "ISCC.exe")
    assert f"/DAppName={module.PKG_NAME}" in iscc_calls[0]
    assert any(arg.startswith("/DAppVersion=") for arg in iscc_calls[0])
    assert f"/DSourceDir={bundle}" in iscc_calls[0]
    assert iscc_calls[0][-1].endswith("installer.iss")


def test_build_windows_falls_back_when_winget_is_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = load_build_installer()
    bundle = tmp_path / "dist" / module.PKG_NAME
    bundle.mkdir(parents=True)
    isolate_install_folders(monkeypatch, tmp_path)

    def forbidden_run(cmd: list[str], **kwargs: object) -> FakeResult:
        raise AssertionError("no backend detected: subprocess.run must not be called")

    monkeypatch.setattr(module.shutil, "which", lambda name: None)
    monkeypatch.setattr(module.subprocess, "run", forbidden_run)

    rc = module.build_windows(bundle)
    out = capsys.readouterr().out

    assert rc == 1
    assert "https://jrsoftware.org" in out
    assert "uv run just installer" in out


def test_build_windows_falls_back_when_winget_install_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = load_build_installer()
    bundle = tmp_path / "dist" / module.PKG_NAME
    bundle.mkdir(parents=True)
    isolate_install_folders(monkeypatch, tmp_path)

    def fake_which(name: str) -> str | None:
        return "C:/fake/winget.exe" if name == "winget" else None

    def fake_run(cmd: list[str], **kwargs: object) -> FakeResult:
        assert cmd[0] == "winget"
        return FakeResult(1)  # winget reports a failed install

    monkeypatch.setattr(module.shutil, "which", fake_which)
    monkeypatch.setattr(module.subprocess, "run", fake_run)

    rc = module.build_windows(bundle)
    out = capsys.readouterr().out

    assert rc == 1
    assert "[+] Inno Setup not found; installing via winget..." in out
    assert "https://jrsoftware.org" in out


def test_build_windows_falls_back_when_iscc_still_missing_after_winget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = load_build_installer()
    bundle = tmp_path / "dist" / module.PKG_NAME
    bundle.mkdir(parents=True)
    isolate_install_folders(monkeypatch, tmp_path)
    calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return "C:/fake/winget.exe" if name == "winget" else None

    def fake_run(cmd: list[str], **kwargs: object) -> FakeResult:
        calls.append(cmd)
        return FakeResult(0)  # install "succeeds", yet ISCC never shows up

    monkeypatch.setattr(module.shutil, "which", fake_which)
    monkeypatch.setattr(module.subprocess, "run", fake_run)

    rc = module.build_windows(bundle)
    out = capsys.readouterr().out

    assert rc == 1
    assert calls and calls[0][0] == "winget"  # the auto-install really ran
    assert "https://jrsoftware.org" in out


def make_fake_bundle(module, tmp_path: Path) -> Path:
    """Create a minimal onedir-style bundle under a redirected DIST_DIR."""
    bundle = tmp_path / "dist" / module.PKG_NAME
    bundle.mkdir(parents=True)
    (bundle / module.PKG_NAME).write_bytes(b"fake-binary")
    (bundle / "internal.txt").write_text("payload")
    return bundle


def test_build_linux_creates_tarball_and_self_extracting_installer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Linux always emits the .tar.gz plus a 0755 self-extracting .sh installer."""
    module = load_build_installer()
    dist = tmp_path / "dist"
    monkeypatch.setattr(module, "DIST_DIR", dist)
    bundle = make_fake_bundle(module, tmp_path)

    chmod_calls: list[tuple[Path, int]] = []

    def fake_chmod(path: Path, mode: int, *args: object, **kwargs: object) -> None:
        chmod_calls.append((path, mode))

    monkeypatch.setattr(module.os, "chmod", fake_chmod)
    # No dpkg-deb on the test host: the .deb step must be skipped gracefully.
    monkeypatch.setattr(module.shutil, "which", lambda name: None)

    rc = module.build_linux(bundle, "1.2.3")
    out = capsys.readouterr().out

    assert rc == 0
    tarball = dist / f"{module.PKG_NAME}-1.2.3-linux.tar.gz"
    installer = dist / f"{module.PKG_NAME}-1.2.3-linux-installer.sh"
    assert tarball.is_file()
    assert installer.is_file()

    body = installer.read_bytes()
    assert body.startswith(b"#!/bin/sh")
    assert b"__ARCHIVE_BELOW__" in body
    assert b"--uninstall" in body
    # The .sh is marked executable (0o755) on every host platform.
    assert (installer, 0o755) in chmod_calls
    # dpkg-deb is absent, so no .deb is produced and the skip is reported.
    assert "dpkg-deb not found" in out
    assert not list(dist.glob("*.deb"))

    # The compressed payload is embedded verbatim right after the marker line.
    lines = body.splitlines()
    marker_at = next(i for i, line in enumerate(lines) if line == b"__ARCHIVE_BELOW__")
    offset = sum(len(line) + 1 for line in lines[: marker_at + 1])
    assert body[offset:] == tarball.read_bytes()
    # The header embeds the payload digest for the installer's sha256sum gate.
    assert module.hashlib.sha256(tarball.read_bytes()).hexdigest().encode() in body[:offset]


def test_build_linux_builds_deb_when_dpkg_deb_is_available(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """When dpkg-deb exists, build_linux stages a tree and invokes dpkg-deb --build."""
    module = load_build_installer()
    dist = tmp_path / "dist"
    monkeypatch.setattr(module, "DIST_DIR", dist)
    monkeypatch.setattr(module.platform, "machine", lambda: "x86_64")
    bundle = make_fake_bundle(module, tmp_path)

    staged: dict[str, object] = {}
    deb_calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return "/usr/bin/dpkg-deb" if name == "dpkg-deb" else None

    def fake_run(cmd: list[str], **kwargs: object) -> FakeResult:
        deb_calls.append(list(cmd))
        deb_root = Path(cmd[3])
        staged["control"] = (deb_root / "DEBIAN" / "control").read_text(encoding="ascii")
        staged["bundled_binary"] = (deb_root / "opt" / module.PKG_NAME / module.PKG_NAME).is_file()
        staged["launcher"] = (deb_root / "usr" / "local" / "bin" / module.PKG_NAME).read_text(
            encoding="ascii"
        )
        staged["desktop"] = (
            deb_root / "usr" / "share" / "applications" / f"{module.PKG_NAME}.desktop"
        ).read_text(encoding="ascii")
        return FakeResult(0)

    monkeypatch.setattr(module.shutil, "which", fake_which)
    monkeypatch.setattr(module.subprocess, "run", fake_run)

    rc = module.build_linux(bundle, "2.0.0")
    assert rc == 0
    assert len(deb_calls) == 1
    cmd = deb_calls[0]
    assert cmd[0] == "/usr/bin/dpkg-deb"
    assert "--build" in cmd and "--root-owner-group" in cmd
    assert cmd[-1] == str(dist / f"{module.PKG_NAME}_2.0.0_amd64.deb")

    control = str(staged["control"])
    assert "Architecture: amd64" in control
    assert "Section: utils" in control
    assert "Priority: optional" in control
    assert staged["bundled_binary"] is True
    assert str(staged["launcher"]).startswith("#!/bin/sh")
    assert f"Exec=/usr/local/bin/{module.PKG_NAME}" in str(staged["desktop"])


def test_linux_deb_arch_maps_machine_to_debian_arch(monkeypatch: pytest.MonkeyPatch) -> None:
    """platform.machine() maps onto Debian architectures (amd64 / arm64)."""
    module = load_build_installer()
    cases = [("x86_64", "amd64"), ("aarch64", "arm64"), ("arm64", "arm64")]
    for machine, expected in cases:
        monkeypatch.setattr(module.platform, "machine", lambda value=machine: value)
        assert module.linux_deb_arch() == expected
'''

    elif ui == "mobile":
        files["mobile/__init__.py"] = ""
        # Tracked empty directory for Tier 3 custom Flet/Flutter extensions.
        files["mobile/extensions/.gitkeep"] = ""
        files["mobile/app.py"] = _render(
            r'''from __future__ import annotations

import faulthandler
import os
import re
import sys
from pathlib import Path

import flet as ft

from core.version import get_app_version

# Windowed/frozen mobile builds can run with sys.stderr = None, where a bare
# faulthandler.enable() raises RuntimeError; guard it for those builds.
if sys.stderr is not None:
    faulthandler.enable()

APP_NAME = "@@PKG@@"
PLATFORMS = "@@PLATFORMS@@"

# Named launch profiles for `uv run just run [viewport]` / APP_VIEWPORT.
VIEWPORT_PROFILES: dict[str, tuple[int, int]] = {
    "android": (412, 915),  # modern 20:9 Android phone (default)
    "iphone": (393, 852),  # modern 19.5:9 iPhone
    "compact": (375, 667),  # small-screen phone
    "tablet": (768, 1024),  # portrait tablet
}
DEFAULT_VIEWPORT = "android"
CUSTOM_VIEWPORT_RE = re.compile(r"^(\d+)x(\d+)$")

# Project root (mobile/app.py -> parents[1]); APP_VIEWPORT persists in .env there.
ROOT = Path(__file__).resolve().parents[1]

# Native mobile OSes own their screen geometry: build_ui() only resizes the
# window when running on a desktop/web platform.
NATIVE_MOBILE_PLATFORMS = (ft.PagePlatform.ANDROID, ft.PagePlatform.IOS)


def _read_dotenv_viewport(dotenv_path: Path | None = None) -> str | None:
    """Return APP_VIEWPORT from the project .env, or None when unset.

    Zero-dependency parser: skips blank lines and `#` comments and strips
    optional matching quotes. Defaults to ROOT / ".env".
    """
    path = dotenv_path if dotenv_path is not None else ROOT / ".env"
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or not line.startswith("APP_VIEWPORT="):
            continue
        value = line.partition("=")[2].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1].strip()
        return value or None
    return None


def _parse_viewport(spec: str) -> tuple[int, int] | None:
    """Resolve one token to (width, height): profile key or WIDTHxHEIGHT."""
    if spec in VIEWPORT_PROFILES:
        return VIEWPORT_PROFILES[spec]
    match = CUSTOM_VIEWPORT_RE.match(spec)
    if match is not None:
        width, height = int(match.group(1)), int(match.group(2))
        if width > 0 and height > 0:
            return width, height
    return None


def resolve_viewport(spec: str | None = None) -> tuple[int, int]:
    """Resolve the launch viewport to (width, height).

    Precedence: explicit *spec* > APP_VIEWPORT environment variable >
    APP_VIEWPORT in .env (survives reboots) > DEFAULT_VIEWPORT. A *spec* is a
    VIEWPORT_PROFILES key ("android", "iphone", "compact", "tablet") or a
    WIDTHxHEIGHT resolution; anything unparseable falls back to the default.
    """
    candidates: list[str] = []
    if spec is not None and spec.strip():
        candidates.append(spec.strip())
    env_value = os.environ.get("APP_VIEWPORT", "")
    if env_value.strip():
        candidates.append(env_value.strip())
    dotenv_value = _read_dotenv_viewport()
    if dotenv_value is not None and dotenv_value.strip():
        candidates.append(dotenv_value.strip())
    candidates.append(DEFAULT_VIEWPORT)
    for candidate in candidates:
        resolved = _parse_viewport(candidate)
        if resolved is not None:
            return resolved
    return VIEWPORT_PROFILES[DEFAULT_VIEWPORT]


def build_ui(page: ft.Page) -> None:
    """Populate *page* with the mobile-first shell; keep logic in core/."""
    page.title = APP_NAME
    if page.platform not in NATIVE_MOBILE_PLATFORMS:
        width, height = resolve_viewport()
        page.window.width = width
        page.window.height = height
        page.window.resizable = True
    page.add(
        ft.SafeArea(
            ft.Column(
                [
                    ft.Text(APP_NAME, size=28, weight=ft.FontWeight.BOLD),
                    ft.Text(f"Version {get_app_version()}"),
                    ft.Text(f"Platforms: {PLATFORMS}"),
                    ft.Divider(),
                    ft.Text(
                        "Business logic lives in UI-free core/ modules; native "
                        "hardware wiring goes through mobile/extensions/."
                    ),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=12,
            ),
            expand=True,
        )
    )


def main(page: ft.Page) -> None:
    """Flet entry point: populate the page via build_ui."""
    build_ui(page)


if __name__ == "__main__":
    ft.run(main)
''',
            pkg_name,
            platform_label,
        )

        files["scripts/build_mobile.py"] = _render(
            '''from __future__ import annotations

import argparse
import subprocess
import sys

# Build targets understood by `flet build`, mirrored by the CLI choices below.
TARGETS = ("apk", "aab", "ipa", "web", "windows", "linux", "macos")
DEFAULT_TARGET = "apk"


def build_command(target: str) -> list[str]:
    """Assemble the `flet build` command line for the selected target."""
    return [sys.executable, "-m", "flet.cli", "build", target]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a @@PKG@@ bundle with the Flet CLI (`flet build`).",
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=DEFAULT_TARGET,
        choices=TARGETS,
        type=str.lower,
        help=(
            "Build target (case-insensitive): apk (default), aab, ipa, web, "
            "windows, linux, or macos."
        ),
    )
    args = parser.parse_args(argv)
    print(f"[+] Building Flet target '{args.target}' for @@PKG@@ ...")
    result = subprocess.run(build_command(args.target), check=False)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
''',
            pkg_name,
            platform_label,
        )

        files["tests/test_mobile_smoke.py"] = r'''from __future__ import annotations

import types

import flet as ft

import mobile.app as mobile_app
from mobile.app import APP_NAME, build_ui, main


class DummyPage:
    """Lightweight offline stand-in for flet.Page: records controls only."""

    def __init__(self) -> None:
        self.title = ""
        self.controls: list[ft.Control] = []
        self.window = types.SimpleNamespace(width=0, height=0, resizable=False)
        self.platform = ft.PagePlatform.WINDOWS

    def add(self, *controls: ft.Control) -> None:
        self.controls.extend(controls)


def test_mobile_app_imports_offline() -> None:
    """mobile.app imports with no display, window, or network socket."""
    assert APP_NAME
    assert callable(build_ui)
    assert callable(main)


def test_build_ui_populates_dummy_page() -> None:
    page = DummyPage()
    build_ui(page)
    assert page.title == APP_NAME
    assert len(page.controls) == 1
    assert isinstance(page.controls[0], ft.SafeArea)


def test_build_ui_applies_default_viewport_to_window(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("APP_VIEWPORT", raising=False)
    monkeypatch.setattr(mobile_app, "ROOT", tmp_path)
    page = DummyPage()
    build_ui(page)
    assert (page.window.width, page.window.height) == (412, 915)
    assert page.window.resizable is True


def test_build_ui_skips_window_resize_on_android(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("APP_VIEWPORT", raising=False)
    monkeypatch.setattr(mobile_app, "ROOT", tmp_path)
    page = DummyPage()
    page.platform = ft.PagePlatform.ANDROID
    build_ui(page)
    assert (page.window.width, page.window.height) == (0, 0)
    assert page.window.resizable is False


def test_resolve_viewport_profiles_and_custom_resolution() -> None:
    assert mobile_app.resolve_viewport("android") == (412, 915)
    assert mobile_app.resolve_viewport("iphone") == (393, 852)
    assert mobile_app.resolve_viewport("tablet") == (768, 1024)
    assert mobile_app.resolve_viewport("480x960") == (480, 960)


def test_read_dotenv_viewport_parses_app_viewport(tmp_path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("# comment\n\nAPP_VIEWPORT=360x800\n", encoding="utf-8")
    assert mobile_app._read_dotenv_viewport(dotenv) == "360x800"


def test_resolve_viewport_reads_dotenv_when_env_unset(monkeypatch, tmp_path) -> None:
    (tmp_path / ".env").write_text("APP_VIEWPORT=iphone\n", encoding="utf-8")
    monkeypatch.delenv("APP_VIEWPORT", raising=False)
    monkeypatch.setattr(mobile_app, "ROOT", tmp_path)
    assert mobile_app.resolve_viewport() == (393, 852)


def test_resolve_viewport_env_overrides_dotenv(monkeypatch, tmp_path) -> None:
    (tmp_path / ".env").write_text("APP_VIEWPORT=tablet\n", encoding="utf-8")
    monkeypatch.setattr(mobile_app, "ROOT", tmp_path)
    monkeypatch.setenv("APP_VIEWPORT", "compact")
    assert mobile_app.resolve_viewport() == (375, 667)


def test_resolve_viewport_invalid_spec_falls_back_to_default(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("APP_VIEWPORT", raising=False)
    monkeypatch.setattr(mobile_app, "ROOT", tmp_path)
    assert mobile_app.resolve_viewport("invalid") == (412, 915)


def test_main_delegates_to_build_ui() -> None:
    page = DummyPage()
    main(page)
    assert page.controls
'''

    elif ui == "gradio":
        files["ui/__init__.py"] = ""
        files["ui/app.py"] = _render(
            '''from __future__ import annotations

import faulthandler
import sys

import gradio as gr

from core.version import get_app_version

# Gradio demos can be launched where sys.stderr is None (windowed/frozen
# builds), where a bare faulthandler.enable() raises RuntimeError; guard it.
if sys.stderr is not None:
    faulthandler.enable()

APP_NAME = "@@PKG@@"
PLATFORMS = "@@PLATFORMS@@"


def echo(message: str) -> str:
    """Sample interaction: echo the message back with a deterministic status."""
    text = message.strip()
    if not text:
        return "Status: idle - type a message and press Send."
    return f"Status: ok - received {len(text)} character(s): {text}"


def build_demo() -> gr.Blocks:
    """Build the Gradio Blocks demo; keep business logic in UI-free core/."""
    # analytics_enabled=False keeps the demo 100% offline: gradio would
    # otherwise fire a telemetry request in a background thread on build.
    with gr.Blocks(title=APP_NAME, analytics_enabled=False) as demo:
        gr.Markdown(
            f"# {APP_NAME}\\n\\n"
            f"Version `{get_app_version()}` - target platforms: {PLATFORMS}.\\n\\n"
            "Business logic lives in UI-free `core/` modules; `build_demo()` never "
            "touches the network."
        )
        message = gr.Textbox(label="Message", placeholder="Type a message ...")
        status = gr.Textbox(
            label="Status",
            value="Status: idle - type a message and press Send.",
            interactive=False,
        )
        send = gr.Button("Send", variant="primary")
        send.click(fn=echo, inputs=message, outputs=status)
    return demo


def main() -> None:
    build_demo().launch(server_name="127.0.0.1", server_port=7860)


if __name__ == "__main__":
    main()
''',
            pkg_name,
            platform_label,
        )

        files["tests/test_gradio_smoke.py"] = '''from __future__ import annotations

import asyncio
import socket

import gradio as gr
import pytest

from ui.app import APP_NAME, build_demo, echo


def test_build_demo_constructs_blocks_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """build_demo() returns a gr.Blocks without starting a server or socket."""

    async def _build() -> gr.Blocks:
        return build_demo()

    # Create the event loop FIRST: on Windows its self-pipe legitimately uses
    # one transient loopback socketpair, so it must exist before the guards.
    loop = asyncio.new_event_loop()
    try:

        def _fail(*args: object, **kwargs: object) -> None:
            raise AssertionError("build_demo() must stay offline: no server, no socket")

        # launch() is the only path that binds a port and serves the Blocks app.
        monkeypatch.setattr(gr.Blocks, "launch", _fail)
        # Guard every socket entry point so construction itself cannot open one.
        monkeypatch.setattr(socket.socket, "bind", _fail)
        monkeypatch.setattr(socket.socket, "listen", _fail)
        monkeypatch.setattr(socket.socket, "accept", _fail)
        monkeypatch.setattr(socket.socket, "connect", _fail)

        # gradio's queue() reuses the running loop when one exists
        # (safe_get_lock), so building inside a live loop keeps build_demo()
        # free of event-loop self-pipe sockets.
        demo = loop.run_until_complete(_build())
    finally:
        loop.close()

    assert isinstance(demo, gr.Blocks)
    assert APP_NAME


def test_echo_round_trips_message_with_status() -> None:
    assert "idle" in echo("   ")
    assert "ok" in echo("hello")
    assert "hello" in echo("hello")
'''

    return files


def _build_templates(
    pkg_name: str,
    platform_label: str,
    ci_matrix: str,
    ui: str = "none",
    release_mode: str = DEFAULT_RELEASE_MODE,
) -> dict[str, str]:
    today = date.today().isoformat()
    compile_targets = " ".join(_compile_targets(ui))
    ui_launch = UI_LAUNCH[ui]
    files: dict[str, str] = {}

    files[".gitignore"] = (
        ".env\n.venv/\n__pycache__/\n*.py[cod]\n.pytest_cache/\n.ruff_cache/\n"
        "*.db\n*.db-wal\n*.db-shm\n/projects/\n"
        "build/\ndist/\n*.spec\n"
        "models/\ntools/\nruns/\n.cache/\nROADMAP.md\nPATCHES.md\n"
    )
    files[".gitattributes"] = (
        "* text=auto eol=lf\n*.bat text eol=crlf\n*.cmd text eol=crlf\n*.ps1 text eol=crlf\n"
    )
    files[".pre-commit-config.yaml"] = PRE_COMMIT_CONFIG
    env_example = (
        "# Security reminder: never commit real credentials.\n"
        "# Copy this file to .env (git-ignored) and fill in only the keys your app\n"
        "# needs. Placeholder key lines are intentionally absent so a stray\n"
        "# `git add -A` can never leak them. Examples:\n"
        "#   OPENAI_API_KEY=sk-...\n"
        "#   ANTHROPIC_API_KEY=sk-ant-...\n"
    )
    if ui == "mobile":
        # Mobile-only: APP_VIEWPORT persists the preferred launch viewport
        # (`uv run just run [viewport]`) across terminal sessions and reboots.
        env_example += (
            "\n# Mobile viewport for `uv run just run [viewport]`:\n"
            "# android (412x915, default), iphone (393x852), compact (375x667),\n"
            "# tablet (768x1024), or any WIDTHxHEIGHT (e.g. 480x960). Uncomment\n"
            "# to persist the preferred size across terminal sessions and reboots.\n"
            "# APP_VIEWPORT=android\n"
        )
    files[".env.example"] = env_example
    files["assets/catalog.json"] = "{}\n"
    files["core/__init__.py"] = ""

    files["core/version.py"] = f'''from __future__ import annotations

from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version

FALLBACK_VERSION = "0.1.0"


@lru_cache(maxsize=4)
def get_app_version(package_name: str = "{pkg_name}") -> str:
    try:
        return version(package_name)
    except PackageNotFoundError:
        return FALLBACK_VERSION


def get_user_agent(app_name: str = "{pkg_name}") -> str:
    return f"{{app_name}}/{{get_app_version(app_name)}}"
'''

    files["core/io_utils.py"] = '''from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


def resource_path(relative_path: str | Path) -> Path:
    """Resolve a bundled resource for dev, PyInstaller and Nuitka standalone runs.

    PyInstaller exposes its unpack directory as sys._MEIPASS. Nuitka standalone
    has no _MEIPASS and keeps this module at <bundle root>/core/io_utils.py, so
    parents[1] is the bundle root there - the very same expression that yields
    the project root during development. Both packagers therefore resolve
    resources identically and no caller has to know which one produced the run.
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass) / relative_path
    return Path(__file__).resolve().parents[1] / relative_path


def atomic_write_text(path: str | Path, content: str, *, encoding: str = "utf-8") -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def atomic_write_json(path: str | Path, data: Any) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\\n"
    atomic_write_text(path, payload, encoding="utf-8")


def sha256_json(data: Any) -> str:
    canonical = json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path, *, chunk_size: int = 65536) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()
'''

    files["main.py"] = f'''from __future__ import annotations

import faulthandler

from core.version import get_app_version

faulthandler.enable()


def main() -> None:
    print(f"{pkg_name} v{{get_app_version()}} ready.")


if __name__ == "__main__":
    main()
'''
    files["scripts/bump.py"] = """from __future__ import annotations

import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEMVER_RE = re.compile(r"^\\d+\\.\\d+\\.\\d+$")


def _run(cmd: list[str], *, check: bool = True) -> str:
    res = subprocess.run(
        cmd, cwd=ROOT, text=True, capture_output=True, encoding="utf-8", check=False
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"Command failed ({' '.join(cmd)}): {res.stderr.strip()}")
    return res.stdout.strip()


def main() -> None:
    if len(sys.argv) != 2 or not SEMVER_RE.match(sys.argv[1]):
        sys.exit("Usage: uv run python scripts/bump.py <MAJOR.MINOR.PATCH>")
    new_ver = sys.argv[1]

    # Verify the suite BEFORE mutating anything: a red repo must never end up
    # half-bumped (pyproject.toml, core/version.py and CHANGELOG.md untouched).
    _run(["uv", "run", "pytest"])

    _run(["uv", "version", new_ver])

    version_file = ROOT / "core" / "version.py"
    v_text = version_file.read_text(encoding="utf-8")
    v_text = re.sub(r'FALLBACK_VERSION\\s*=\\s*"[^"]+"', f'FALLBACK_VERSION = "{new_ver}"', v_text)
    version_file.write_text(v_text, encoding="utf-8")

    latest_tag = _run(["git", "describe", "--tags", "--abbrev=0"], check=False)
    if latest_tag:
        log_range = f"{latest_tag}..HEAD"
    else:
        # No tag yet: scope the first changelog to the commits AFTER the root
        # bootstrap commit so it never re-lists the scaffold itself.
        root_commit = _run(["git", "rev-list", "--max-parents=0", "HEAD"], check=False)
        log_range = f"{root_commit}..HEAD" if root_commit else "HEAD"
    raw_commits = _run(["git", "log", log_range, "--pretty=format:%s"], check=False).splitlines()

    added, fixed, changed = [], [], []
    for msg in raw_commits:
        clean = msg.strip()
        if not clean or clean.startswith("chore(release):"):
            continue
        if clean.startswith("feat"):
            added.append(f"- {clean}")
        elif clean.startswith("fix"):
            fixed.append(f"- {clean}")
        else:
            changed.append(f"- {clean}")

    sections = [f"## [v{new_ver}] - {date.today().isoformat()}"]
    if added:
        sections.extend(["### Added", *added])
    if changed:
        sections.extend(["### Changed", *changed])
    if fixed:
        sections.extend(["### Fixed", *fixed])
    if len(sections) == 1:
        sections.extend(["### Changed", f"- Release v{new_ver}."])

    entry = "\\n".join(sections) + "\\n\\n"
    changelog = ROOT / "CHANGELOG.md"
    existing = changelog.read_text(encoding="utf-8") if changelog.exists() else "# Changelog\\n\\n"
    if existing.startswith("# Changelog\\n\\n"):
        updated = "# Changelog\\n\\n" + entry + existing[len("# Changelog\\n\\n") :]
    else:
        updated = "# Changelog\\n\\n" + entry + existing
    changelog.write_text(updated, encoding="utf-8")

    print(f"Bumped to v{new_ver} after a green test run.")


if __name__ == "__main__":
    main()
"""

    files[".github/workflows/ci.yml"] = f"""name: CI
on:
  push:
    paths-ignore: ["**.md", "LICENSE", "assets/readme/**"]
  pull_request:
    paths-ignore: ["**.md", "LICENSE", "assets/readme/**"]
permissions:
  contents: read
concurrency:
  group: ${{{{ github.workflow }}}}-${{{{ github.ref }}}}
  cancel-in-progress: true
jobs:
  test:
    timeout-minutes: 15
    strategy:
      matrix:
        os: {ci_matrix}
    runs-on: ${{{{ matrix.os }}}}
    env:
      PYTHONUTF8: "1"
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2
      - run: uv sync --locked
      - run: uv run ruff check .
      - run: uv run ruff format --check .
      - run: uv run python -W error::SyntaxWarning -m compileall -q -qq {compile_targets}
      - run: uv run pytest
"""

    files[".github/workflows/release.yml"] = r"""name: Release
on:
  push:
    branches: [main, master]
    paths: ["pyproject.toml", "CHANGELOG.md"]
permissions:
  contents: read
jobs:
  release:
    permissions:
      contents: write
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
      - name: Publish or Update GitHub Release
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          VERSION=$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')
          TAG="v${VERSION}"
          if ! grep -q "^## \[v${VERSION}\]" CHANGELOG.md; then
            echo "CHANGELOG.md has no '## [v${VERSION}]' section; skipping the release."
            exit 0
          fi
          awk -v ver="$VERSION" '$0 ~ "^## \\[v"ver"\\]" {p=1; next} /^## \[v/ && p {exit} p {print}' CHANGELOG.md | { grep -v '^TODO:' || true; } > notes.md
          [ -s notes.md ] || echo "Release $TAG" > notes.md
          if gh release view "$TAG" >/dev/null 2>&1; then
            gh release edit "$TAG" --notes-file notes.md
          else
            git tag "$TAG" && git push origin "$TAG"
            gh release create "$TAG" --title "$TAG" --notes-file notes.md
          fi
"""

    # Desktop projects swap the tag/notes publisher for the configurable
    # build-and-publish pipeline, whose workflow_dispatch defaults come from
    # --release-mode. Non-desktop projects keep the template above verbatim.
    if ui == "desktop":
        release_backend, release_bundle = _release_mode_parts(release_mode)
        files[".github/workflows/release.yml"] = (
            DESKTOP_RELEASE_YML.replace("@@PKG@@", pkg_name)
            .replace("@@RUNNERS@@", ci_matrix)
            .replace("@@BACKEND@@", release_backend)
            .replace("@@BUNDLE@@", release_bundle)
        )

    files["tests/test_app_version.py"] = """from __future__ import annotations

import tomllib
from pathlib import Path

from core.version import FALLBACK_VERSION, get_app_version, get_user_agent


def test_version_parity() -> None:
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    declared = data["project"]["version"]
    pkg = data["project"]["name"]
    assert get_app_version(pkg) == declared
    assert FALLBACK_VERSION == declared
    assert get_user_agent(pkg) == f"{pkg}/{declared}"
"""

    files["tests/test_cold_import.py"] = """from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEAVY_MODULES = (
    "torch",
    "transformers",
    "openai",
    "pandas",
    "polars",
    "huggingface_hub",
    "streamlit",
    "textual",
    "fastapi",
    "PySide6",
    "flet",
    "gradio",
)


def test_main_cold_import_has_no_heavy_leaks() -> None:
    code = (
        "import sys, main; "
        f"leaked = [m for m in {HEAVY_MODULES!r} if m in sys.modules]; "
        "assert not leaked, f'Heavy modules leaked on cold import: {leaked}'"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )

    assert res.returncode == 0, res.stderr
"""

    files["tests/test_io_utils.py"] = '''from __future__ import annotations

import sys
from pathlib import Path

import pytest

from core import io_utils
from core.io_utils import (
    atomic_write_json,
    atomic_write_text,
    resource_path,
    sha256_file,
    sha256_json,
)


def test_atomic_write_and_sha256(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    data = {"b": 2, "a": 1}
    atomic_write_json(target, data)
    assert target.read_text(encoding="utf-8") == '{\\n  "b": 2,\\n  "a": 1\\n}\\n'
    assert sha256_json({"a": 1, "b": 2}) == sha256_json(data)
    assert len(sha256_file(target)) == 64

    txt = tmp_path / "note.txt"
    atomic_write_text(txt, "merhaba")
    assert txt.read_text(encoding="utf-8") == "merhaba"

    with pytest.raises(ValueError):
        sha256_json({"bad": float("nan")})


def test_resource_path_resolves_dev_and_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """resource_path targets the project root, or sys._MEIPASS inside a bundle."""
    root = Path(__file__).resolve().parents[1]
    assert resource_path("assets/catalog.json") == root / "assets" / "catalog.json"

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert resource_path("assets/catalog.json") == tmp_path / "assets" / "catalog.json"


def test_resource_path_resolves_nuitka_standalone_layout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nuitka standalone sets no sys._MEIPASS: assets sit next to the bundle root."""
    bundle_root = Path(tmp_path).resolve() / "app.dist"
    module_file = bundle_root / "core" / "io_utils.py"
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(io_utils, "__file__", str(module_file))

    assert resource_path("assets/catalog.json") == bundle_root / "assets" / "catalog.json"
'''

    package_recipe = ""
    if ui == "desktop":
        package_recipe = (
            "\npackage *args:\n"
            "    uv run python scripts/package_desktop.py {{args}}\n"
            "\ninstaller *args:\n"
            "    uv run python scripts/build_installer.py {{args}}\n"
        )
    build_mobile_recipe = ""
    if ui == "mobile":
        build_mobile_recipe = (
            "\nbuild-mobile *args:\n    uv run python scripts/build_mobile.py {{args}}\n"
        )

    # Mobile `run` takes an optional viewport (named profile or WIDTHxHEIGHT);
    # the empty default lets APP_VIEWPORT in .env (or DEFAULT_VIEWPORT) decide.
    # The cross-platform Python wrapper forwards the override and exit code.
    run_recipe = ""
    if ui == "mobile":
        run_recipe = (
            'run viewport="":\n'
            '    uv run python -c "import os, subprocess, sys; '
            "v = sys.argv[1].strip() if len(sys.argv) > 1 else ''; "
            "os.environ.update({'APP_VIEWPORT': v} if v else {}); "
            "raise SystemExit(subprocess.call(['flet', 'run', 'mobile/app.py']))\" "
            '"{{viewport}}"\n'
        )
    else:
        run_recipe = f"run:\n    {UI_LAUNCH[ui]}\n"

    files["justfile"] = f"""set windows-shell := ["powershell.exe", "-NoLogo", "-Command"]

default:
    @just --list

{run_recipe}{package_recipe}{build_mobile_recipe}
test:
    uv run pytest

lint:
    uv run ruff check .
    uv run ruff format --check .
    uv run python -W error::SyntaxWarning -m compileall -q -qq {compile_targets}

fmt:
    uv run ruff format .

check: lint test

bump version:
    uv run python scripts/bump.py {{{{version}}}}
"""

    files["CHANGELOG.md"] = (
        f"# Changelog\n\n## [v0.1.0] - {today}\n### Added\n"
        f"- **Initial Project Bootstrap:** Configured `uv` workspace ({platform_label}), "
        "single-source versioning, atomic I/O with SHA-256 sealing, offline test guards, "
        "justfile shortcuts, and CI/Release workflows.\n"
    )

    files[
        "docs/adr/0001-architecture.md"
    ] = f"""# ADR-0001: Initial Architecture & Engineering Guardrails

- **Date:** {today}
- **Status:** Accepted
- **Target Platforms:** {platform_label}
- **UI Stack:** {ui}

## Context
This repository targets **{platform_label}** and requires fast cold-start performance, strict offline testability, cross-platform UTF-8 safety, and deterministic data integrity from day one.

## Decision
1. **Target Platform Scope ({platform_label}):** Enforce native OS telemetry and CI checks strictly for {platform_label}.
2. **UI / Core Separation:** Keep all business logic, persistence, and API clients inside UI-free `core/` modules.
   The generated **{ui}** UI layer is a thin adapter over `core/`: every UI entrypoint enables
   `faulthandler`, resolves its version via `core.version.get_app_version()`, and never owns domain logic.
   Launch it with `uv run just run` (`{ui_launch}`).
3. **Atomic Persistence & Integrity:** Write state/config files atomically via `core.io_utils` and seal critical artifacts/records with `sha256_json` / `sha256_file`.
4. **Progressive Hardening:** Start with lightweight offline `pytest` suites and `ruff` linting; introduce heavy stress/mutation testing only after core interfaces stabilize.

## Consequences
- Every core module stays 100% unit-testable without UI or network dependencies.
- Future architectural shifts must be recorded as sequential `docs/adr/000N-*.md` files.
"""
    return files


# Short human label per UI stack, used in the README metadata block.
UI_STACK_LABEL = {
    "none": "none (CLI only)",
    "streamlit": "streamlit",
    "textual": "textual",
    "fastapi": "fastapi",
    "desktop": "desktop",
    "mobile": "mobile (Flet)",
    "gradio": "gradio",
}

# Comment appended to the generated `uv run just run` line in Quick Start.
UI_RUN_HINT = {
    "none": "smoke-test the CLI entry point",
    "streamlit": "start the Streamlit UI",
    "textual": "start the Textual TUI",
    "fastapi": "serve the API on 127.0.0.1:8000",
    "desktop": "open the PySide6 desktop window",
    "mobile": "start the Flet mobile app",
    "gradio": "serve the Gradio UI on 127.0.0.1:7860",
}

# Tree fragments contributed by each UI stack. Every line is pre-padded so the
# `#` comment column stays aligned at column 26, matching the base tree.
# HEAD renders before assets/, MID between core/ and docs/adr/, TAIL after docs/adr/.
UI_TREE_HEAD = {
    "streamlit": ["|-- .streamlit/           # config.toml (theme + 127.0.0.1 server)"],
}
UI_TREE_MID = {
    "desktop": [
        "|-- desktop/              # PySide6 desktop package",
        "|   |-- __init__.py",
        "|   `-- app.py            # QMainWindow + QApplication shell",
    ],
}
UI_TREE_TAIL = {
    "streamlit": ["|-- pages/                # multipage Streamlit views"],
    "textual": [
        "|-- tui/                  # Textual TUI package",
        "|   |-- __init__.py",
        "|   `-- app.py            # App shell: name, version, platforms",
    ],
    "fastapi": [
        "|-- web/                  # FastAPI application package",
        "|   |-- __init__.py",
        "|   |-- app.py            # GET / and GET /api/v1/health",
        "|   `-- templates/        # index.html landing page",
    ],
    "mobile": [
        "|-- mobile/               # Flet mobile app package",
        "|   |-- __init__.py",
        "|   |-- app.py            # build_ui(page) + main(page) Flet shell",
        "|   `-- extensions/       # custom Flutter extensions (.gitkeep)",
    ],
    "gradio": [
        "|-- ui/                   # Gradio web UI package",
        "|   |-- __init__.py",
        "|   `-- app.py            # build_demo() Blocks + launch on 127.0.0.1:7860",
    ],
}
UI_TREE_FILES = {
    "streamlit": ["|-- app.py                # Streamlit entry point (wide layout)"],
}

# Per-stack note rendered under "## UI Stack" (empty string for `none`).
UI_NOTES = {
    "none": "",
    "streamlit": (
        "`app.py` is the entry point and `pages/` holds multipage views; "
        "`.streamlit/config.toml` pins the dark theme and the 127.0.0.1 server."
    ),
    "textual": (
        "`tui/app.py` defines the `App` subclass and runs via `python -m tui.app`; "
        "add screens/widgets without touching `core/`."
    ),
    "fastapi": (
        "`web/app.py` renders `web/templates/index.html` at `/` and exposes "
        "`GET /api/v1/health`; `tests/test_web_api.py` covers both offline."
    ),
    "desktop": (
        "`desktop/app.py` builds the `QMainWindow` and runs via `python -m desktop.app`; "
        "`tests/test_desktop_smoke.py` builds it headlessly offscreen."
    ),
    "mobile": (
        "`mobile/app.py` builds the Flet shell through `build_ui(page)` and launches via "
        "`flet run mobile/app.py`; `scripts/build_mobile.py [target]` drives `flet build`, "
        "and `tests/test_mobile_smoke.py` populates a dummy page fully offline."
    ),
    "gradio": (
        "`ui/app.py` builds the `gr.Blocks` demo via `build_demo()` and serves it on "
        "127.0.0.1:7860 (`python -m ui.app`); `tests/test_gradio_smoke.py` constructs "
        "the Blocks fully offline - no server, no sockets."
    ),
}


def _build_readme(
    pkg_name: str,
    platform_label: str,
    *,
    ui: str = "none",
    with_worker_pool: bool = False,
) -> str:
    """Build the structured README.md front page for the new project.

    Content is ASCII-only with LF endings (written via _write_utf8), so
    bootstrap.py and bootstrap.ps1 emit byte-identical files (UTF-8, no BOM)
    and .gitattributes never reports line-ending warnings. Sections mirror the
    generated layout: dynamic platform/toolchain/UI context, Quick Start, justfile
    shortcuts, an accurate Project Structure tree, and a Roadmap & Notes
    placeholder the developer expands as the project matures.
    """
    today = date.today().isoformat()
    launch = UI_LAUNCH[ui]
    run_cmd = "uv run just run [viewport]" if ui == "mobile" else "uv run just run"

    lines = [
        f"# {pkg_name}",
        "",
        "_One-line description of what this project does (edit me)._",
        "",
        f"- **Target platforms:** {platform_label}",
        f"- **UI Stack:** {UI_STACK_LABEL[ui]}",
        "- **Toolchain:** Python managed by [uv](https://docs.astral.sh/uv/) with a locked `uv.lock`",
        "- **Standards:** [AGENTS.md](AGENTS.md) engineering guardrails apply from the first commit",
        "",
        "## Quick Start",
        "",
        "```bash",
        "uv sync          # install dependencies from uv.lock",
        f"{run_cmd}  # {UI_RUN_HINT[ui]}",
        "```",
    ]

    if ui == "mobile":
        lines += [
            "",
            "`uv run just run` takes an optional viewport - a named profile or a "
            "`WIDTHxHEIGHT` resolution - that sizes the Flet desktop window:",
            "",
            "```bash",
            "uv run just run         # android (412x915) - default profile",
            "uv run just run iphone  # 393x852",
            "uv run just run compact # 375x667",
            "uv run just run tablet  # 768x1024",
            "uv run just run 480x960 # any custom WIDTHxHEIGHT",
            "```",
            "",
            "Without an argument the viewport resolves from `APP_VIEWPORT` in `.env` "
            "(which persists across terminal sessions and reboots), then from the "
            "`android` default; an exported `APP_VIEWPORT` environment variable "
            "overrides `.env` and a command-line argument overrides both. Copy "
            "`.env.example` to `.env` and uncomment to pin a profile:",
            "",
            "```",
            "APP_VIEWPORT=iphone",
            "```",
            "",
            "Native Android/iOS runs keep the OS-managed screen size, and every "
            "launch still ends in `flet run mobile/app.py`.",
        ]
    elif ui != "none":
        lines += [
            "",
            "`uv run just run` expands to:",
            "",
            "```bash",
            launch,
            "```",
        ]

    lines += [
        "",
        "## UI Stack",
        "",
    ]
    if ui == "none":
        lines.append(
            "No UI framework is installed. `main.py` is the single entry point; add a UI "
            "later by re-running the bootstrap with `--ui <stack>`."
        )
    else:
        lines.append(f"The **{ui}** stack is wired in. {UI_NOTES[ui]}")
        lines.append(
            "Every UI entrypoint enables `faulthandler`, resolves its version through "
            "`core.version.get_app_version()`, and keeps business logic in UI-free `core/`."
        )

    if ui == "desktop":
        lines += [
            "",
            "## Portable Packaging",
            "",
            "`scripts/package_desktop.py` bundles `assets/` and is driven by two "
            "offline-ready backends, both installed as dev dependencies, through one "
            "unified command:",
            "",
            "```bash",
            "uv run just package [onedir|onefile|nuitka-onedir|nuitka-onefile] [--run]",
            "```",
            "",
            "- `onedir` *(default)* - PyInstaller folder bundle: a fast (~20 s) windowed "
            f"build in `dist/{pkg_name}/`.",
            "- `onefile` - PyInstaller single standalone executable directly in `dist/`.",
            "- `nuitka-onedir` - Nuitka native C standalone bundle in `dist/app.dist/`.",
            "- `nuitka-onefile` - Nuitka native C single-file executable directly in `dist/`.",
            "",
            "Nuitka modes are slower to build, but ship translated C instead of bytecode "
            "for IP protection and extra runtime speed; they require a local C compiler "
            "(MSVC, MinGW64, gcc, clang). The recipe forwards every argument, so append "
            "`--run` to build and launch in one step "
            "(`uv run just package nuitka-onefile --run`). The legacy `--backend` / "
            "`--onefile` flags remain available as per-invocation overrides for "
            "`release.yml` and custom scripts.",
            "",
            "Pick PyInstaller for a quick iteration loop, Nuitka when the deliverable must "
            "be a compiled artifact. `core.io_utils.resource_path()` resolves assets "
            "identically in dev, PyInstaller (`sys._MEIPASS`) and Nuitka standalone runs.",
            "",
            "`uv run just installer [pyinstaller|nuitka]` turns a bundle into end-user "
            "setup media: `scripts/build_installer.py` rebuilds the matching onedir "
            "bundle, then wraps it into "
            f"`dist/{pkg_name}-Setup.exe` with Inno Setup on Windows (installed "
            "automatically via `winget` when missing, or manually from "
            "[jrsoftware.org](https://jrsoftware.org)), a `.dmg` via `hdiutil` on macOS, "
            "and on Linux a portable `.tar.gz` archive, a zero-dependency "
            "self-extracting `-linux-installer.sh`, and a native `.deb` package "
            "(built automatically whenever `dpkg-deb` is available).",
            "",
            "**Portable vs. Installer: Which Should You Choose?**",
            "",
            "| Scenario | Command | Why |",
            "| --- | --- | --- |",
            "| Zero-install run (USB stick, restricted or locked-down PC) | "
            "`uv run just package onedir` / `nuitka-onedir` | Self-contained folder in "
            "`dist/`; no installer, no admin rights |",
            "| Quick single-file sharing (chat, e-mail, download) | "
            "`uv run just package onefile` / `nuitka-onefile` | One executable to copy; "
            "slightly slower first launch |",
            "| End-user distribution (shortcuts + uninstaller) | "
            "`uv run just installer pyinstaller` / `nuitka` | Windows `Setup.exe` with "
            "Start Menu/Desktop shortcuts and uninstaller; macOS `.dmg`; Linux `.tar.gz`, "
            "self-extracting `.sh` and `.deb` |",
        ]

    if ui == "mobile":
        lines += [
            "",
            "## Mobile Builds & Hardware Access",
            "",
            f"`mobile/app.py` is the Flet entry point for {pkg_name}: `build_ui(page)` "
            "renders a mobile-first `SafeArea`/`Column` shell showing the project name, "
            "the resolved version, and the target platforms, while `main(page)` stays a "
            "thin adapter - all business logic lives in UI-free `core/` modules. Native "
            "hardware access is layered in three tiers (see AGENTS.md section 9):",
            "",
            "1. **Tier 1 - built-in Flet sensor plugins**: declare `permissions` and "
            "`dependencies` (`flet-camera`, `flet-geolocator`) under `[tool.flet]` in "
            "`pyproject.toml`.",
            "2. **Tier 2 - native OS bridges**: `pyjnius` (Android) / `pyobjus` (iOS) "
            "reach Bluetooth/NFC through the `[tool.flet.android]` / `[tool.flet.ios]` "
            "recipes plus manifest / Info.plist permissions in the same block.",
            "3. **Tier 3 - custom Flutter extensions**: hand-written plugin code lives "
            "under `mobile/extensions/`.",
            "",
            "`tests/test_mobile_smoke.py` populates a dummy `Page` fully offline, and "
            "device/web bundles are built through `scripts/build_mobile.py`, which "
            "forwards the optional target (case-insensitive, default `apk`) to "
            "`python -m flet.cli build`:",
            "",
            "```bash",
            "uv run just build-mobile [apk|aab|ipa|web|windows|linux|macos]",
            "```",
            "",
            "Android/iOS builds need the usual Flet toolchains (Android SDK / Xcode); "
            "the `web` target only needs `uv sync`.",
        ]

    run_entry = ("uv run just run", "launch the UI stack (see Quick Start)")
    if ui == "mobile":
        run_entry = (
            "uv run just run [viewport]",
            "launch Flet UI: android|iphone|compact|tablet|WIDTHxHEIGHT",
        )
    just_recipes = [
        ("uv run just", "list all recipes"),
        run_entry,
    ]
    if ui == "desktop":
        just_recipes += [
            (
                "uv run just package [mode]",
                "build desktop bundle (dist/): onedir, onefile, nuitka-onedir, nuitka-onefile",
            ),
            (
                "uv run just installer [backend]",
                "build native installer (Setup.exe / .dmg / .sh / .deb)",
            ),
        ]
    if ui == "mobile":
        just_recipes += [
            (
                "uv run just build-mobile [target]",
                "build Flet bundle: apk, aab, ipa, web, windows, linux, macos",
            ),
        ]
    just_recipes += [
        ("uv run just test", "pytest suite (offline, CI-parity)"),
        ("uv run just lint", "ruff check + ruff format --check + compileall gate"),
        ("uv run just check", "lint + test in one shot"),
        ("uv run just bump 0.2.0", "SemVer bump + CHANGELOG.md update + tests"),
    ]
    # Comment column: two spaces past the longest recipe, but never tighter than
    # the historical width so non-desktop READMEs keep their previous layout.
    comment_col = max(25, max(len(cmd) for cmd, _ in just_recipes) + 2)
    lines += [
        "",
        "## Development & Quality",
        "",
        "Everyday tasks are wired through the generated [justfile](justfile):",
        "",
        "```bash",
    ]
    lines += [f"{cmd:<{comment_col}}# {note}" for cmd, note in just_recipes]
    lines += [
        "```",
        "",
        "## Project Structure",
        "",
        "```text",
        ".",
        "|-- .github/workflows/    # ci.yml (test matrix) + release.yml (tag & notes)",
        "|-- .pre-commit-config.yaml # local ruff check + ruff format --check hooks (offline)",
    ]
    lines += UI_TREE_HEAD.get(ui, [])
    lines += [
        "|-- assets/               # externalized rules & catalogs (catalog.json)",
        "|-- core/",
        "|   |-- __init__.py",
        "|   |-- version.py        # single-source cached version resolver",
    ]
    if with_worker_pool:
        lines += [
            "|   |-- io_utils.py       # atomic writes (fsync + os.replace) + SHA-256 sealing",
            "|   `-- worker_pool.py    # SQLite persistent async worker pool + tests",
        ]
    else:
        lines.append(
            "|   `-- io_utils.py       # atomic writes (fsync + os.replace) + SHA-256 sealing"
        )
    lines += UI_TREE_MID.get(ui, [])
    lines.append("|-- docs/adr/             # architecture decision records (ADR-0001)")
    lines += UI_TREE_TAIL.get(ui, [])
    lines += [
        "|-- scripts/",
    ]
    if ui == "desktop":
        lines += [
            "|   |-- bump.py            # SemVer bump + CHANGELOG generator",
            "|   |-- build_installer.py # Native installer builder (Inno Setup / .dmg / .tar.gz / .sh / .deb)",
            "|   |-- installer.iss      # Inno Setup template (parameterized via /D flags)",
            "|   `-- package_desktop.py # PyInstaller / Nuitka portable build script",
        ]
    elif ui == "mobile":
        lines += [
            "|   |-- bump.py           # SemVer bump + CHANGELOG generator",
            "|   `-- build_mobile.py   # Flet `flet build` wrapper (apk/aab/ipa/web/...)",
        ]
    else:
        lines.append("|   `-- bump.py           # SemVer bump + CHANGELOG generator")
    if ui in ("fastapi", "desktop", "mobile", "gradio"):
        marker = {
            "fastapi": "test_web_api.py",
            "desktop": "test_desktop_smoke.py",
            "mobile": "test_mobile_smoke.py",
            "gradio": "test_gradio_smoke.py",
        }[ui]
        lines.append(f"|-- tests/                # offline pytest suite (incl. {marker})")
    else:
        lines.append("|-- tests/                # offline pytest suite")
    lines += UI_TREE_FILES.get(ui, [])
    lines += [
        "|-- AGENTS.md             # engineering standards & guardrails",
        "|-- CHANGELOG.md",
        "|-- justfile              # task shortcuts: run, test, lint, fmt, check, bump",
        "|-- main.py               # entry point (faulthandler enabled)",
        "|-- pyproject.toml        # version, ruff & pytest configuration",
        "`-- README.md             # this file - expand it as the project matures",
        "```",
        "",
        "## Roadmap & Notes",
        "",
        "- [ ] Describe goals, usage, and configuration here as the project matures.",
        "- [ ] Record significant design decisions in `docs/adr/000N-*.md` files.",
        "- [ ] Track near-term milestones and free-form notes below.",
        "",
        "---",
        "",
        f"_Generated on {today} by the project bootstrap template. Edit freely._",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    _, platform_label, ci_matrix = _resolve_platforms(args.platforms)

    base_dir = args.output_dir.resolve()
    project_dir = base_dir / args.project_name

    if project_dir.exists():
        raise FileExistsError(f"Target directory already exists: {project_dir}")

    # H-2/L-K preflight: verify uv exists and git can stamp the bootstrap
    # commit BEFORE creating anything, so a missing tool or a missing identity
    # fails immediately with actionable instructions instead of leaving a
    # half-scaffolded project behind.
    _preflight_uv()
    _preflight_git_identity()

    base_dir.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        # --no-workspace keeps the new project standalone even when base_dir sits
        # inside another uv workspace (uv-spark's own projects/ tree): without it
        # uv registers the directory as a workspace member and resolves .venv and
        # uv.lock at the workspace root instead of inside the project. _run() also
        # exports UV_NO_WORKSPACE=1 for every uv call of the scaffold.
        _run(
            ["uv", "init", "--no-package", "--no-workspace", "--vcs", "git", args.project_name],
            cwd=base_dir,
        )
        created = True
        _scaffold_project(args, platform_label, ci_matrix, base_dir, project_dir)
    except BaseException:
        # H-2/L-3 rollback: only remove a directory this run actually created,
        # so a pre-existing or concurrently created target is never deleted.
        if created:
            _rollback_project_dir(project_dir)
        raise

    print(
        f"\n[OK] '{args.project_name}' ({platform_label}, ui={args.ui}) "
        f"bootstrapped in '{project_dir}'!"
    )
    return 0


def _scaffold_project(
    args: argparse.Namespace,
    platform_label: str,
    ci_matrix: str,
    base_dir: Path,
    project_dir: Path,
) -> None:
    """Create and validate one scaffolded project (runs inside main()'s rollback)."""
    pkg_name = re.sub(r"[^a-z0-9]+", "-", args.project_name.lower()).strip("-")
    template_dir: Path = args.template_dir.resolve()

    templates = _build_templates(pkg_name, platform_label, ci_matrix, args.ui, args.release_mode)
    for rel, content in templates.items():
        _write_utf8(project_dir / rel, content)

    # UI-stack files (app.py / tui/ / web/ / desktop/ and their tests).
    for rel, content in _build_ui_files(args.ui, pkg_name, platform_label).items():
        _write_utf8(project_dir / rel, content)

    # Streamlit keeps an empty pages/ package dir; git needs a tracked placeholder.
    if args.ui == "streamlit":
        (project_dir / "pages").mkdir(parents=True, exist_ok=True)
        _write_utf8(project_dir / "pages" / ".gitkeep", "")

    # Structured README.md replaces the blank file created by `uv init`.
    _write_utf8(
        project_dir / "README.md",
        _build_readme(
            pkg_name,
            platform_label,
            ui=args.ui,
            with_worker_pool=args.with_worker_pool,
        ),
    )

    agents_src = template_dir / "AGENTS.md"
    if agents_src.is_file():
        _write_utf8(project_dir / "AGENTS.md", agents_src.read_text(encoding="utf-8"))
        print("[+] AGENTS.md copied from template directory.")
    else:
        print(f"[!] Warning: AGENTS.md not found in {template_dir}", file=sys.stderr)

    if args.with_worker_pool:
        wp_src = template_dir / "worker_pool.py"
        wp_test_src = template_dir / "test_worker_pool.py"
        if not wp_src.is_file():
            raise FileNotFoundError(f"Template not found: {wp_src}")
        if not wp_test_src.is_file():
            raise FileNotFoundError(f"Test template not found: {wp_test_src}")
        _write_utf8(project_dir / "core" / "worker_pool.py", wp_src.read_text(encoding="utf-8"))
        _write_utf8(
            project_dir / "tests" / "test_worker_pool.py",
            wp_test_src.read_text(encoding="utf-8"),
        )
        print("[+] core/worker_pool.py and tests/test_worker_pool.py copied.")

    pyproject_path = project_dir / "pyproject.toml"
    pyproject_text = _append_pyproject_config(pyproject_path.read_text(encoding="utf-8"))
    _write_utf8(pyproject_path, pyproject_text)

    for package in UI_PACKAGES[args.ui]:
        _run(["uv", "add", package], cwd=project_dir)

    dev_packages = ["pytest", "ruff", "rust-just", "pre-commit"]
    if args.ui == "desktop":
        dev_packages += ["pyinstaller", "nuitka"]
    _run(["uv", "add", "--dev", *dev_packages], cwd=project_dir)

    # The Flet hardware & permissions block is appended AFTER every `uv add`
    # rewrite: uv would otherwise slot [dependency-groups] between the
    # [tool.flet] table and its trailing tier comments. org/product stay the
    # only active keys; all three hardware tiers remain commented recipes.
    if args.ui == "mobile":
        pyproject_text = pyproject_path.read_text(encoding="utf-8")
        pyproject_text += MOBILE_FLET_TOML.replace("@@PKG@@", pkg_name)
        _write_utf8(pyproject_path, pyproject_text)

    _run(["uv", "run", "ruff", "check", "."], cwd=project_dir)
    _run(["uv", "run", "ruff", "format", "--check", "."], cwd=project_dir)
    _run(
        [
            "uv",
            "run",
            "python",
            "-W",
            "error::SyntaxWarning",
            "-m",
            "compileall",
            "-q",
            "-qq",
            *_compile_targets(args.ui),
        ],
        cwd=project_dir,
    )
    _run(["uv", "run", "pytest"], cwd=project_dir)

    if not (project_dir / "uv.lock").is_file():
        raise RuntimeError("uv.lock was not generated!")

    # Stage inside the project's own repository. ``uv init --vcs git`` skips
    # VCS initialization when the target already lives inside a git worktree
    # (exactly the case when scaffolding into ./projects/<name> of a
    # git-initialized uv-spark), so without this the ``git add`` below would
    # resolve to the ancestor repository, where an unanchored ``projects/``
    # ignore rule makes it exit 1 with "The following paths are ignored by one
    # of your .gitignore files". Initializing the nested repository here is
    # what makes staging immune to that ancestor rule (and to the uv-spark
    # root ``.gitignore`` even before it is anchored).
    if not (project_dir / ".git").exists():
        _run(["git", "init"], cwd=project_dir)
    # ``-c core.excludesFile=`` disables any user-global exclude file for this
    # one command, so a global ``projects/`` (or ``*``) entry cannot break the
    # bootstrap commit either; ``-A`` stages adds, edits and deletions in one
    # pass.
    _run(["git", "-c", "core.excludesFile=", "add", "-A", "--", "."], cwd=project_dir)
    _run(
        [
            "git",
            "commit",
            "-m",
            f"chore: bootstrap project structure ({platform_label}, ui={args.ui}) "
            "with uv and guardrails",
        ],
        cwd=project_dir,
    )


if __name__ == "__main__":
    raise SystemExit(main())
