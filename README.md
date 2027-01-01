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

**`uv-spark` creates a ready-to-run Python project for you with a single command.** You give the project a name and pick what kind of app you want. `uv-spark` then creates the folders, writes the starter code, installs the libraries, runs the checks and saves everything as your first Git commit.

You do not need to be an experienced developer. This page starts from zero and goes step by step.

```bash
uv run bootstrap.py my-first-app
```

In technical terms, `uv-spark` is a cross-platform, zero-dependency project scaffolder built on [uv](https://astral.sh). It has two entry points that do the same job: `bootstrap.py` (Windows, Linux, macOS) and `bootstrap.ps1` (Windows PowerShell).

## Contents

- [What problem does it solve?](#what)
- [Words you will see](#words)
- [Why `uv-spark` stands out](#why)
- [Step 1: Install what you need](#install)
- [Step 2: Download `uv-spark`](#download)
- [Step 3: Create your first project](#first)
- [Step 4: Run it](#run)
- [Choose your app type](#types)
- [What is inside a new project?](#inside)
- [All options](#options)
- [Everyday commands](#daily)
- [Desktop apps](#desktop)
- [Mobile apps](#mobile)
- [Put your project on GitHub](#github)
- [Troubleshooting](#help)
- [For maintainers](#maintainers)

---

<a id="what"></a>
## What problem does it solve?

Starting a new project often takes hours before you write your first real line of code: creating folders, choosing libraries, setting up tests, deciding what Git should ignore, adding automatic checks. `uv-spark` does this preparation for you, the same way every time.

| Doing it by hand | With `uv-spark` |
| :--- | :--- |
| You create folders and files one by one | The folder structure is ready |
| You install libraries and hope versions match | Libraries are installed and exact versions are saved in `uv.lock` |
| Tests and code checks are left for "later" | They are set up and passing from the first minute |
| AI coding assistants have no project rules | `AGENTS.md` tells them how to work in your project |

`uv-spark` does **not** write your app's features for you. It gives you a clean, working starting point to build on.

<a id="words"></a>
## Words you will see

| Word | Plain meaning |
| :--- | :--- |
| **Terminal** | The window where you type commands. On Windows, open **PowerShell** or **Terminal**. On macOS and Linux, open **Terminal**. |
| **Scaffold / bootstrap** | To create the starting skeleton of a project. |
| **uv** | A fast tool that manages Python and the libraries your project needs. |
| **Git** | A tool that keeps the history of your files. A **commit** is one saved snapshot. |
| **Dependency** | A ready-made library that your project uses. |
| **`uv.lock`** | A list of exact library versions, so the project installs the same way on another computer. |
| **CLI** | A program you use by typing commands. |
| **TUI** | A program with panels and buttons that runs inside the terminal. |
| **API** | A way for other programs to talk to your program. |
| **Test** | A small piece of code that checks whether your code works. |
| **Lint / format** | Automatic checks for mistakes and consistent code style (done by `ruff`). |
| **`just`** | A tool that gives long commands short names. |
| **CI** | Checks that run automatically on GitHub when you upload your code. |
| **`AGENTS.md`** | A rule book for AI coding assistants. |
| **ADR** | "Architecture Decision Record": a short note about an important design decision. |

<a id="why"></a>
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

A "cold-import leak" means a heavy library being loaded the moment your program starts, even though it is not needed yet. It makes startup slow, and a test in your new project watches for it.

<a id="install"></a>
## Step 1: Install what you need

You only do this once per computer.

| Tool | What it is for | Version |
| :--- | :--- | :--- |
| **[uv](https://astral.sh)** | Runs `uv-spark` and installs libraries | `0.5+` recommended |
| **Git** | Keeps the history of your project | Any recent version |
| **Python** | The programming language | `3.12+` (`uv` normally downloads it for you if it is missing) |

You also need an **internet connection** while a project is being created, because its libraries are downloaded.

### Windows (PowerShell)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
winget install --id Git.Git -e
```

### macOS

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
xcode-select --install   # installs Git
```

### Linux (Debian / Ubuntu)

```bash
sudo apt update && sudo apt install git curl
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### Check the installation

Close the terminal, open a new one and type:

```bash
uv --version
git --version
```

If both print a version number, you are ready.

### Tell Git who you are

Git writes your name on every commit. `uv-spark` stops before creating anything if this is missing.

```bash
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

<a id="download"></a>
## Step 2: Download `uv-spark`

```bash
git clone https://github.com/ismailozbakir/uv-spark
cd uv-spark
```

The first line downloads `uv-spark`. The second line moves you into its folder. **Run the commands in Step 3 from this folder.**

<a id="first"></a>
## Step 3: Create your first project

Pick **one** of the commands below.

**Windows, Linux or macOS:**

```bash
uv run bootstrap.py my-first-app
```

**Windows PowerShell, without calling the Python script:**

```powershell
.\bootstrap.ps1 my-first-app
```

If PowerShell says that running scripts is disabled, see [Troubleshooting](#help).

> **On macOS or Linux?** The default target system is Windows. Add your own system so that the automatic checks on GitHub run there:
> `uv run bootstrap.py my-first-app --platforms macos` (or `--platforms linux`).

### What happens now?

1. `uv-spark` checks that `uv` and Git are ready.
2. It creates the folder `projects/my-first-app` inside the `uv-spark` folder.
3. It writes the starter files.
4. It downloads and installs the libraries.
5. It runs the code checks and tests.
6. It saves everything as the first Git commit.

The first run can take a few minutes, depending on your internet speed and the app type. When it finishes, you see a line like this:

```text
[OK] 'my-first-app' (Windows, ui=none) bootstrapped in '.../uv-spark/projects/my-first-app'!
```

If a step fails, `uv-spark` removes the half-made folder, so you can fix the problem and run the same command again.

### Rules for the project name

- Use English letters, numbers, dot (`.`), underscore (`_`) and hyphen (`-`).
- Start with a letter or a number.
- Do not use spaces or letters such as `ç`, `é`, `ş`.
- Do not end with a dot.
- Do not use names that Windows reserves, such as `CON`, `NUL` or `COM1`.

Good: `my-first-app`, `report_tool`. Not accepted: `my app`, `-test`.

<a id="run"></a>
## Step 4: Run it

```bash
cd projects/my-first-app
uv run just run
```

You should see:

```text
my-first-app v0.1.0 ready.
```

Your project works. Now check its health:

```bash
uv run just check
```

This runs all code checks and tests. If it finishes without errors, everything is fine.

Next, open the folder in a code editor (for example VS Code), change the message in `main.py` and run `uv run just run` again.

> You do not need to install `just` yourself. It is already installed inside each new project, which is why the commands start with `uv run`.

<a id="types"></a>
## Choose your app type

Add `--ui <type>` (in PowerShell: `-Ui <type>`) to the command in Step 3. Without it, you get a command-line project.

| `--ui` | What you get | Good for | File to edit first | What `uv run just run` does |
| :--- | :--- | :--- | :--- | :--- |
| *(not given)* | Command-line program | Scripts, background services, backends | `main.py` | Prints text in the terminal |
| `streamlit` | Dark-themed web pages | Data dashboards, AI tools | `app.py` | Serves `http://127.0.0.1:8501` |
| `textual` | Terminal interface (TUI) | Tools used over a terminal or on servers | `tui/app.py` | Opens inside the terminal (quit with `Ctrl+Q`) |
| `fastapi` | Web page + REST API | Web services | `web/app.py` | Serves `http://127.0.0.1:8000` (API documentation at `/docs`) |
| `desktop` | Window application (`PySide6`) | Programs that people install on a computer | `desktop/app.py` | Opens a window |
| `mobile` | Phone app (`Flet`, built on Flutter) | Android and iOS apps | `mobile/app.py` | Opens a phone-sized window |
| `gradio` | AI / machine learning demo page | Letting others try your model | `ui/app.py` | Serves `http://127.0.0.1:7860` |

For the web types (`streamlit`, `fastapi`, `gradio`), type the address into your browser if it does not open by itself. `127.0.0.1` means "this computer only". Press `Ctrl+C` in the terminal to stop the program.

Examples (run them from the `uv-spark` folder):

```bash
uv run bootstrap.py web-portal --ui fastapi
uv run bootstrap.py echo-bot --ui gradio
```

<a id="inside"></a>
## What is inside a new project?

```text
my-first-app/
├── main.py                  # where the command-line program starts
├── core/                    # shared building blocks
│   ├── version.py           # reads the version number
│   └── io_utils.py          # safe file writing
├── tests/                   # automatic tests
├── scripts/bump.py          # raises the version number
├── assets/catalog.json      # lists and rules kept outside the code
├── docs/adr/                # notes about design decisions
├── .github/workflows/       # automatic checks and releases on GitHub
├── AGENTS.md                # rules for AI coding assistants
├── README.md                # your project's own guide
├── CHANGELOG.md             # what changed in each version
├── pyproject.toml           # name, version, libraries and settings
├── uv.lock                  # exact library versions
├── justfile                 # short command names
├── .env.example             # sample file for secret keys
└── .pre-commit-config.yaml  # checks that can run before each commit
```

"Safe file writing" in `io_utils.py` means that a file is either written completely or not changed at all, and that a SHA-256 "fingerprint" can be used to notice whether it was altered.

Some app types add their own files:

| Choice | Extra files |
| :--- | :--- |
| `--ui streamlit` | `app.py`, `pages/`, `.streamlit/config.toml` |
| `--ui textual` | `tui/` |
| `--ui fastapi` | `web/` (including the HTML page), `tests/test_web_api.py` |
| `--ui desktop` | `desktop/`, packaging and installer scripts in `scripts/` |
| `--ui mobile` | `mobile/`, `scripts/build_mobile.py` |
| `--ui gradio` | `ui/` |
| `--with-worker-pool` | `core/worker_pool.py`, `tests/test_worker_pool.py` |

<a id="options"></a>
## All options

| Python (`bootstrap.py`) | PowerShell (`bootstrap.ps1`) | Description |
| :--- | :--- | :--- |
| `project_name` | `-ProjectName` | New project folder name (`[A-Za-z0-9][A-Za-z0-9._-]*`; Windows reserved device names are blocked). |
| `--platforms ...` | `-Platforms ...` | Target systems for the GitHub checks and ADR-0001: `windows`, `linux`, `macos`, or `all` (default: `Windows`). |
| `--ui <stack>` | `-Ui <stack>` | Optional app type: `streamlit`, `textual`, `fastapi`, `desktop`, `mobile`, `gradio` (default: command line only). |
| `--release-mode <mode>` | `-ReleaseMode <mode>` | How the desktop program is packaged for a GitHub Release (`--ui desktop` only): `onefile` (default), `onedir`, `nuitka-onefile`, `nuitka-onedir`. |
| `--with-worker-pool` | `-WithWorkerPool` | Adds a background job queue (`AsyncWorkerPool`) that stores jobs in a SQLite file, with its tests. Useful for long-running tasks. |
| `--template-dir <path>` | `-TemplateDir <path>` | Folder containing `AGENTS.md`, `worker_pool.py`, `test_worker_pool.py` (default: the script's folder). Beginners can ignore it. |
| `--output-dir <path>` | `-OutputDir <path>` | Where to create the new project folder (default: `<script_dir>/projects`). |

To see the built-in help:

```bash
uv run bootstrap.py --help
```

```powershell
.\bootstrap.ps1 -Help
```

### More examples: Python (Windows, Linux, macOS)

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

### More examples: Windows PowerShell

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

<a id="daily"></a>
## Everyday commands inside your project

Run these from **your project's folder**, not from the `uv-spark` folder.

| Command | What it does |
| :--- | :--- |
| `uv run just` | Lists all available commands |
| `uv run just run` | Starts your application |
| `uv run just test` | Runs the tests (works without internet) |
| `uv run just lint` | Looks for mistakes and style problems without changing files |
| `uv run just fmt` | Tidies up the code layout automatically |
| `uv run just check` | Runs all checks and tests at once |
| `uv run just bump 0.2.0` | Runs the tests, raises the version number and updates `CHANGELOG.md` |

### A simple daily routine

1. Change your code.
2. Try it: `uv run just run`
3. Tidy it: `uv run just fmt`
4. Check it: `uv run just check`
5. Save it: `git add -A` and then `git commit -m "describe your change"`

### Useful extras

- **Add a library:** `uv add requests` (replace `requests` with the library you need).
- **Check automatically before every commit** (once per project): `uv run pre-commit install`
- **Secret keys:** copy `.env.example` to `.env` and write your keys there. Git ignores `.env`. Your code still has to read the file, for example with `uv run --env-file .env python main.py`. Never write keys directly into your code.

<a id="desktop"></a>
## Desktop Packaging & Native Installers (`--ui desktop`)

The people who use your program may not have Python. There are two ways to give it to them:

- A **portable bundle** is your program packed so that it runs without installing Python.
- An **installer** is a setup file that installs the program on their computer.

### Portable bundles

```bash
uv run just package [onedir|onefile|nuitka-onedir|nuitka-onefile] [--run]
```

| Mode | Tool | Result |
| :--- | :--- | :--- |
| `onedir` (default) | PyInstaller | A folder containing the program and its files |
| `onefile` | PyInstaller | A single file: easier to share, slower to start |
| `nuitka-onedir` | Nuitka | Compiled through C into a folder |
| `nuitka-onefile` | Nuitka | Compiled through C into a single file |

Nuitka needs a C compiler and takes much longer. If you are unsure, use the default. Add `--run` to start the program right after building it. Results are placed in the `dist/` folder.

### Native installers

```bash
uv run just installer [pyinstaller|nuitka] [--no-winget]
```

- **Windows:** creates `dist/<pkg>-Setup.exe` with Inno Setup (installed automatically through `winget` when missing, unless you pass `--no-winget`).
- **macOS:** creates a compressed `dist/<pkg>-<version>.dmg` disk image with the built-in `hdiutil`.
- **Linux:** creates a `.tar.gz` archive, a SHA-256-verified self-extracting `-linux-installer.sh` (supports `--uninstall`), and a `.deb` package (when `dpkg-deb` is available).

`<pkg>` is your project name in lowercase.

**Important:** build each system's file on that system: the Windows file on Windows, the macOS file on macOS, and so on. The GitHub release automation can build portable programs on each system you selected.

<a id="mobile"></a>
## Mobile Development & 3-Tier Hardware Access (`--ui mobile`)

You can try the app on your computer, without a phone. It opens in a phone-sized window.

```bash
uv run just run              # android (412x915) or APP_VIEWPORT from .env
uv run just run iphone       # 393x852
uv run just run compact      # 375x667
uv run just run tablet       # 768x1024
uv run just run 480x960      # any custom WIDTHxHEIGHT
```

To keep your preferred size, write a line such as `APP_VIEWPORT=iphone` in the `.env` file.

### Building the app

```bash
uv run just build-mobile apk # apk, aab, ipa, web, windows, linux, macos
```

| Target | What it is |
| :--- | :--- |
| `apk` | Android install file, good for testing |
| `aab` | The format used to publish on Google Play |
| `ipa` | iPhone / iPad app (needs a Mac with Xcode and Apple signing) |
| `web` | A website version |
| `windows`, `linux`, `macos` | A desktop version (build it on that system) |

The first build downloads large tools such as Flutter and can take a long time.

### Using the phone's hardware

`pyproject.toml` (`[tool.flet]`) contains commented examples for three levels. You switch on only what you need.

1. **Ready-made sensor plugins:** for example `flet-camera` and `flet-geolocator`.
2. **Native bridges:** `pyjnius` (Android) and `pyobjus` (iOS) for things like Bluetooth and NFC.
3. **Your own Flutter extensions:** placed in `mobile/extensions/`.

<a id="github"></a>
## Put your project on GitHub (optional)

1. On [github.com](https://github.com), create a new **empty** repository (do not add a README there).
2. In your project folder, run the commands below with your own address:

```bash
git remote add origin https://github.com/YOUR-NAME/my-first-app.git
git push -u origin HEAD
```

From then on, GitHub does two jobs for you:

- **Checks (CI):** when you push code or open a pull request, the checks and tests run on the systems you chose with `--platforms`. Changes to documentation files alone (`.md`, `LICENSE`) do not start them.
- **Releases:** run `uv run just bump 0.2.0`, commit the changes and push them to `main` or `master`. A GitHub Release is then published. Desktop projects also attach the packaged program for each chosen system (installers are not attached).

<a id="help"></a>
## Troubleshooting

| What you see | What it means | What to do |
| :--- | :--- | :--- |
| `uv was not found on PATH` | `uv` is not installed, or the terminal was not reopened | Do [Step 1](#install) and open a new terminal |
| `git was not found on PATH` | Git is not installed | Install Git |
| `Missing git configuration: user.name, user.email` | Git does not know who you are | Run the two `git config` commands in [Step 1](#install) |
| A long error ending in `Target directory already exists` | A project with this name already exists | Choose another name, or delete the old folder under `projects/` if you no longer need it |
| `Invalid project_name` | The name has spaces or unsupported characters | Use a name such as `my-first-app` |
| `--release-mode ... requires --ui desktop` | This option only works for desktop apps | Add `--ui desktop` or remove `--release-mode` |
| PowerShell: `running scripts is disabled on this system` | Windows blocks scripts by default | Run `powershell -ExecutionPolicy Bypass -File .\bootstrap.ps1 my-first-app` (this allows only that one run) |
| ``justfile does not contain recipe `run` `` | You are still in the `uv-spark` folder | Go to your project: `cd projects/my-first-app` |
| Errors while downloading libraries | No internet connection, or a proxy is blocking it | Check the connection and run the command again |
| The web page does not open | The browser was not opened, or the port is busy | Type the address yourself and read the terminal messages |

<a id="maintainers"></a>
## 🛠️ Maintainer: Versioning & Releases

**This section is only for people who develop `uv-spark` itself.** If you only use it to create projects, you can skip it.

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
