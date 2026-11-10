"""Tests for the runtime allowlist (:class:`AccessControl`)."""

from __future__ import annotations

import json

from soulseek_bot.services.access import AccessControl


class TestQueries:
    def test_admin_is_always_allowed(self):
        access = AccessControl(admin_id=1, allowed=())

        assert access.is_admin(1)
        assert access.is_allowed(1)

    def test_members_are_allowed_others_are_not(self):
        access = AccessControl(admin_id=1, allowed={2, 3})

        assert access.is_allowed(2)
        assert access.is_allowed(3)
        assert not access.is_allowed(4)

    def test_allowed_ids_includes_admin(self):
        access = AccessControl(admin_id=1, allowed={2})

        assert access.allowed_ids == frozenset({1, 2})


class TestMutations:
    def test_add_and_remove(self):
        access = AccessControl(admin_id=1)

        assert access.add(5) is True
        assert access.is_allowed(5)
        assert access.add(5) is False  # already allowed
        assert access.remove(5) is True
        assert not access.is_allowed(5)
        assert access.remove(5) is False  # already gone

    def test_admin_cannot_be_removed(self):
        access = AccessControl(admin_id=1, allowed={1, 2})

        assert access.remove(1) is False
        assert access.is_allowed(1)


class TestPersistence:
    def test_first_load_seeds_from_environment(self, tmp_path):
        path = tmp_path / "access.json"

        access = AccessControl.load(path=path, admin_id=1, seed_allowed={2, 3})

        assert access.allowed_ids == frozenset({1, 2, 3})
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["admin_id"] == 1
        assert sorted(data["allowed"]) == [1, 2, 3]

    def test_mutations_survive_reload(self, tmp_path):
        path = tmp_path / "access.json"
        first = AccessControl.load(path=path, admin_id=1, seed_allowed={1, 2})
        first.add(3)
        first.remove(2)

        second = AccessControl.load(path=path, admin_id=1, seed_allowed={99})

        assert second.allowed_ids == frozenset({1, 3})

    def test_corrupt_file_is_reseeded(self, tmp_path):
        path = tmp_path / "access.json"
        path.write_text("{not json", encoding="utf-8")

        access = AccessControl.load(path=path, admin_id=1, seed_allowed={2})

        assert access.allowed_ids == frozenset({1, 2})
        data = json.loads(path.read_text(encoding="utf-8"))  # rewritten, valid again
        assert sorted(data["allowed"]) == [1, 2]

    def test_load_keeps_admin_even_if_missing_from_file(self, tmp_path):
        path = tmp_path / "access.json"
        path.write_text(json.dumps({"admin_id": 1, "allowed": [7]}), encoding="utf-8")

        access = AccessControl.load(path=path, admin_id=1)

        assert access.is_allowed(1)
        assert access.is_allowed(7)

    def test_in_memory_access_does_not_write_files(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)

        access = AccessControl(admin_id=1)
        access.add(2)

        assert list(tmp_path.iterdir()) == []
