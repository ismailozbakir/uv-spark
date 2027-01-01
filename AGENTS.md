# Project Engineering Standards & Guardrails

Please follow these mandatory engineering rules from the very first commit:

## 1. Diagnostics, Encoding & Crash Visibility
- **Native Crash Tracebacks:** Always call `import faulthandler; faulthandler.enable()` at every entry point (`app.py`, `main.py`, and multipage scripts) so C-level/native crashes (PyTorch, llama.cpp, Polars) print exact stack traces instead of silent exits; in windowed GUI builds (PyInstaller `--windowed` on Windows) `sys.stderr` is `None`, so guard the call with `if sys.stderr is not None: faulthandler.enable()` (a bare `faulthandler.enable()` then raises `RuntimeError: sys.stderr is None`).
- **Explicit 64-Bit `ctypes` Signatures (Windows):** Any Win32 `ctypes.windll` / `ctypes.oledll` call MUST declare explicit `.argtypes` and `.restype` at module import, prefer 64-bit counter APIs (`GetIfTable2` + `FreeMibTable`) over 32-bit legacy counters, and serialize shared hardware sampling with a `threading.RLock` so 64-bit pointers are never truncated (`0xC0000005` Access Violation).
- **Zero-Subprocess Cross-Platform Telemetry (Windows / Linux / macOS):**
  - Never spawn external shell commands (`powershell`, `wmic`, `sysctl`, `vm_stat`, `top`, `nvidia-smi`) on warm polling or cached startup paths; reserve CLI probes for cold cache misses only and fall back to them only if native APIs fail.
  - **Windows:** Use explicit 64-bit `ctypes.windll` bindings (`GlobalMemoryStatusEx`, `GetSystemTimes`, `GetIfTable2` + `FreeMibTable`) with explicit `.argtypes` and `.restype`.
  - **Linux:** Read `/proc/meminfo` and `/proc/stat` directly in Python with `encoding="utf-8"`.
  - **macOS (`Darwin`):** Query total RAM via `os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")` → 64-bit unsigned `ctypes` `sysctlbyname(b"hw.memsize", ...)` (`uint64`, never signed 32-bit which caps at 2 GiB); query free RAM and CPU ticks via XNU Mach `host_statistics64(HOST_VM_INFO64)` and `host_statistics(HOST_CPU_LOAD_INFO)` (`libc` / `libSystem` loaded lazily with cached failure sentinel) instead of spawning `sysctl`, `vm_stat`, or `top -l 2` (~1s penalty).
- **Windows Late `import torch` Hardening:** Register `site-packages/torch/lib` via `os.add_dll_directory(...)` (locating the package with `importlib.util.find_spec("torch")` without executing `torch/__init__.py` early, and keeping the returned cookie alive) before any lazy `import torch` on Windows; in simulated Linux/macOS tests on a Windows host, inject a lightweight `sys.modules["torch"]` stub rather than triggering a real `import torch` under a spoofed `platform.system()`.
- **Cross-Platform UTF-8 Safety & Regex Escape Hygiene:** Never assume UTF-8 stdout on Windows (`cp1252`). Set `PYTHONUTF8=1` in CI and provide ASCII fallbacks for console progress bars/symbols (`sys.stdout.encoding`). Always pass `encoding="utf-8"` explicitly on `open()`, `read_text()`, and `write_text()`, use raw docstrings (`r"""..."""`) whenever examples contain Windows backslashes (`C:\...`), and always use raw strings (`r"..."`) for regex patterns containing backslash sequences (`\s`, `\d`, `\w`, `\.`), verifying modules with `python -W error::SyntaxWarning -m py_compile ...` so Python 3.12+ emits zero `SyntaxWarning` in CI.
- **IPv4 Loopback First:** Prefer `127.0.0.1` over `localhost` for local API servers on Windows to avoid IPv6 (`::1`) connection refusals.

