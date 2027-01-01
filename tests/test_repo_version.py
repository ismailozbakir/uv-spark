"""Version-sync guard for the uv-spark repository ITSELF (maintainer scope).

Port of the ``llm-eval-lab`` ``tests/test_app_version.py`` contract: every
expectation is read DYNAMICALLY from ``pyproject.toml`` via tomllib - version
literals are never hardcoded in this file - so ``scripts/bump.py`` releases
never need edits here; a drifted version surface is the only thing that can
fail. Offline and fast: no network, no scaffolding, no git writes.

Scope guard: this suite covers the repo's OWN release automation only. The
scaffold templates (``bootstrap.py`` / ``bootstrap.ps1`` / ``worker_pool.py`` /
``AGENTS.md``) are deliberately NOT version-anchored to the repo version -
generated projects carry their own ``version`` + ``just bump`` - so no test
here may require template drift with the repo version.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
CHANGELOG = ROOT / "CHANGELOG.md"
RELEASE_WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
BUMP_SCRIPT = ROOT / "scripts" / "bump.py"
PYTHON_VERSION_FILE = ROOT / ".python-version"
JUSTFILE = ROOT / "justfile"

# Same strict SemVer core as scripts/bump.py (kept independent on purpose: a
# broken regex in bump.py must not silently bless an invalid declared version).
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def _pyproject_data() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def _declared_version() -> str:
    """The version pyproject.toml declares - the single source of truth.

    Every assertion in this module compares against this DYNAMIC read instead
    of a hardcoded literal, so a future bump needs no test edits (the project
    rule: "dynamic version assertions in tests - never hardcode version
    literals in version-sync tests").
    """
    return str(_pyproject_data()["project"]["version"])


@pytest.fixture(scope="module")
def bump_module():
    """scripts/bump.py as a module (same lazy spec pattern as the lifecycle guard)."""
    spec = importlib.util.spec_from_file_location("uv_spark_bump_under_test", BUMP_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# --- the version anchor itself -------------------------------------------------


def test_pyproject_is_the_single_version_anchor():
    """pyproject.toml declares uv-spark with a valid SemVer and stays an
    UNPACKAGED project (``package = false``) exactly like llm-eval-lab's
    anchor: the repo tooling runs from source, never installed."""
    data = _pyproject_data()
    project = data["project"]
    assert project["name"] == "uv-spark"
    assert SEMVER_RE.match(str(project["version"])), project["version"]
    assert data["tool"]["uv"]["package"] is False
    assert (ROOT / str(project["readme"])).is_file()


def test_python_version_pin_is_within_requires_python():
    """.python-version (the maintainer env, mirrors CI's 3.12) must satisfy the
    declared ``requires-python`` lower bound."""
    pinned = tuple(int(part) for part in PYTHON_VERSION_FILE.read_text().strip().split(".")[:2])
    requires_python = str(_pyproject_data()["project"]["requires-python"])
    match = re.search(r">=(\d+)\.(\d+)", requires_python)
    assert match is not None, requires_python
    lower_bound = (int(match.group(1)), int(match.group(2)))
    assert pinned >= lower_bound, f"{pinned} < {lower_bound}"


# --- CHANGELOG <-> pyproject sync (what release.yml consumes) -------------------


def test_changelog_has_section_for_declared_version():
    """release.yml extracts the ``## [v<version>]`` section for GitHub Release
    notes; the declared version MUST have one (boundary-checked like the
    workflow's own extractor so v1.0 never matches v1.0.1)."""
    ver = _declared_version()
    heading = f"## [v{ver}]"
    text = CHANGELOG.read_text(encoding="utf-8")
    assert any(
        line.startswith(heading) and (len(line) == len(heading) or line[len(heading)] == " ")
        for line in text.splitlines()
    ), f"CHANGELOG.md has no `{heading}` section for the declared version {ver}"


def test_changelog_sections_are_ordered_newest_first():
    """All ``## [vX.Y.Z]`` headings must appear in strictly descending SemVer
    order - the bump script prepends, and a hand-edited file must not drift."""
    text = CHANGELOG.read_text(encoding="utf-8")
    versions = [
        tuple(int(part) for part in match)
        for match in re.findall(r"(?m)^## \[v(\d+)\.(\d+)\.(\d+)\]", text)
    ]
    assert versions, "no version headings found in CHANGELOG.md"
    assert versions == sorted(versions, reverse=True), versions


def test_changelog_has_no_todo_placeholders():
    """Placeholder scaffolding must never reach the published notes (the
    release workflow strips leftover TODO: lines, but writing them is a bug)."""
    assert "TODO:" not in CHANGELOG.read_text(encoding="utf-8")


# --- release workflow wiring ----------------------------------------------------


def test_release_workflow_is_wired_to_the_version_anchor():
    """The GitHub Releases automation must exist and stay connected to the
    anchor: trigger on pyproject.toml/CHANGELOG.md changes, read the version
    via tomllib, and support BOTH the create (new tag) and the refresh
    (already-published tag) paths."""
    text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    assert "pyproject.toml" in text and "CHANGELOG.md" in text
    assert "['project']['version']" in text  # tomllib read of the anchor
    assert "gh release create" in text
    assert "gh release edit" in text
    assert "workflow_dispatch" in text
    assert "contents: write" in text


# --- scripts/bump.py behaviour (offline unit tests of the ported logic) ---------


def test_bump_script_targets_this_repo_version_surface(bump_module):
    """The ported bump script points at THIS repo: its ROOT is the repo root,
    its SemVer core accepts the declared version, and its verification step
    runs this very test module."""
    assert bump_module.ROOT == ROOT
    assert bump_module.SEMVER_RE.match(_declared_version())
    assert bump_module.VERIFY_TARGET == "tests/test_repo_version.py"


def test_bump_version_arg_validation(bump_module):
    """A leading 'v' is tolerated; anything that is not strict
    MAJOR.MINOR.PATCH SemVer exits 1 (bad argument, not a step failure)."""
    assert bump_module.parse_version_arg("1.2.3") == "1.2.3"
    assert bump_module.parse_version_arg("v2.0.0") == "2.0.0"
    assert bump_module.parse_version_arg(" V10.11.12 ") == "10.11.12"
    for bad in ("1.2", "1.2.3.4", "01.2.3", "1.2.3-rc1", "1.2.3+build", "x.y.z", ""):
        with pytest.raises(SystemExit) as excinfo:
            bump_module.parse_version_arg(bad)
        assert excinfo.value.code == 1, bad


def test_bump_commit_classification_buckets(bump_module):
    """feat -> Added, fix -> Fixed, chore(release) -> excluded (None),
    everything else -> Changed (Conventional Commits, llm-eval-lab parity)."""
    classify = bump_module.classify_commit
    assert classify("feat: add thing") == "Added"
    assert classify("feat(ui,filter): refine widget") == "Added"
    assert classify("feat(cli)!: breaking change") == "Added"
    assert classify("fix: crash on startup") == "Fixed"
    assert classify("fix(runner): Windows path") == "Fixed"
    assert classify("chore(release): bump version to v9.9.9") is None
    assert classify("chore: tooling tweak") == "Changed"
    assert classify("docs: readme") == "Changed"
    assert classify("plain commit subject") == "Changed"


def test_bump_changelog_section_rendering(bump_module):
    """Empty subsections are omitted, TODO placeholders never appear, and a
    release with nothing to list renders one clean maintenance bullet."""
    section = bump_module.build_changelog_section(
        "9.9.9",
        "2027-01-01",
        ["feat: add a", "fix: fix b", "chore(release): bump version to v9.9.8", "docs: c"],
        "v9.9.8",
    )
    assert section.startswith("## [v9.9.9] - 2027-01-01")
    assert "### Added" in section and "- feat: add a" in section
    assert "### Fixed" in section and "- fix: fix b" in section
    assert "### Changed" in section and "- docs: c" in section
    assert "bump version to v9.9.8" not in section  # release chores excluded
    assert "TODO:" not in section

    empty = bump_module.build_changelog_section("9.9.8", "2027-01-01", [], "v9.9.7")
    assert "Maintenance release" in empty
    assert "### Added" not in empty and "### Changed" not in empty and "### Fixed" not in empty


def test_bump_sync_changelog_is_idempotent_and_prepends(bump_module, tmp_path, monkeypatch):
    """sync_changelog keeps an existing hand-written section untouched and
    prepends a new one above the first heading, updating the link footer."""
    monkeypatch.setattr(bump_module, "ROOT", tmp_path)
    changelog = tmp_path / "CHANGELOG.md"
    original = (
        "# Changelog\n\n"
        "## [v9.9.9] - 2027-01-01\n\n"
        "### Added\n\n"
        "- hand-written curated note\n\n"
        "[v9.9.9]: https://example.com/releases/tag/v9.9.9\n"
    )
    changelog.write_text(original, encoding="utf-8")

    # Re-running the SAME version must never clobber curated notes.
    bump_module.sync_changelog("9.9.9")
    assert changelog.read_text(encoding="utf-8") == original

    # A NEW version prepends its section above the first heading and extends
    # the link footer (derived from the existing [vX]: URL line). tmp_path is
    # not a git repo, so the notes fall back to the maintenance bullet.
    bump_module.sync_changelog("10.0.0")
    text = changelog.read_text(encoding="utf-8")
    assert text.count("## [v10.0.0]") == 1
    assert text.index("## [v10.0.0]") < text.index("## [v9.9.9]")
    assert "hand-written curated note" in text
    assert "[v10.0.0]: https://example.com/releases/tag/v10.0.0" in text
    assert "TODO:" not in text


def test_root_justfile_exposes_maintainer_recipes():
    """The root justfile is the maintainer command surface - same style as the
    generated projects' justfile: it must exist, expose the `bump` and `check`
    recipes, delegate `bump` to scripts/bump.py (the engine stays the single
    implementation) and keep the cross-platform windows-shell setting.
    """
    text = JUSTFILE.read_text(encoding="utf-8")
    assert 'set windows-shell := ["powershell.exe", "-NoLogo", "-Command"]' in text
    assert re.search(r"(?m)^bump version:", text)
    assert re.search(r"(?m)^check:", text)
    assert "uv run python scripts/bump.py {{version}}" in text
    assert re.search(r"(?m)^test:", text) and "uv run pytest" in text
