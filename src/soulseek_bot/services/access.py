"""Runtime access control: the allowlist and its admin.

The bot is private: only allowlisted Telegram users may use it. The allowlist
is seeded from the environment on first start (see
:mod:`soulseek_bot.config`) and afterwards managed at runtime by the bot
admin via ``/admin allow`` / ``/admin disallow``. Changes are persisted as
JSON so they survive restarts.

This class is deliberately the single authority for "may this user use the
bot" and "is this user the admin". Future admin-only features (statistics,
service control, …) should gate on :meth:`AccessControl.is_admin` and live in
:mod:`soulseek_bot.bot.handlers.admin`.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable
from pathlib import Path

logger = logging.getLogger(__name__)


class AccessControl:
    """Who may use the bot, who administers it, and persistence of the list.

    Args:
        admin_id: Telegram user ID of the bot admin. The admin is always
            allowed and cannot be removed from the allowlist.
        allowed: initial allowlist members (the admin is added implicitly).
        path: JSON file the allowlist is persisted to. ``None`` keeps the list
            in memory only (used in tests).
    """

    def __init__(
        self,
        admin_id: int,
        allowed: Iterable[int] = (),
        *,
        path: str | Path | None = None,
    ) -> None:
        self._admin_id = admin_id
        self._allowed: set[int] = set(allowed) | {admin_id}
        self._path = Path(path) if path is not None else None

    # ------------------------------------------------------------------
    # construction
    # ------------------------------------------------------------------

    @classmethod
    def load(
        cls,
        *,
        path: str | Path,
        admin_id: int,
        seed_allowed: Iterable[int] = (),
    ) -> AccessControl:
        """Load the allowlist from ``path``, seeding it on first start.

        When the file exists it is authoritative for the non-admin entries
        (the environment only seeds the initial list); when it is missing the
        ``seed_allowed`` IDs become the initial list. The admin is always a
        member. A corrupt file is logged and reseeded instead of crashing the
        bot.
        """
        file_path = Path(path)
        allowed: set[int] = set()
        seeded = False

        data = _read_json(file_path)
        if data is not None:
            entries = data.get("allowed", [])
            if isinstance(entries, list):
                for entry in entries:
                    try:
                        allowed.add(int(entry))
                    except (TypeError, ValueError):
                        logger.warning("Ignoring bad allowlist entry %r in %s", entry, file_path)
            else:
                logger.warning("Ignoring bad allowlist %r in %s", entries, file_path)
        else:
            seeded = True
            allowed = set(seed_allowed)

        access = cls(admin_id, allowed, path=file_path)
        access._persist()
        if seeded:
            logger.info("Seeded allowlist at %s with %d user(s)", file_path, len(access._allowed))
        return access

    # ------------------------------------------------------------------
    # queries
    # ------------------------------------------------------------------

    @property
    def admin_id(self) -> int:
        return self._admin_id

    @property
    def allowed_ids(self) -> frozenset[int]:
        """All users allowed to use the bot (including the admin)."""
        return frozenset(self._allowed)

    def is_admin(self, user_id: int) -> bool:
        """Return whether ``user_id`` is the bot admin."""
        return user_id == self._admin_id

    def is_allowed(self, user_id: int) -> bool:
        """Return whether ``user_id`` may use the bot."""
        return user_id in self._allowed

    # ------------------------------------------------------------------
    # mutations (admin-driven)
    # ------------------------------------------------------------------

    def add(self, user_id: int) -> bool:
        """Add ``user_id`` to the allowlist.

        Returns:
            True when the user was newly added, False when already allowed.
        """
        if user_id in self._allowed:
            return False
        self._allowed.add(user_id)
        self._persist()
        logger.info("User %s added to the allowlist", user_id)
        return True

    def remove(self, user_id: int) -> bool:
        """Remove ``user_id`` from the allowlist.

        The admin can never be removed.

        Returns:
            True when the user was removed, False when they were not on the
            list or are the admin.
        """
        if user_id == self._admin_id or user_id not in self._allowed:
            return False
        self._allowed.discard(user_id)
        self._persist()
        logger.info("User %s removed from the allowlist", user_id)
        return True

    # ------------------------------------------------------------------
    # persistence
    # ------------------------------------------------------------------

    def _persist(self) -> None:
        """Write the allowlist to disk (atomic replace). Best effort.

        A failed write is logged loudly: the change stays active in memory but
        will not survive a restart.
        """
        if self._path is None:
            return
        payload = {
            "admin_id": self._admin_id,
            "allowed": sorted(self._allowed),
        }
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            logger.exception("Could not persist the allowlist to %s", self._path)


def _read_json(path: Path) -> dict | None:
    """Read a JSON object from ``path``; ``None`` when missing or unreadable."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        logger.exception("Could not read the allowlist at %s", path)
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.exception("The allowlist at %s is not valid JSON — reseeding it", path)
        return None
    if not isinstance(data, dict):
        logger.warning("The allowlist at %s is not a JSON object — reseeding it", path)
        return None
    return data
