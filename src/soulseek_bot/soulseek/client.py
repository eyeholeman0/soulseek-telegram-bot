"""The Soulseek client contract used by the rest of the application.

Everything above this layer depends only on :class:`SoulseekClient`, never on
a concrete library — tests inject a fake, and a different backend (e.g. an
``slskd`` daemon) can be swapped in without touching handlers or services.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from soulseek_bot.models import Source


@runtime_checkable
class SoulseekClient(Protocol):
    """What the bot needs from a Soulseek connection."""

    @property
    def connected(self) -> bool:
        """Whether the client currently holds a Soulseek server connection."""
        ...

    async def connect(self) -> None:
        """Log in to the Soulseek server.

        Raises:
            SoulseekConnectionError: on network failure or bad credentials.
        """
        ...

    async def disconnect(self) -> None:
        """Log out and release all resources. Must be safe to call twice."""
        ...

    def search(self, query: str, *, timeout: float) -> AsyncIterator[list[Source]]:
        """Search Soulseek and yield results in batches as they arrive.

        Yields zero or more batches of newly found :class:`Source` offers and
        finishes after roughly ``timeout`` seconds. A batch may be empty.

        Raises:
            SoulseekConnectionError: if the connection is lost mid-search.
            SoulseekSearchError: if the search cannot be started.
        """
        ...
