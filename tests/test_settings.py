from pathlib import Path

import pytest
from django.urls import reverse

from hoardstuff import env, siteconfig


def test_saved_keys_are_never_shown(client, people):
    client.force_login(people["alex"])
    client.post(reverse("settings"), {"site_name": "Attic", "currency": "£"})
    client.post(reverse("sources"), {"tmdb_key": "abcdefghijklmnop"})
    page = client.get(reverse("sources")).text
    assert "Attic" in page and "abcdefghijkl" not in page and "ends in mnop" in page


@pytest.mark.parametrize(("person", "ways"), [("alex", 2), ("robin", 0)])
def test_who_runs_the_server_finds_its_settings_in_the_menu_and_the_account(client, people, person, ways):
    client.force_login(people[person])
    page = client.get(reverse("account")).text
    assert page.count(f'<a href="{reverse("settings")}">Server settings</a>') == ways


@pytest.mark.parametrize(("person", "ways"), [("alex", 1), ("robin", 0)])
def test_who_runs_the_server_finds_the_marketplace_in_the_menu(client, people, person, ways):
    client.force_login(people[person])
    page = client.get(reverse("home")).text
    assert page.count(f'<a href="{reverse("packages")}">Marketplace</a>') == ways


def test_an_empty_key_box_keeps_the_key_and_forget_removes_it(client, people):
    client.force_login(people["alex"])
    siteconfig.save("tmdb_key", "secret")
    client.post(reverse("sources"), {"tmdb_key": ""})
    assert siteconfig.get("tmdb_key") == "secret"
    client.post(reverse("sources"), {"tmdb_key_clear": "on"})
    assert siteconfig.get("tmdb_key") == ""


def test_environment_variable_wins_over_the_page(client, people, monkeypatch):
    monkeypatch.setenv("HOARDSTUFF_SITE_NAME", "Pinned")
    client.force_login(people["alex"])
    client.post(reverse("settings"), {"site_name": "Attic"})
    assert siteconfig.get("site_name") == "Pinned"
    assert "Set by HOARDSTUFF_SITE_NAME" in client.get(reverse("settings")).text


@pytest.mark.parametrize(
    ("url", "engine", "port"),
    [
        ("postgres://u:p%40ss@db:5433/hoard", "postgresql", "5433"),
        ("postgresql://u:p%40ss@db/hoard", "postgresql", ""),
        ("mariadb://u:p%40ss@db/hoard", "mysql", ""),
    ],
)
def test_database_address(url, engine, port):
    made = env.database(url, Path("/data"))
    assert made["ENGINE"].endswith(engine)
    assert (made["NAME"], made["USER"], made["PASSWORD"], made["PORT"]) == ("hoard", "u", "p@ss", port)


def test_bad_database_address_is_refused_without_showing_the_password():
    with pytest.raises(env.ConfigError) as error:
        env.database("oracle://u:hunter2@db/hoard", Path("/data"))
    assert "hunter2" not in str(error.value)


def test_no_address_means_sqlite(tmp_path):
    assert env.database("", tmp_path)["NAME"] == tmp_path / "hoardstuff.db"


def test_secret_key_is_made_once_and_kept_private(tmp_path, monkeypatch):
    monkeypatch.delenv("HOARDSTUFF_SECRET_KEY", raising=False)
    first = env.secret_key(tmp_path)
    assert len(first) > 40 and env.secret_key(tmp_path) == first
    assert (tmp_path / "secret_key").stat().st_mode & 0o077 == 0


def test_value_from_a_secret_file(tmp_path, monkeypatch):
    (tmp_path / "key").write_text("from-file\n")
    monkeypatch.setenv("HOARDSTUFF_TMDB_KEY_FILE", str(tmp_path / "key"))
    assert env.get("TMDB_KEY") == "from-file"


def test_the_guide_names_every_variable():
    guide = Path("docs/guide/settings.md").read_text()
    only_in_the_browser = {"light_logo", "dark_logo", "mail_google_token", "mail_google_address", "server_id"}
    names = {f"`HOARDSTUFF_{key.upper()}`" for key in siteconfig.OPTIONS.keys() - only_in_the_browser}
    assert not {name for name in names if name not in guide}
