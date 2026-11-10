"""Downloads-directory housekeeping: keeping the shared folder within budget.

The downloads directory is shared back to Soulseek (reciprocity), so finished
files are kept around as long as they fit the configured disk budget and the
oldest ones are removed first once the budget is exceeded.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def prune_downloads(directory: str | Path, max_bytes: int) -> list[Path]:
    """Delete oldest files in ``directory`` until its size fits ``max_bytes``.

    Only regular files directly inside ``directory`` are considered (partial
    downloads in progress are also directly there; files that are still being
    written are the newest, so they are pruned last).

    Returns:
        The paths that were deleted.
    """
    root = Path(directory)
    try:
        files = sorted(
            (p for p in root.iterdir() if p.is_file()),
            key=lambda p: p.stat().st_mtime,
        )
    except OSError as exc:
        logger.warning("Could not list downloads directory %s: %s", root, exc)
        return []

    removed: list[Path] = []
    total = 0
    sizes: dict[Path, int] = {}
    for path in files:
        try:
            sizes[path] = path.stat().st_size
        except OSError:
            continue
        total += sizes[path]

    for path in files:
        if total <= max_bytes:
            break
        try:
            path.unlink()
        except OSError as exc:
            logger.warning("Could not prune %s: %s", path, exc)
            continue
        total -= sizes[path]
        removed.append(path)
        logger.info("Pruned old download %s (%d bytes)", path, sizes[path])

    return removed
