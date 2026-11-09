"""Search orchestration: creating sessions, collecting results, paging."""

from __future__ import annotations

from collections.abc import Iterable

from soulseek_bot.exceptions import SearchNotFoundError
from soulseek_bot.models import (
    FileMatch,
    Page,
    SearchSession,
    Source,
    new_session_token,
    paginate,
)


class SearchService:
    """Coordinates search sessions on top of a :class:`SessionStore`."""

    def __init__(
        self,
        store,
        *,
        results_per_page: int = 5,
        max_results: int = 200,
    ) -> None:
        if results_per_page < 1:
            raise ValueError("results_per_page must be >= 1")
        if max_results < 1:
            raise ValueError("max_results must be >= 1")
        self._store = store
        self._results_per_page = results_per_page
        self._max_results = max_results

    def create_session(self, query: str, owner_id: int) -> SearchSession:
        """Start a new session for ``query`` owned by ``owner_id``."""
        session = SearchSession(
            token=new_session_token(),
            query=query,
            owner_id=owner_id,
            max_results=self._max_results,
        )
        self._store.add(session)
        return session

    def get_session(self, token: str) -> SearchSession:
        """Return the session for ``token``.

        Raises:
            SearchNotFoundError: if the token is unknown or has expired.
        """
        return self._store.get(token)

    def add_sources(self, token: str, sources: Iterable[Source]) -> SearchSession:
        """Append search results to the session and return it."""
        session = self._store.get(token)
        session.add_sources(sources)
        return session

    def get_page(self, token: str, page_index: int) -> tuple[SearchSession, Page]:
        """Return the session and the (clamped) requested page of matches."""
        session = self._store.get(token)
        return session, paginate(session.matches, page_index, self._results_per_page)

    def get_match(self, token: str, index: int) -> tuple[SearchSession, FileMatch]:
        """Return the session and the match at global ``index``.

        Raises:
            SearchNotFoundError: if the token is unknown or ``index`` is out of
                range (results changed since the user tapped the button).
        """
        session = self._store.get(token)
        try:
            return session, session.matches[index]
        except IndexError:
            raise SearchNotFoundError(
                f"Result {index} no longer exists for search {token!r}."
            ) from None

    def close_session(self, token: str) -> None:
        """Discard a session (used when the user closes the results view)."""
        self._store.remove(token)