## 2. Clean Architecture, Security & Network Resilience
- **UI / Engine Separation:** Keep all core logic, data processing, and API calls inside UI-free modules (`core/`) with zero Streamlit/UI imports so everything is 100% unit-testable.
- **Cold-Start Performance & Lazy Imports:** Never import heavy ML/DataFrame libraries (`torch`, `transformers`, `openai`, `pandas`, `polars`, `huggingface_hub`) or UI frameworks (`streamlit`, `textual`, `fastapi`, `PySide6`, `flet`, `gradio`) at module top-level in UI entrypoints or multipage scripts (`pages/*.py`). `tests/test_cold_import.py` enforces this by asserting `import main` leaks none of them into `sys.modules`. Use module-level `None` placeholders + clobber-safe lazy resolver helpers so `monkeypatch.setattr(...)` tests stay compatible while cold startup stays fast (~1.2–1.4s). Persist static hardware profiles on disk (`.cache/hardware_profile.json`) and prefer fast CLI probes (`nvidia-smi`) over `import torch` during startup.
- **Externalize Rules & Catalogs:** Never hardcode long keyword lists, model catalogs, or taxonomy rules inside `.py` files—store them in `assets/*.json` with sanitization and hot-reload/fallback support.
- **Transient Network Retry & Definitive-Only Negative Memoization:** For external HTTP calls (Hugging Face Hub API, model metadata, README fetches), retry up to 2–3 times with short linear backoff on transient network faults (`TimeoutError`, `URLError`, `ConnectionError`, and `OSError` with `errno 10054` / `ECONNRESET`), unwrapping nested wrapper exceptions (`requests.exceptions.ConnectionError` / `urllib3.ProtocolError` via `args`, `__cause__`, `__context__`) while never retrying deterministic HTTP 4xx/5xx or JSON parse errors. Memoize successful responses and genuine HTTP 404s in memory, but NEVER cache transient failures (`_RETRY_LATER` sentinel) so subsequent reruns recover automatically. Key file-backed config caches by `(os.fspath(resolved_path), st_mtime_ns)` with per-path stale generation pruning.
- **Split-GGUF & Upstream `base_model` Resolution:** Strip UI display tags (`[HF Cache]`, `(2 parts)`, `(40.23 GB)`) and shard suffixes (`-00001-of-00002`) before Hub discovery or cache keying, and when a quantization repo declares an upstream `base_model`, fetch and merge the upstream model's metadata and README so specialty profiles reflect real capabilities rather than quantization boilerplate.
- **Strict Credential Isolation & Atomic `.env` / JSON Stores:** Never forward one provider's API key (e.g., `OPENAI_API_KEY` or `api_custom_key`) to another provider's endpoint (`Anthropic`, `Unsloth`, local servers). Always write `.env` and JSON state/preference files atomically (`mkstemp` + `os.replace`).
- **Reasoning Model Token Budget:** Always allocate generous `max_tokens` (≥ 2500–3000) and empty-content retry logic for reasoning models so thinking tokens do not starve the final answer.

## 3. UI, Localization & Responsiveness
- **First-Paint Consistency & Multi-Page Wide Layout:** Configure `.streamlit/config.toml` (`[theme]`, `baseFontSize`) before Python executes and call guarded `st.set_page_config(..., layout="wide")` at the top of every `pages/*.py` file so direct browser refreshes never revert to narrow centered mode.
- **Non-Blocking Long Operations & Clean Worker Contexts:** Any network probe, model download, or batch/LLM analysis taking > 1 second must run in a daemon background thread writing only into a plain dict (never touching `st.session_state` from worker threads), paired with a live progress bar, wall-clock watchdog, and an instant **Cancel / Stop** button (`threading.Event`). Attach `add_script_run_ctx(thread, ctx)` (when available) before `thread.start()` to keep console logs clean without touching `st.*` inside workers.
- **Clean Static-Analysis Fallbacks:** When writing `try / except ImportError` compatibility imports across framework versions, annotate legacy fallback lines with `# type: ignore[import-not-found]` so IDE type checkers (Pylance/Pyright) stay warning-free.
- **Natural Turkish Localization (TDK):** When generating Turkish UI text or LLM prompts, strictly follow TDK spelling, capitalization, and punctuation rules—avoid literal translationese.

## 4. Testing, CI & Git Hygiene
- **Deterministic Offline Tests:** Every new feature or bug fix requires offline unit/UI tests (`pytest`) using mocked network/hardware layers so CI runs fast and reliably across Windows, macOS, and Linux. Include subprocess-isolated cold-import leak guards (`sys.modules`) for heavy libraries across both main and multipage scripts.
- **CI Path Filtering:** Configure `paths-ignore` (`**.md`, `LICENSE`, `assets/readme/**`) on CI test workflows so documentation-only updates do not trigger redundant test runs.
- **Formatting & Pre-Commit Gates:** Every generated project passes `ruff check` and `ruff format --check` out of the box; both gates run in the generated `justfile` `lint` recipe and in `.github/workflows/ci.yml` (right after `ruff check .`), and the generated `.pre-commit-config.yaml` wires the same two commands into pre-commit as local `language: system` hooks (`uv run ruff ...`), so they work 100% offline against the project `.venv` without cloning any external hook repository.
- **Strict `.gitignore` From Day One:** Ignore `.env`, `.venv/`, `build/`, `dist/`, `*.spec` (PyInstaller artifacts), `models/`, `tools/`, `runs/`, `.cache/`, `/projects/`, and personal planning docs (`ROADMAP.md`, `PATCHES.md`) while keeping `.env.example` and `uv.lock` tracked.
- **Conventional Commits:** Always write clean `Conventional Commits` messages (`feat:`, `fix:`, `perf:`, `docs:`, `ci:`, `chore(release):`) so automated release notes stay structured.
- **Structured Turn Handoff:** At the end of every task, provide a concise summary of changed files, verification test counts, exact `git status`, and any remaining items cleanly formatted so they can be reviewed externally.

