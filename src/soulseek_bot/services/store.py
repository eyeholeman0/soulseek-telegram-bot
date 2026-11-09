"""Bounded in-memory storage for search sessions.

Sessions are cheap to recreate, so when the store is full the least recently
used one is evicted. This keeps memory flat no matter how many searches run.
"""

from __future__ import annotations

from collections import OrderedDict

from soulseek_bot.exceptions import SearchNotFoundError
from soulseek_bot.models import SearchSession


class SessionStore:
    """An LRU-ish mapping of session token to :class:`SearchSession`."""

    def __init__(self, max_sessions: int = 500) -> None:
        if max_sessions < 1:
            raise ValueError("max_sessions must be >= 1")
        self._max_sessions = max_sessions
        self._sessions: OrderedDict[str, SearchSession] = OrderedDict()

    def __len__(self) -> int:
        return len(self._sessions)

    def __contains__(self, token: object) -> bool:
        return token in self._sessions

    def add(self, session: SearchSession) -> None:
        """Store ``session``, evicting the oldest ones if the store is full."""
        self._sessions[session.token] = session
        self._sessions.move_to_end(session.token)
        while len(self._sessions) > self._max_sessions:
            self._sessions.popitem(last=False)

    def get(self, token: str) -> SearchSession:
        """Return the session for ``token``.

        Raises:
            SearchNotFoundError: if the token is unknown or was evicted.
        """
        try:
            session = self._sessions[token]
        except KeyError:
            raise SearchNotFoundError(f"No active search session for token {token!r}.") from None
        self._sessions.move_to_end(token)  # mark as recently used
        return session

    def remove(self, token: str) -> None:
        """Drop a session; unknown tokens are ignored."""
        self._sessions.pop(token, None)
