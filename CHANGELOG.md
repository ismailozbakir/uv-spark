# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Versions are tagged `v<version>` and published automatically as GitHub Releases
(`.github/workflows/release.yml`) whenever `pyproject.toml` or this file changes
on `main`/`master`.

## [v0.3.1] - 2027-01-02

### Fixed

- fix(worker-pool): require multiplier >= 1.0 in RetryConfig and compute_backoff
- fix(worker-pool): compute exponential backoff purely in log-space without intermediate overflow

## [v0.3.0] - 2027-01-02

### Fixed

- fix(worker-pool): compute exponential backoff purely in log-space without intermediate overflow
- fix(worker-pool): avoid cap/base overflow for subnormal base_delay in compute_backoff

## [v0.2.9] - 2027-01-02

### Fixed

- fix(worker-pool): avoid cap/base overflow for subnormal base_delay in compute_backoff
- fix(worker-pool): prevent OverflowError in compute_backoff for extreme multipliers

## [v0.2.8] - 2027-01-02

### Fixed

- fix(worker-pool): prevent OverflowError in compute_backoff for extreme multipliers

## [v0.2.7] - 2027-01-02

### Changed

- test(worker-pool): upgrade lease fencing test to a true two-worker race

### Fixed

- fix: validate jitter in compute_backoff and strengthen fencing/parity tests

## [v0.2.6] - 2027-01-02

### Changed

- docs: rewrite beginner-friendly READMEs and disable Streamlit usage stats
- new readme.md

### Fixed

- fix: validate jitter in compute_backoff and strengthen fencing/parity tests

## [v0.2.5] - 2027-01-02

### Changed

- docs: rewrite beginner-friendly READMEs and disable Streamlit usage stats
- new readme.md

## [v0.2.4] - 2027-01-02

### Changed

- ci: upgrade pinned GitHub Actions to Node.js 24 releases
- test(worker-pool): tune lease heartbeat margins for loaded CI runners

## [v0.2.3] - 2027-01-02

### Changed

- test(worker-pool): tune lease heartbeat margins for loaded CI runners

### Fixed

- fix(ps1): delete process env vars cleanly on pwsh 7 via Remove-ProcessEnvironmentVariable

## [v0.2.2] - 2027-01-02

### Fixed

- fix(ps1): delete process env vars cleanly on pwsh 7 via Remove-ProcessEnvironmentVariable
- fix(ps1): properly unset UV_NO_WORKSPACE across PowerShell 5.1 and pwsh 7

## [v0.2.1] - 2027-01-02

### Fixed

- fix(ps1): properly unset UV_NO_WORKSPACE across PowerShell 5.1 and pwsh 7
- fix: isolate scaffolded projects from parent uv workspaces

## [v0.2.0] - 2027-01-01

- Maintenance release - no notable changes.

## [v0.1.0] - 2027-01-01

### Added

- Initial versioned release of `uv-spark`: the cross-platform, zero-dependency `bootstrap.py` / `bootstrap.ps1` project scaffolder with byte-for-byte identical outputs from both entrypoints, six full UI stacks plus a CLI core (Streamlit, Textual, FastAPI, Desktop, Mobile/Flet, Gradio), offline quality gates (`ruff check`, `ruff format --check`, `compileall`, `pytest`, local `pre-commit` hooks), AI-agent guardrails (`AGENTS.md` + ADR-0001), native installer builders (Inno Setup, `.dmg`, `.deb`, shell), and the parity + lifecycle guard suites (`tests/test_bootstrapper_parity.py`, `tests/test_bootstrapper_lifecycle.py`).
- **Maintainer release automation** (repo-scoped, ported from the `llm-eval-lab` maintainer workflow): `pyproject.toml` as the single version anchor, the root `justfile` (`uv run just` -> default/test/lint/fmt/check/bump) exposing the idempotent `scripts/bump.py` engine as `uv run just bump` (uv version sync + commit-log-derived CHANGELOG scaffolding + version-guard verification), dynamic version-sync guards in `tests/test_repo_version.py` (expectations always read from `pyproject.toml` via `tomllib`, never hardcoded), and the two-way `.github/workflows/release.yml` GitHub Releases automation - it creates the Release for a new `v<version>` tag and refreshes the notes of an already-published Release whenever `CHANGELOG.md` is refined after the tag.

[v0.3.1]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.3.1

[v0.3.0]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.3.0

[v0.2.9]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.9

[v0.2.8]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.8

[v0.2.7]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.7

[v0.2.6]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.6

[v0.2.5]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.5

[v0.2.4]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.4

[v0.2.3]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.3

[v0.2.2]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.2

[v0.2.1]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.1

[v0.2.0]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.2.0

[v0.1.0]: https://github.com/ismailozbakir/uv-spark/releases/tag/v0.1.0