## 5. Semantic Versioning & Automated GitHub Releases
- **Single Source of Truth for Version:** Define the version once in `pyproject.toml`, resolve it dynamically via a dependency-free helper (`core/version.py` using `importlib.metadata.version(...)` with synchronized fallback constants) for UI badges and HTTP `User-Agent` headers—never hardcode version strings across modules.
- **Dynamic Version Assertions in Tests:** Never hardcode version string literals (`"0.3.0"`) inside version-sync tests (`tests/test_app_version.py`). Always read `declared_version` dynamically from `pyproject.toml` via `tomllib` and assert parity across `get_app_version()`, fallback constants, and `User-Agent` headers so future version bumps require zero test edits.
- **Commit-Driven One-Command Version Bump (`scripts/bump.py`):** Maintain an idempotent `scripts/bump.py <MAJOR.MINOR.PATCH>` helper that validates SemVer, syncs `pyproject.toml` + `uv.lock` (`uv version`), updates fallback version constants, collects `git log <latest_tag>..HEAD` Conventional Commits into `### Added` / `### Fixed` / `### Changed` sections in `CHANGELOG.md` (omitting empty subsections and never emitting `TODO:` lines), and runs version consistency tests.
- **Mandatory 4-Step Release Workflow Order & Rich Notes:**
  1. Apply code changes and verify all `pytest` suites pass green.
  2. Commit code changes first using Conventional Commits (`feat(...)`, `fix(...)`, `perf(...)`) so `git log` contains the release entries.
  3. Run `uv run python scripts/bump.py <MAJOR.MINOR.PATCH>` and **enrich the generated `[v<MAJOR.MINOR.PATCH>]` section in `CHANGELOG.md`** with clear, structured, bold-lead technical bullet points (`### Added`, `### Changed`, `### Fixed`) rather than leaving single-line commit summaries.
  4. Commit and push the version bump (`chore(release): bump version to v<MAJOR.MINOR.PATCH>`) to trigger `.github/workflows/release.yml`.
- **Two-Way Automated Release Workflow (`.github/workflows/release.yml`):** Watch `pyproject.toml` and `CHANGELOG.md` on the default branch (`main`/`master`) with `permissions: contents: write` and strip any leftover `TODO:` lines:
  - When `v<version>` does **not** exist yet as a tag: automatically tag and publish a GitHub Release (`gh release create`).
  - When `v<version>` **already** exists as a tag (e.g., post-release `CHANGELOG.md` refinement): automatically update the live GitHub Release body via `gh release edit "$TAG" --notes-file ...`.

