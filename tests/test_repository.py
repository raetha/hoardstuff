"""Rules for the workflows and scripts that nothing else would notice breaking."""

import io
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import dev_build  # noqa: E402
import hiding  # noqa: E402
import rebuild  # noqa: E402
import release_notes  # noqa: E402

WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))
DATABASES = sorted(str(path.relative_to(ROOT)) for path in (ROOT / "examples/databases").glob("*/compose.yaml"))
INTERNET = sorted(str(path.relative_to(ROOT)) for path in (ROOT / "examples/internet").glob("*/compose.yaml"))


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


def test_rebuilds_are_numbered_per_release():
    tags = ["latest", "0.1", "0.1.0", "0.1.0-dev.7", "0.1.0.2", "0.1.0.10", "0.1.01.50"]
    assert rebuild.next_rebuild("0.1.0", tags) == "0.1.0.11"
    assert rebuild.next_rebuild("0.1.1", tags) == "0.1.1.1"


def test_a_rebuild_lists_what_changed():
    old = {"python": "3.15.3", "musl (Alpine)": "1.2.6-r7", "gone (Alpine)": "1-r0"}
    new = {"python": "3.15.3", "musl (Alpine)": "1.2.6-r8", "idna (Python)": "3.11"}
    assert rebuild.differences(old, new) == [
        ("gone (Alpine)", "1-r0", "removed"),
        ("idna (Python)", "not included", "3.11"),
        ("musl (Alpine)", "1.2.6-r7", "1.2.6-r8"),
    ]
    assert rebuild.differences(old, old) == []


def test_a_rebuild_is_only_published_after_the_tests():
    jobs = yaml.safe_load((ROOT / ".github/workflows/rebuild.yml").read_text())["jobs"]
    assert "test" in jobs["publish"]["needs"] and "if" not in jobs["publish"]
    tested = [run["platform"] for run in jobs["test"]["strategy"]["matrix"]["include"]]
    build = next(step for step in jobs["build"]["steps"] if step.get("id") == "image")
    assert tested == build["with"]["platforms"].split(",")


def test_everything_uses_the_python_of_the_image():
    image = re.search(r"python:([\d.]+)-alpine", (ROOT / "docker/Dockerfile").read_text())[1]
    for path in WORKFLOWS:
        for _name, _job, step in _steps(yaml.safe_load(path.read_text())):
            if (step.get("uses") or "").startswith("actions/setup-python@"):
                assert step["with"]["python-version"] == image, path.name
    assert f'target-version = "py{image.replace(".", "")}"' in (ROOT / ".ruff.toml").read_text()
    assert f"python{image} " in (ROOT / "scripts/run_tests.sh").read_text()
    assert f"Python {image}" in (ROOT / ".grype.yaml").read_text()


def test_every_compose_file_gives_the_container_the_same_few_rights():
    limits = {
        "read_only": True,
        "tmpfs": ["/tmp:size=512m,noexec,nosuid,nodev"],
        "pids_limit": 200,
        "cap_drop": ["ALL"],
        "cap_add": ["CHOWN", "DAC_READ_SEARCH", "SETGID", "SETUID"],
        "security_opt": ["no-new-privileges:true"],
    }
    for name in ("compose.yaml", "examples/docker-compose.yml.example", *DATABASES, *INTERNET):
        service = yaml.safe_load((ROOT / name).read_text())["services"]["hoardstuff"]
        assert {key: service.get(key) for key in limits} == limits, name
    smoke_test = (ROOT / "scripts/test_image.sh").read_text()
    assert f"--tmpfs {limits['tmpfs'][0]} " in smoke_test
    assert set(re.findall(r"--cap-add (\w+)", smoke_test)) == set(limits["cap_add"])


