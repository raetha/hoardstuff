"""Rules for the workflows and scripts that nothing else would notice breaking."""

import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import dev_build  # noqa: E402
import release_notes  # noqa: E402

WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))


def _steps(workflow):
    for name, job in workflow["jobs"].items():
        for step in job["steps"]:
            yield name, job, step


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflow_rules(path):
    workflow = yaml.safe_load(path.read_text())
    assert workflow["permissions"] == {"contents": "read"}
    for name, _job, step in _steps(workflow):
        assert "${{" not in step.get("run", ""), f"{name}: pass values to scripts through env"
        if uses := step.get("uses"):
            assert re.search(r"@[0-9a-f]{40}$", uses), f"{name}: {uses} isn't pinned"
        if (step.get("uses") or "").startswith("actions/checkout@") and name != "sync-dev":
            assert step["with"]["persist-credentials"] is False


def test_the_gate_waits_for_every_check():
    jobs = yaml.safe_load((ROOT / ".github/workflows/build.yml").read_text())["jobs"]
    assert jobs["ci"]["name"] == "CI passed" and jobs["ci"]["permissions"] == {}
    assert set(jobs["ci"]["needs"]) == set(jobs) - {"ci", "image", "release", "sync-dev"}


def test_changelog_is_in_order():
    release_notes.check(release=False)


def test_test_builds_are_counted_per_version():
    tags = ["0.1.0-dev.1", "0.1.0-dev.12", "0.2.0-dev.40", "latest"]
    assert dev_build.next_build("0.1.0", tags) == "0.1.0-dev.13"
    assert dev_build.next_build("0.3.0", tags) == "0.3.0-dev.1"
    assert dev_build.base_version("1.2.3", released=True) == "1.2.4"


def test_only_changes_to_the_image_make_a_test_build():
    def changed(name):
        return dev_build.ships({"status": "ahead", "files": [{"filename": name}]})

    assert changed("hoardstuff/urls.py") and changed("requirements.txt")
    assert not changed("docs/backlog.md") and not changed("tests/conftest.py")
    assert dev_build.ships({"status": "diverged", "files": []})