## 6. Async Concurrency, Persistent Queues & Rate Limiting
- **Non-Blocking SQLite Bridge (`asyncio` + `sqlite3`):** Never execute synchronous `sqlite3` calls directly on the `asyncio` event loop. Open connections with `isolation_level=None`, `check_same_thread=False`, `PRAGMA journal_mode = WAL`, and `PRAGMA busy_timeout = 5000`, serializing all DB operations behind an `asyncio.Lock` (or `threading.Lock`) + `asyncio.to_thread(...)` so event-loop stalls and mid-transaction coroutine cancellations never corrupt or lock the database. Every multi-statement write path (batch enqueue, atomic claim, lease reclamation, dead-letter requeue, terminal purge) MUST run inside a single `BEGIN IMMEDIATE` … `COMMIT`/`ROLLBACK` transaction, so a crash halfway can never leave half of the work applied.
- **Off-Loop Handler Execution With an Enforced Timeout:** Coroutine handlers run directly on the event loop; every other (sync) handler MUST run on a *dedicated* `ThreadPoolExecutor` (`max_workers=max(4, num_workers * 2)`, created in `start()`, released in `stop()`/`close()`) — never on the loop's default executor, because the SQLite bridge, the per-task lease heartbeat and the lease reaper all share that default executor and a blocking handler would starve the very machinery that keeps its own lease alive. `task_timeout` (pool-wide) and the per-handler `timeout=` MUST be enforced with `asyncio.wait_for(...)` on **both** the coroutine path and the sync path; a sync handler that silently ignores its configured timeout is a hard regression, not a tolerated gap.
- **Unkillable Threads ⇒ Idempotent Handlers and a Bounded Drain:** A timed-out or cancelled Python thread cannot be forcibly killed — it keeps running to completion, its result is discarded, and the task goes back to the queue. Handlers MUST therefore be idempotent and safe under concurrent re-execution (a drained lease does not stop an orphaned handler). Because sync handlers are *cancelled* rather than terminated, `stop(drain_timeout=...)` is the only bound on shutdown: always pass it when `task_timeout` is unset, since `close()`/`__aexit__` would otherwise wait indefinitely for a hung handler thread.
- **Never Assert Invariants That Guard State:** Guard "database initialised" / "lease present" with explicit `if ... is None: raise` checks, never bare `assert` — `python -O` strips asserts and turns a clear `PoolClosedError` into an opaque `AttributeError: 'NoneType'`.
- **Atomic Claim & `lease_id` Fencing:** Always claim queued tasks inside an explicit `BEGIN IMMEDIATE` transaction and stamp each claim with a unique `lease_id` (UUID/token) alongside `lease_expires_at` renewed by a background heartbeat loop. Every completion, retry, or failure update MUST fence on `WHERE id = ? AND status = 'running' AND lease_id = ?` so a slow/stalled worker whose lease expired and was reclaimed by another worker can never overwrite newer task state.
- **Lock-Held FIFO Token Bucket & Dual-Tier Limits:** For `asyncio` rate limiters (`time.monotonic`-based token buckets), hold `asyncio.Lock` across the `asyncio.sleep(...)` wait inside `acquire()` so queued callers wake in deterministic FIFO order without token starvation, while ensuring `CancelledError` propagates cleanly without consuming tokens. Support both a global pool bucket and optional per-task-type buckets, acquiring tokens *before* or with clean shutdown-aware release (`_shutdown_event`) so pool shutdown never hangs waiting on rate limits.
- **Scoped Deduplication & At-Least-Once Shutdown Rollback:** Enforce `dedupe_key` uniqueness via a SQLite partial unique index scoped strictly to active states (`WHERE dedupe_key IS NOT NULL AND status IN ('pending', 'running', 'retrying')`) so completed or dead-lettered keys can be safely reused later. On graceful shutdown (`stop(drain_timeout=...)`), if an in-flight task is cancelled due to drain timeout or `CancelledError`, roll back its attempt counter (`attempts = MAX(0, attempts - 1)`) and return it to `pending` to preserve strict *at-least-once* delivery semantics.
- **Strict Numeric & Payload Boundary Guards:** Reject `bool` values wherever `int`/`float` parameters are expected (`isinstance(val, bool)` is `True` in Python), reject `NaN`/`inf` floats, validate JSON serializability of payloads/results at enqueue/completion boundaries, and route non-retryable exceptions (`NonRetryableError`), unregistered task types, or corrupt stored JSON directly to `dead_letter` without burning retry budgets.

## 7. Local LLM Inference & Agentic Benchmarking Hygiene
- **Context-Preserve Thinking (`preserve_thinking=True`):** In multi-turn coding and agentic sessions (Qwen4, Mistral 5 NemoChonk, Muse Glimmer), always preserve prior assistant `<think>...</think>` blocks in the conversation template (`preserve_thinking=True`); stripping prior reasoning traces causes models to loop or skip reasoning steps, degrading code quality and inflating token usage by 3–4×.
- **VRAM-First Offload & Speculative Decoding Matching:** Prevent silent WDDM system-RAM fallback (`CUDA Sysmem Fallback = Prefer No Sysmem Fallback` for `llama-server.exe`) when models fit inside dedicated VRAM. Match speculative decoding to model architecture: use zero-VRAM internal `MTP` / `MTP+Ngram` for large MoE models (`Qwen4-35B-A3B`) that already saturate VRAM, and reserve external draft models (`DFlash`) for dense/QAT models (`Muse Glimmer 1.5 NVFP4`) that leave sufficient free VRAM headroom for both the drafter and `Q8_0` KV cache.
- **Deterministic Model Selection by Workload:** Route high-throughput daily coding and ultra-long context (256K–1M) tasks to fast MoE models (`Qwen4-35B-A3B UD3.5`), while reserving QAT/dense software-engineering specialists (`Muse Glimmer 1.5`) for deep architectural design, race-condition auditing, and complex multi-step code reviews.