def test_every_example_runs_the_same_published_image():
    """The newest test build until the first release, and the latest release after it."""
    tag = "dev" if (ROOT / "DRAFT").exists() else "latest"
    for name in ("examples/docker-compose.yml.example", *DATABASES, *INTERNET):
        service = yaml.safe_load((ROOT / name).read_text())["services"]["hoardstuff"]
        assert service["image"] == f"ghcr.io/raetha/hoardstuff:${{IMAGE_TAG:-{tag}}}", name
        assert "build" not in service, name
    for path in (ROOT / "examples").rglob(".env.example"):
        assert re.findall(r"IMAGE_TAG=(\S+)", path.read_text()) == [tag], path


@pytest.mark.parametrize("name", DATABASES)
def test_nothing_outside_reaches_an_examples_database(name):
    """HoardStuff unpickles what Valkey holds, so whoever can write there could run code in it."""
    text = (ROOT / name).read_text()
    compose = yaml.safe_load(text)
    assert compose["networks"]["data"] == {"internal": True}
    passwords = {"valkey": "VALKEY_PASSWORD"} | ({} if "sqlite" in name else {"db": "DB_PASSWORD"})
    assert set(compose["services"]) == {"hoardstuff", *passwords}
    for service, password in passwords.items():
        found = compose["services"][service]
        assert found["networks"] == ["data"] and "ports" not in found
        assert found["read_only"] and found["cap_drop"] == ["ALL"]
        assert f"${{{password}:?" in text


@pytest.mark.parametrize("name", INTERNET)
def test_an_internet_example_only_lets_people_in_through_its_proxy(name):
    compose = yaml.safe_load((ROOT / name).read_text())
    proxy, app = compose["services"].get("proxy"), compose["services"]["hoardstuff"]
    assert "ports" not in app
    if proxy:
        assert proxy.get("ports", []) == ([] if "cloudflared" in name else ["0.0.0.0:80:80", "0.0.0.0:443:443"])
        assert app["environment"]["HOARDSTUFF_TRUSTED_PROXIES"] == proxy["networks"]["hoard"]["ipv4_address"]
        assert proxy["read_only"] and proxy["cap_drop"] == ["ALL"]
        assert not any("docker.sock" in volume for volume in proxy.get("volumes", []))
    bridge = compose["networks"]["hoard"]["driver_opts"]["com.docker.network.bridge.name"]
    assert f"bridge={bridge} " in (ROOT / "examples/internet/keep-in.sh").read_text()
    if "cloudflared" not in name:  # what a tunnel leads to is set at Cloudflare
        assert any("/setup" in path.read_text() for path in (ROOT / name).parent.iterdir())


def test_only_changes_to_the_image_make_a_test_build():
    def changed(name):
        return dev_build.ships({"status": "ahead", "files": [{"filename": name}]})

    assert changed("hoardstuff/urls.py") and changed("requirements.txt")
    assert not changed("docs/backlog.md") and not changed("tests/conftest.py")
    assert dev_build.ships({"status": "diverged", "files": []})


def test_sources_are_asked_with_keys_that_nobody_gets_to_see():
    workflow = yaml.safe_load((ROOT / ".github/workflows/sources.yml").read_text())
    assert "pull_request_target" not in workflow[True]  # it would give a stranger's code the keys. True is "on"
    asked = next(step for _name, _job, step in _steps(workflow) if "check_sources" in step.get("run", ""))
    assert asked["env"] == {name: f"${{{{ secrets.{name} }}}}" for name in asked["env"]}
    script = (ROOT / "scripts/check_sources.py").read_text().split("WITH_KEYS = {", 1)[1].split("\n}", 1)[0]
    wanted = re.findall(r'"([A-Z_]+_(?:KEY|TOKEN|ID|SECRET))"', script)
    assert {f"HOARDSTUFF_{name}" for name in wanted} == set(asked["env"])
    assert all(name.endswith(hiding.SECRET) for name in asked["env"])


def test_a_key_is_not_printed():
    out = io.StringIO()
    hidden = hiding.Hiding(out, ["a+b/c=", "a+b/c=longer", ""])
    print("https://a.example/?key=a%2Bb%2Fc%3D&x=1", "Bearer a+b/c=longer", "fine", file=hidden)
    assert out.getvalue() == "https://a.example/?key=***&x=1 Bearer *** fine\n"
