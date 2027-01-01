<p align="center">
  <img src="assets/banner.svg" alt="uv-spark banner" width="100%">
</p>

<h1 align="center">
  <img src="assets/logo.svg" alt="uv-spark logo" width="38" height="38" valign="middle">
  &nbsp;uv-spark
</h1>

<p align="center">
  <strong>English</strong> | <a href="README.tr.md"><strong>Türkçe</strong></a>
</p>

---

**`uv-spark`** is a cross-platform, zero-dependency Python (`bootstrap.py`) and Windows PowerShell (`bootstrap.ps1`) project scaffolder built on [uv](https://astral.sh). Unlike Cookiecutter or Copier templates that only generate empty library skeletons, `uv-spark` scaffolds **production-ready CLI, Web/API, TUI, Desktop, and Mobile applications** with deterministic `uv.lock` environments, AI-agent engineering guardrails (`AGENTS.md`), offline test suites, and native OS installer builders in a single command.

## Why `uv-spark` Stands Out

| Capability | Typical `uv` Templates (Cookiecutter / Copier) | `uv-spark` |
| :--- | :--- | :--- |
| **Template Engine** | Requires `cookiecutter` or `copier` + Jinja2 | **Zero external dependencies** (`bootstrap.py` + native `bootstrap.ps1`) |
| **Entrypoint Parity** | Single Python/Jinja pipeline | **Byte-for-byte identical outputs** from both Python and PowerShell |
| **UI & App Stacks** | Generic `src/` package only | **6 full stacks** (`streamlit`, `textual`, `fastapi`, `desktop`, `mobile`, `gradio`) + CLI core |
| **Desktop Binaries & Installers** | Manual setup required | **PyInstaller + Nuitka C compilation** + **Inno Setup (`Setup.exe`), `.dmg`, `.deb`, `.sh`** |
| **Mobile App & Hardware** | Not supported | **Flet (Flutter) mobile stack** with viewport presets & 3-tier Bluetooth/NFC/sensor scaffolding |
| **AI Agent Guardrails** | None | **Built-in `AGENTS.md` + `ADR-0001`** preventing cold-import leaks and architectural drift |
| **Offline Quality Gates** | Basic `pytest` | **100% offline** `ruff check`, `ruff format --check`, `compileall`, `pytest`, and local `pre-commit` |

## Prerequisites

- **Python 3.12+**
- **[uv](https://astral.sh)** (`0.5+` recommended)
- **Git** (configured with `user.name` and `user.email`)

## Quick Start

### 1. Clone `uv-spark`

```bash
git clone https://github.com/ismailozbakir/uv-spark
cd uv-spark
```

### 2. Cross-Platform (`bootstrap.py` — Windows, Linux, macOS)

```bash
uv run bootstrap.py my-api
uv run bootstrap.py batch-eval --platforms windows,linux --with-worker-pool
uv run bootstrap.py web-portal --ui fastapi
uv run bootstrap.py mac-win-tool --platforms windows,macos --ui textual
uv run bootstrap.py desktop-tool --platforms windows,macos --ui desktop --release-mode nuitka-onefile
uv run bootstrap.py field-app --platforms all --ui mobile
uv run bootstrap.py echo-bot --ui gradio
uv run bootstrap.py ai-studio --platforms all --ui streamlit --with-worker-pool
```

### 3. Windows Native PowerShell (`bootstrap.ps1`)

```powershell
.\bootstrap.ps1 my-api
.\bootstrap.ps1 batch-eval -Platforms windows,linux -WithWorkerPool
.\bootstrap.ps1 web-portal -Ui fastapi
.\bootstrap.ps1 mac-win-tool -Platforms windows,macos -Ui textual
.\bootstrap.ps1 desktop-tool -Ui desktop -ReleaseMode nuitka-onedir
.\bootstrap.ps1 field-app -Ui mobile
.\bootstrap.ps1 echo-bot -Ui gradio
.\bootstrap.ps1 ai-studio -Platforms all -Ui streamlit -WithWorkerPool
```

## CLI Options Reference

| Python (`bootstrap.py`) | PowerShell (`bootstrap.ps1`) | Description |
| :--- | :--- | :--- |
| `project_name` | `-ProjectName` | New project directory name (`[A-Za-z0-9][A-Za-z0-9._-]*`; Windows reserved device names blocked). |
| `--platforms ...` | `-Platforms ...` | Target OSes for CI & ADR-0001: `windows`, `linux`, `macos`, or `all` (default: `Windows`). |
| `--ui <stack>` | `-Ui <stack>` | Optional UI stack: `streamlit`, `textual`, `fastapi`, `desktop`, `mobile`, `gradio` (default: no UI). |
| `--release-mode <mode>` | `-ReleaseMode <mode>` | Desktop GitHub Release mode (`--ui desktop` only): `onefile` (default), `onedir`, `nuitka-onefile`, `nuitka-onedir`. |
| `--with-worker-pool` | `-WithWorkerPool` | Includes zero-dependency SQLite persistent `AsyncWorkerPool` and its test suite. |
| `--template-dir <path>` | `-TemplateDir <path>` | Directory containing `AGENTS.md`, `worker_pool.py`, `test_worker_pool.py` (default: script dir). |
| `--output-dir <path>` | `-OutputDir <path>` | Parent directory for the new project folder (default: `<script_dir>/projects`). |

## Desktop Packaging & Native Installers (`--ui desktop`)

- **Portable Bundles (`uv run just package`):**
  ```bash
  uv run just package [onedir|onefile|nuitka-onedir|nuitka-onefile] [--run]
  ```
- **Native OS Installers (`uv run just installer`):**
  ```bash
  uv run just installer [pyinstaller|nuitka] [--no-winget]
  ```
  - **Windows:** Compiles `dist/<pkg>-Setup.exe` via Inno Setup (auto-installs via `winget` when missing unless `--no-winget` is passed).
  - **macOS:** Creates a compressed `dist/<pkg>-<version>.dmg` disk image via native `hdiutil`.
  - **Linux:** Builds `.tar.gz`, a SHA-256-verified self-extracting `-linux-installer.sh` (`--uninstall`), and `.deb` (when `dpkg-deb` is available).

## Mobile Development & 3-Tier Hardware Access (`--ui mobile`)

```bash
uv run just run              # android (412x915) or APP_VIEWPORT from .env
uv run just run iphone       # 393x852
uv run just run compact      # 375x667
uv run just run tablet       # 768x1024
uv run just run 480x960      # any custom WIDTHxHEIGHT
uv run just build-mobile apk # apk, aab, ipa, web, windows, linux, macos
```

Pre-configured in `pyproject.toml` (`[tool.flet]`) and `mobile/extensions/` with 3 tiers: built-in Flet sensor plugins (`flet-camera`, `flet-geolocator`), native OS bridges (`pyjnius` / `pyobjus` for Bluetooth & NFC), and custom Flutter extensions.

## Everyday `just` Commands in Generated Projects

```bash
uv run just              # list all available recipes
uv run just run          # launch the application or UI stack
uv run just test         # run offline pytest suite
uv run just lint         # run ruff check, ruff format --check, and compileall SyntaxWarning gate
uv run just fmt          # auto-format code with ruff format
uv run just check        # run all lint, formatting, and test gates in one shot
uv run just bump 0.2.0   # run tests, bump SemVer, update CHANGELOG.md
```

## 🛠️ Maintainer: Versioning & Releases

`uv-spark` maintains its own releases with the same automation pattern it teaches generated projects - but strictly repo-scoped: the scaffold templates (`bootstrap.py`, `bootstrap.ps1`, `worker_pool.py`, `AGENTS.md`) are never version-anchored to this repository, and generated projects keep their own `version` field and `uv run just bump` recipe.

### Version anchor

- [`pyproject.toml`](pyproject.toml) → `[project] version` is the single source of truth (kept in sync with `uv.lock` by `uv version`; `package = false` - the repo tooling runs from source).
- [`.python-version`](.python-version) pins the maintainer environment to the same Python 3.12 the CI gates use.
- [`CHANGELOG.md`](CHANGELOG.md) follows Keep a Changelog; every declared version must have a `## [v<version>]` section.

### Cutting a release

```bash
uv run just bump 0.2.0          # idempotent; a leading "v" is tolerated
```

`uv run just bump` drives the root `justfile`'s `bump` recipe, which invokes the ported `scripts/bump.py` engine (llm-eval-lab maintainer workflow):

1. validates strict `MAJOR.MINOR.PATCH` SemVer,
2. syncs `pyproject.toml` + `uv.lock` via `uv version` (direct-edit fallback when uv is missing),
3. prepends a `## [v0.2.0]` CHANGELOG section derived from `git log <latest-tag>..HEAD` (`feat` → Added, `fix` → Fixed, everything else → Changed; `chore(release)` commits excluded; existing hand-written sections are never clobbered; `TODO:` placeholders are never written),
4. runs `tests/test_repo_version.py` - the version-sync guard that reads every expectation dynamically from `pyproject.toml` (version literals are never hardcoded).

Curate the generated section, then commit and push to `main`:

```bash
git add pyproject.toml uv.lock CHANGELOG.md
git commit -m "chore(release): bump version to v0.2.0"
git push
```

[`.github/workflows/release.yml`](.github/workflows/release.yml) then publishes the GitHub Release automatically:

- **new tag** → `gh release create v0.2.0` with the curated CHANGELOG section prepended to GitHub's auto-generated notes;
- **tag already exists** (e.g. CHANGELOG.md refined after the release) → `gh release edit` refreshes the live notes;
- manual runs are available via **workflow_dispatch** on the Actions tab.

Pre-push gates (the root `justfile` recipes - ruff is version-pinned in `pyproject.toml`, mirroring the CI gates):

```bash
uv run just        # list all maintainer recipes (default / test / lint / fmt / check / bump)
uv run just check  # ruff check + ruff format --check + compileall SyntaxWarning gate + full pytest suite
```
## License

[MIT](LICENSE)