## 8. Standard New-Project Skeleton
Bootstrap new repositories into `projects/<project-name>` (or `--output-dir`) via `bootstrap.py` (or `bootstrap.ps1`) with this decoupled structure. The UI layer is chosen once with `--ui <stack>` (`-Ui` in PowerShell), case-insensitive; omitting the flag scaffolds a clean CLI / backend project with `main.py` only. The six UI stacks are:

| `--ui` | Installs | Generates | Launch (`uv run just run`) |
| --- | --- | --- | --- |
| *(no `--ui` flag)* | — | `main.py` only | `uv run python main.py` |
| `streamlit` | `streamlit` | `app.py`, `pages/`, `.streamlit/config.toml` | `uv run streamlit run app.py` |
| `textual` | `textual` | `tui/__init__.py`, `tui/app.py` | `uv run python -m tui.app` |
| `fastapi` | `fastapi[standard]`, `jinja2` | `web/__init__.py`, `web/app.py`, `web/templates/index.html`, `tests/test_web_api.py` | `uv run uvicorn web.app:app --host 127.0.0.1 --port 8000` |
| `desktop` | `PySide6` + dev `pyinstaller`, `nuitka` | `desktop/__init__.py`, `desktop/app.py`, `scripts/package_desktop.py`, `scripts/build_installer.py`, `scripts/installer.iss`, `tests/test_desktop_smoke.py` | `uv run python -m desktop.app`; package with `uv run just package [onedir\|onefile\|nuitka-onedir\|nuitka-onefile] [--run]` or build a native installer with `uv run just installer [pyinstaller\|nuitka]` |
| `mobile` | `flet` | `mobile/__init__.py`, `mobile/app.py`, `mobile/extensions/.gitkeep`, `scripts/build_mobile.py`, `tests/test_mobile_smoke.py`, `[tool.flet]` block in `pyproject.toml` | `uv run flet run mobile/app.py`; build device/web bundles with `uv run just build-mobile [apk\|aab\|ipa\|web\|windows\|linux\|macos]` |
| `gradio` | `gradio` | `ui/__init__.py`, `ui/app.py`, `tests/test_gradio_smoke.py` | `uv run python -m ui.app` (Blocks demo on 127.0.0.1:7860, telemetry disabled) |

Every generated UI entrypoint calls `faulthandler.enable()`, resolves its version through `core.version.get_app_version()`, and stays a thin adapter over `core/`.
`--ui desktop` projects also ship `scripts/package_desktop.py`, driven by two packaging backends that are **both installed as dev dependencies** (`pyinstaller` + `nuitka`) so every build stays 100% offline. Desktop packaging is consolidated into one symmetric recipe — `uv run just package [onedir|onefile|nuitka-onedir|nuitka-onefile] [--run]` — whose optional positional `mode` (case-insensitive, default `onedir`) names the backend and bundle layout:

- `onedir` *(default)* — PyInstaller folder bundle: a fast (~20 s) windowed build under `dist/<project>/`.
- `onefile` — PyInstaller single standalone executable directly in `dist/`.
- `nuitka-onedir` / `nuitka-onefile` — Nuitka native C compilation (`--standalone`/`--onefile`, `--enable-plugin=pyside6`, `assets/` bundled): slower to compile, but ships translated C instead of bytecode for IP protection and extra runtime speed. Requires a local C compiler (MSVC, MinGW64, gcc or clang).

The single `package` recipe (`package *args` in the generated `justfile`) takes the mode as an optional positional argument and forwards every argument to `scripts/package_desktop.py`, so appending `--run` builds and immediately launches the packaged executable: `uv run just package --run` or `uv run just package nuitka-onefile --run`. The legacy `--backend` / `--onefile` flags still work as per-invocation overrides — that is how `.github/workflows/release.yml` and custom scripts invoke the script.

