"""Uninstall removes only what the install created (F5) and restores user values (F6)."""
from __future__ import annotations

import subprocess

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from hermes_librarian import preinstall


class Docker:
    def __init__(self, present: bool):
        self.present = present
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        code = 0 if (argv[:3] != ["docker", "image", "inspect"] or self.present) else 1
        return subprocess.CompletedProcess(argv, code, "", "")


def fresh_install(home, docker):
    preinstall.record(home, [home / ".env"], {"HYBRID_AGE_GRAPH"}, installed_before=False, runner=docker)
    before = preinstall.profile_file_hashes(home)
    profile = home / "profiles" / "librarian"
    for sub in ("sessions", "memories", "logs"):
        (profile / sub).mkdir(parents=True)
    (profile / "SOUL.md").write_text("soul\n")
    (profile / "config.yaml").write_text("memory: {}\n")
    (profile / ".env").write_text("")
    (profile / "logs" / "agent.log").write_text("log\n")
    (home / "plugins").mkdir()
    (home / "run").mkdir()
    preinstall.remember_profile_files(home, before)
    return profile


def reinstall(home, config_text):
    """A later install run that rewrites the profile's config.yaml."""
    before = preinstall.profile_file_hashes(home)
    (home / "profiles" / "librarian" / "config.yaml").write_text(config_text)
    preinstall.remember_profile_files(home, before)


def test_full_uninstall_removes_what_the_install_created(tmp_path, monkeypatch):
    monkeypatch.setattr(preinstall.shutil, "which", lambda name: "/usr/bin/docker")
    docker = Docker(present=False)
    fresh_install(tmp_path, docker)
    notes = preinstall.remove_created(tmp_path, preinstall.load(tmp_path), full=True, runner=docker)
    assert notes == []
    for rel in ("profiles", "plugins", "run"):
        assert not (tmp_path / rel).exists()
    assert ["docker", "image", "rm", preinstall.IMAGE] in docker.calls


def test_keep_db_keeps_the_image_and_the_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(preinstall.shutil, "which", lambda name: "/usr/bin/docker")
    docker = Docker(present=False)
    profile = fresh_install(tmp_path, docker)
    preinstall.remove_created(tmp_path, preinstall.load(tmp_path), full=False, runner=docker)
    assert not any(call[:3] == ["docker", "image", "rm"] for call in docker.calls)
    assert profile.is_dir()
    assert not (tmp_path / "plugins").exists() and not (tmp_path / "run").exists()


def test_an_image_that_was_already_there_stays(tmp_path, monkeypatch):
    monkeypatch.setattr(preinstall.shutil, "which", lambda name: "/usr/bin/docker")
    docker = Docker(present=True)  # e.g. the development stack built it
    fresh_install(tmp_path, docker)
    preinstall.remove_created(tmp_path, preinstall.load(tmp_path), full=True, runner=docker)
    assert not any(call[:3] == ["docker", "image", "rm"] for call in docker.calls)


def test_a_used_profile_is_kept(tmp_path):
    profile = fresh_install(tmp_path, None)
    (profile / "sessions" / "s1.json").write_text("{}")
    notes = preinstall.remove_created(tmp_path, preinstall.load(tmp_path), full=True, runner=None)
    assert profile.is_dir() and notes and "Kept" in notes[0]


def test_folders_that_existed_before_stay_even_when_empty(tmp_path):
    for rel in ("plugins", "run", "profiles/librarian"):
        (tmp_path / rel).mkdir(parents=True)
    preinstall.record(tmp_path, [], set(), installed_before=False, runner=None)
    preinstall.remove_created(tmp_path, preinstall.load(tmp_path), full=True, runner=None)
    for rel in ("plugins", "run", "profiles/librarian"):
        assert (tmp_path / rel).is_dir()


def test_no_record_means_nothing_is_removed(tmp_path):
    (tmp_path / "plugins").mkdir()
    assert preinstall.remove_created(tmp_path, None, full=True, runner=None) == []
    assert (tmp_path / "plugins").is_dir()


def test_snapshot_is_private(tmp_path):
    (tmp_path / ".env").write_text("HYBRID_AGE_GRAPH=mine\n")
    preinstall.record(tmp_path, [tmp_path / ".env"], {"HYBRID_AGE_GRAPH"}, installed_before=False, runner=None)
    assert preinstall.snapshot_path(tmp_path).stat().st_mode & 0o777 == 0o600


def test_the_kept_database_password_does_not_make_a_profile_the_users(tmp_path):
    profile = fresh_install(tmp_path, None)
    known = preinstall.load(tmp_path)["profile_files"]
    (profile / ".env").write_text("HERMES_PG_PASSWORD=abc\n")
    assert not preinstall.profile_holds_user_data(profile, known)
    (profile / ".env").write_text("HERMES_PG_PASSWORD=abc\nMY_KEY=1\n")
    assert preinstall.profile_holds_user_data(profile, known)


@pytest.mark.parametrize("name", ["SOUL.md", "config.yaml"])
def test_a_profile_whose_scaffold_the_user_edited_is_kept(tmp_path, name):
    profile = fresh_install(tmp_path, None)
    (profile / name).write_text("my own instructions\n")
    notes = preinstall.remove_created(tmp_path, preinstall.load(tmp_path), full=True, runner=None)
    assert (profile / name).read_text() == "my own instructions\n"
    assert notes and "Kept" in notes[0]


def test_a_reinstall_does_not_adopt_the_users_edits(tmp_path):
    profile = fresh_install(tmp_path, None)
    (profile / "config.yaml").write_text("# mine\nmemory: {}\n")
    reinstall(tmp_path, "# mine\nmemory: {provider: hermes-librarian}\n")
    preinstall.remove_created(tmp_path, preinstall.load(tmp_path), full=True, runner=None)
    assert profile.is_dir()


def test_a_reinstall_that_rewrites_untouched_scaffold_still_cleans_up(tmp_path):
    profile = fresh_install(tmp_path, None)
    reinstall(tmp_path, "memory: {provider: hermes-librarian}\n")
    preinstall.remove_created(tmp_path, preinstall.load(tmp_path), full=True, runner=None)
    assert not profile.exists()


def test_a_snapshot_without_fingerprints_keeps_the_profile(tmp_path):
    preinstall.record(tmp_path, [], set(), installed_before=False, runner=None)
    profile = tmp_path / "profiles" / "librarian"
    profile.mkdir(parents=True)
    (profile / "SOUL.md").write_text("soul\n")
    preinstall.remove_created(tmp_path, preinstall.load(tmp_path), full=True, runner=None)
    assert profile.is_dir()


@settings(max_examples=50, deadline=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(edit=st.binary(min_size=1, max_size=200), name=st.sampled_from(["SOUL.md", "config.yaml"]))
def test_property_full_uninstall_never_deletes_edited_scaffold(tmp_path_factory, edit, name):
    home = tmp_path_factory.mktemp("home")
    profile = fresh_install(home, None)
    if edit == (profile / name).read_bytes():
        return
    (profile / name).write_bytes(edit)
    preinstall.remove_created(home, preinstall.load(home), full=True, runner=None)
    assert (profile / name).read_bytes() == edit
