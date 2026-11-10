"""Tests for downloads-directory pruning."""

from __future__ import annotations

import os
import time

from soulseek_bot.services.storage import prune_downloads


def touch(path, size: int, age_seconds: float = 0.0) -> None:
    """Create a file of ``size`` bytes with an mtime ``age_seconds`` in the past."""
    path.write_bytes(b"x" * size)
    stamp = time.time() - age_seconds
    os.utime(path, (stamp, stamp))


class TestPruneDownloads:
    def test_keeps_everything_within_budget(self, tmp_path):
        touch(tmp_path / "a.mp3", 100)
        touch(tmp_path / "b.mp3", 100)

        removed = prune_downloads(tmp_path, max_bytes=1000)

        assert removed == []
        assert sorted(p.name for p in tmp_path.iterdir()) == ["a.mp3", "b.mp3"]

    def test_removes_oldest_files_first(self, tmp_path):
        touch(tmp_path / "old.mp3", 300, age_seconds=100)
        touch(tmp_path / "new.mp3", 300, age_seconds=1)

        removed = prune_downloads(tmp_path, max_bytes=350)

        assert [p.name for p in removed] == ["old.mp3"]
        assert sorted(p.name for p in tmp_path.iterdir()) == ["new.mp3"]

    def test_removes_until_the_budget_is_met(self, tmp_path):
        touch(tmp_path / "a.mp3", 200, age_seconds=30)
        touch(tmp_path / "b.mp3", 200, age_seconds=20)
        touch(tmp_path / "c.mp3", 200, age_seconds=10)

        removed = prune_downloads(tmp_path, max_bytes=250)

        assert [p.name for p in removed] == ["a.mp3", "b.mp3"]
        assert sorted(p.name for p in tmp_path.iterdir()) == ["c.mp3"]

    def test_missing_directory_is_not_an_error(self, tmp_path):
        removed = prune_downloads(tmp_path / "nope", max_bytes=1000)

        assert removed == []

    def test_empty_budget_prunes_everything(self, tmp_path):
        touch(tmp_path / "a.mp3", 10)

        removed = prune_downloads(tmp_path, max_bytes=0)

        assert [p.name for p in removed] == ["a.mp3"]
        assert list(tmp_path.iterdir()) == []