`--ui desktop` projects also ship native installer packaging: `uv run just installer [pyinstaller|nuitka]` runs `scripts/build_installer.py`, which first rebuilds the matching onedir bundle via `scripts/package_desktop.py` (`onedir` or `nuitka-onedir`) and then wraps it for end users — on Windows with Inno Setup (`scripts/installer.iss`, compiled by `ISCC.exe` located on `PATH` or in the standard `Inno Setup 6` folders; the script is parameterized via `/DAppName` / `/DAppVersion` / `/DSourceDir` and produces `dist/<project>-Setup.exe` with a Start Menu shortcut, an optional Desktop icon, a per-user-or-system install directory and a clean uninstaller; when ISCC is missing, a silent `winget install --id JRSoftware.InnoSetup` runs first and the compiler is re-probed from `PATH` plus the standard `Inno Setup 6` folders without a shell restart — only when `winget` is unavailable, that install fails, or `ISCC.exe` is still not found does the friendly https://jrsoftware.org hint get printed and the build exit with status 1), on macOS with `hdiutil` (`dist/<project>-<version>.dmg`) and on Linux with three artifacts: a portable `dist/<project>-<version>-linux.tar.gz`, a zero-dependency self-extracting `dist/<project>-<version>-linux-installer.sh` (mode 0755; installs to `~/.local/opt/<project>` or `/opt/<project>` when root, symlinks `~/.local/bin/<project>` or `/usr/local/bin/<project>`, writes a `.desktop` menu entry and supports `--uninstall`), and a native `dist/<project>_<version>_<arch>.deb` built automatically whenever `dpkg-deb` is available (staging `DEBIAN/control`, an `/opt/<project>/` bundle copy, a `/usr/local/bin/<project>` wrapper and `/usr/share/applications/<project>.desktop`).

`--ui desktop` projects also accept `--release-mode {onefile,onedir,nuitka-onefile,nuitka-onedir}` (`-ReleaseMode` in PowerShell, case-insensitive, default `onefile`). Passing it with any non-desktop UI stack is a hard CLI error, because there is no bundle to release. These are the same four values `scripts/package_desktop.py` accepts as its positional `mode` argument (default `onedir` there), keeping `just package` and the release workflow symmetric. The mode fixes the `backend` / `bundle_mode` pair baked into the generated `.github/workflows/release.yml`: its `build-desktop` matrix job runs on the target OS runners (`windows-latest`, `ubuntu-latest`, `macos-latest`), installs the Qt runtime libraries — plus `patchelf` for Nuitka on Linux — executes `scripts/package_desktop.py`, and collects `release-assets/`; the dependent `release` job downloads every artifact and publishes `v<version>` via `softprops/action-gh-release@v2`. Both `workflow_dispatch` choice inputs (`backend`, `bundle_mode`) default to the scaffolded mode yet stay overridable per run, so one workflow can rebuild any of the four combinations on demand.

`core/io_utils.resource_path()` resolves `assets/` identically in dev, PyInstaller (`sys._MEIPASS`) and Nuitka standalone (`Path(__file__).resolve().parents[1]`) layouts.

```text
new-project/
├── .github/workflows/
│   ├── ci.yml              # Offline pytest + ruff + compileall matrix matching --platforms
│   └── release.yml         # Tag & notes publisher, or [--ui desktop] cross-OS build + GitHub Release pipeline
├── .streamlit/             # [--ui streamlit] First-paint theme & 127.0.0.1 server config
│   └── config.toml         # base = "dark", baseFontSize = 16, address = "127.0.0.1"
├── app.py                  # [--ui streamlit] Wide-layout entry point (faulthandler + version)
├── assets/
│   └── catalog.json        # Externalized rules, model catalogs, and hot-reloadable configs
├── core/
│   ├── __init__.py
│   ├── version.py          # Single-source cached version resolver (importlib.metadata + fallback)
│   ├── io_utils.py         # Atomic file writes (fsync + os.replace) & SHA-256 sealing helpers
│   └── worker_pool.py      # [Optional: --with-worker-pool] SQLite persistent async worker pool
├── desktop/                # [--ui desktop] PySide6 window package
│   ├── __init__.py
│   └── app.py              # QMainWindow + QApplication, runnable via python -m desktop.app
├── docs/adr/
│   └── 0001-architecture.md # Initial ADR (records target platforms and the chosen UI stack)
├── mobile/                 # [--ui mobile] Flet mobile app package
│   ├── __init__.py
│   ├── app.py              # build_ui(page) + main(page) SafeArea/Column shell via ft.run(main)
│   └── extensions/         # [--ui mobile] Custom Flutter extensions (Tier 3, tracked via .gitkeep)
├── pages/                  # [--ui streamlit] Multipage Streamlit views
├── scripts/
│   ├── bump.py             # Idempotent SemVer bumper & Conventional Commit CHANGELOG generator
│   ├── build_installer.py  # [--ui desktop] Native installer builder (Inno Setup / .dmg / .tar.gz / .sh / .deb)
│   ├── build_mobile.py     # [--ui mobile] Flet `flet build` target wrapper (apk/aab/ipa/web/...)
│   ├── installer.iss       # [--ui desktop] Inno Setup template (parameterized via /D flags)
│   └── package_desktop.py  # [--ui desktop] PyInstaller / Nuitka portable build script
├── tests/
│   ├── test_app_version.py # Dynamic tomllib version parity assertions
│   ├── test_build_installer.py # [--ui desktop] Offline winget auto-install + find_iscc + build_linux tests
│   ├── test_cold_import.py # Subprocess-isolated heavy-import leak guard (UI + ML frameworks)
│   ├── test_desktop_smoke.py # [--ui desktop] Offscreen window smoke test (no app.exec())
│   ├── test_gradio_smoke.py # [--ui gradio] Offline Blocks construction test (no server, no socket)
│   ├── test_io_utils.py    # Atomic write & SHA-256 integrity tests
│   ├── test_mobile_smoke.py # [--ui mobile] Offline dummy-Page smoke test (no window, no socket)
│   ├── test_web_api.py     # [--ui fastapi] Offline TestClient checks for / and /api/v1/health
│   └── test_worker_pool.py # [Optional: --with-worker-pool] Async worker pool test suite
├── tui/                    # [--ui textual] Textual TUI package
│   ├── __init__.py
│   └── app.py              # App subclass (name, version, platforms) via python -m tui.app
├── ui/                     # [--ui gradio] Gradio web UI package
│   ├── __init__.py
│   └── app.py              # build_demo() -> gr.Blocks echo demo served on 127.0.0.1:7860
├── web/                    # [--ui fastapi] FastAPI application package
│   ├── __init__.py
│   ├── app.py              # GET / (Jinja2) + GET /api/v1/health (JSON)
│   └── templates/
│       └── index.html      # UTF-8 responsive landing page
├── .env.example            # Tracked environment template
├── .gitignore              # Ignores .env, .venv/, build/, dist/, *.spec, models/, tools/, runs/, .cache/, /projects/, ROADMAP.md
├── .pre-commit-config.yaml # Local ruff check + ruff format --check hooks (language: system, offline)
├── AGENTS.md               # Engineering Standards & Guardrails
├── CHANGELOG.md
├── justfile                # Cross-platform task runner shortcuts (run, test, lint, fmt, check, bump)
├── main.py                 # Entry point with faulthandler.enable() and lazy-import discipline
├── pyproject.toml          # Single source of truth for version, ruff, and pytest (pythonpath)
└── README.md               # Structured project README (UI stack, quick start, shortcuts, roadmap)
```

## 9. Mobile (Flet) UI Stack & 3-Tier Native Hardware Access
`--ui mobile` (`-Ui mobile` in PowerShell) installs `flet` and scaffolds a mobile-first app: `mobile/__init__.py`, `mobile/app.py`, a tracked `mobile/extensions/.gitkeep`, `scripts/build_mobile.py`, `tests/test_mobile_smoke.py`, and a commented `[tool.flet]` hardware block in `pyproject.toml` (`org = "com.example"` and `product = "<pkg>"` active, every hardware tier a copy-paste recipe).

- **Entrypoint discipline:** `mobile/app.py` is pure ASCII and Ruff-clean. It enables `faulthandler` behind the `sys.stderr is not None` guard, exposes `build_ui(page: ft.Page) -> None` (a mobile-first `SafeArea`/`Column` shell showing the project name, `core.version.get_app_version()`, and the target platforms) plus a thin `main(page: ft.Page) -> None`, and starts with `ft.run(main)` — the modern Flet API (>= 0.25; in Flet 1.x `ft.app` is a module, not a callable, so `ft.run(main)` is the only valid entry). All business logic stays in UI-free `core/` modules.
- **Launch & build:** `uv run just run` maps to `uv run flet run mobile/app.py`; `uv run just build-mobile [target]` forwards the optional positional target (case-insensitive, default `apk`; choices `apk`, `aab`, `ipa`, `web`, `windows`, `linux`, `macos`) through stdlib-only `scripts/build_mobile.py` to `python -m flet.cli build <target>`.
- **Offline smoke test:** `tests/test_mobile_smoke.py` imports `mobile.app` and calls `build_ui` with a lightweight dummy `Page` stand-in, asserting the controls are recorded without a GUI window, display server, or network socket — the same offline-test bar as the desktop suite.
- **Cold-start guard:** `flet` is listed in `tests/test_cold_import.py` `HEAVY_MODULES`, so `import main` must never pull the framework into `sys.modules`.

Native hardware access is layered in **three tiers** (all documented as commented recipes inside the generated `[tool.flet]` block):

1. **Tier 1 — built-in Flet sensor plugins:** Flet first-party plugins (`flet-camera`, `flet-geolocator`, ...) cover the common device sensors. Declare `permissions = ["camera", "location", "microphone"]` and `dependencies = ["flet-camera", "flet-geolocator"]` under `[tool.flet]` in `pyproject.toml`, `uv add` the plugin, and `flet build` merges the permissions into the Android manifest / iOS Info.plist automatically.
2. **Tier 2 — native OS bridges (Pyjnius / Pyobjus):** for hardware Flet does not wrap (Bluetooth LE, NFC, serial, vendor SDKs), bridge the platform SDK from Python: `pyjnius` on Android (JVM) via `[tool.flet.android] dependencies`, `pyobjus` on iOS via `[tool.flet.ios] dependencies`. Pair each bridge with the raw OS permissions so runtime consent prompts appear instead of silent failures: Android manifest `BLUETOOTH_SCAN`, `BLUETOOTH_CONNECT`, `NFC`; iOS Info.plist `NSBluetoothAlwaysUsageDescription`, `NFCReaderUsageDescription`.
3. **Tier 3 — custom Flutter extensions:** drop hand-written Dart/Flutter plugin code under `mobile/extensions/` (tracked through `.gitkeep`) for anything the bridges cannot express cleanly, and wire it into the generated Flutter project at `flet build` time.

Every tier keeps the guardrail pattern: `mobile/app.py` stays a thin adapter, hardware calls are isolated behind small helpers, and each addition ships an offline test so CI never needs a physical device.

## 10. Pre-Commit & Code Review Audit Prompt
Run this checklist prompt against modified files before committing or releasing:

> Audit the modified files against our Project Engineering Standards & Guardrails:
> 1. Check for missing `faulthandler.enable()`, missing `encoding="utf-8"`, unescaped backslashes (`SyntaxWarning`), or `localhost` instead of `127.0.0.1`.
> 2. Verify zero top-level heavy imports (`torch`, `polars`, `pandas`, `openai`) and zero top-level UI-framework imports (`streamlit`, `textual`, `fastapi`, `PySide6`, `flet`, `gradio`) leaking into `core/` or `main.py`.
> 3. Verify all `asyncio` + SQLite operations use `to_thread` + locking, atomic `BEGIN IMMEDIATE` claims, `lease_id` fencing, and safe `CancelledError` rollback.
> 4. Check for `bool` accepted as `int/float`, unvalidated `NaN/inf`, non-atomic file writes, or cross-provider API key leaks.
> 5. Confirm offline `pytest` coverage and zero `SyntaxWarning` under `python -W error::SyntaxWarning -m py_compile`.
> List only concrete defects with exact file/line fixes, or confirm full compliance.

## 11. Bootstrap Master System Prompt (`AGENTS.md` / System Prompt)
Paste this prompt into `AGENTS.md` or the LLM System Prompt when starting any new repository:

> You are a principal Python systems architect. You MUST strictly enforce these engineering guardrails from the very first commit:
> 1. **Diagnostics & Hygiene:** Enable `import faulthandler; faulthandler.enable()` at every entry point (`app.py`, `main.py`, `pages/*.py`). Always pass `encoding="utf-8"` explicitly on file I/O, use raw strings (`r"..."`) for regexes and Windows paths (`python -W error::SyntaxWarning -m py_compile` must pass cleanly), and prefer `127.0.0.1` over `localhost`.
> 2. **Clean Architecture & Cold-Start Speed:** Keep all business logic inside UI-free modules (`core/`). Never import heavy libraries (`torch`, `transformers`, `openai`, `pandas`, `polars`, `huggingface_hub`) at module top-level in UI files; use `None` placeholders + lazy resolvers. Never spawn shell subprocesses (`powershell`, `wmic`, `nvidia-smi`, `sysctl`, `top`) on warm polling paths—use explicit 64-bit `ctypes.windll` bindings on Windows and direct `/proc` reads on Linux. Externalize catalogs/rules to `assets/*.json`.
> 3. **Async Concurrency & Security:** Never run synchronous `sqlite3` calls on the `asyncio` event loop; use `WAL` + `busy_timeout`, `asyncio.Lock` + `asyncio.to_thread(...)`, atomic `BEGIN IMMEDIATE` claims with `lease_id` fencing, and at-least-once rollback on cancellation. Reject `bool` as `int/float`, reject `NaN`/`inf`, write `.env`/JSON atomically (`mkstemp` + `os.replace`), and never leak API keys across providers.
> 4. **UI, Versioning & Git:** Run >1s tasks in daemon threads writing only to plain dicts with a `threading.Event` Cancel button. Define version once in `pyproject.toml`, ignore `.env`, `.venv/`, `models/`, `tools/`, `runs/`, `.cache/`, `/projects/`, and `ROADMAP.md` in `.gitignore`, write offline `pytest` tests, use `Conventional Commits`, and end every turn with changed files, test counts, and `git status`.
