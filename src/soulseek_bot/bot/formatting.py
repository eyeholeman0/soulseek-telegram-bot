"""HTML message formatting for Telegram.

Telegram's HTML parse mode is used everywhere because escaping is a single
``html.escape`` call — no Markdown-v2 backslash soup. Every value that comes
from the outside world (queries, filenames, usernames) must pass through
:func:`esc`.
"""

from __future__ import annotations

import html

from soulseek_bot.models import DownloadProgress, DownloadState, FileMatch, Page, SearchSession

_SIZE_UNITS = ("B", "KB", "MB", "GB", "TB")

DENIED_TEXT = "🚫 This bot is private. Ask its owner to add you to the allowlist."
"""Shown to users who are not on the allowlist, on every entry point."""


def esc(text: str) -> str:
    """Escape ``text`` for Telegram HTML parse mode."""
    return html.escape(text, quote=False)


def human_size(num_bytes: int) -> str:
    """Format a byte count the way humans read it: ``238.4 MB``."""
    size = float(max(num_bytes, 0))
    for unit in _SIZE_UNITS:
        if size < 1024 or unit == _SIZE_UNITS[-1]:
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} {_SIZE_UNITS[-1]}"  # pragma: no cover - unreachable


def human_duration(seconds: int | None) -> str:
    """Format seconds as ``m:ss`` or ``h:mm:ss``; ``"?:??"`` when unknown."""
    if seconds is None or seconds < 0:
        return "?:??"
    total = int(seconds)
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def human_queue(queue_length: int | None) -> str:
    """Format a peer's upload queue length for display."""
    if queue_length is None:
        return "queue unknown"
    if queue_length == 0:
        return "queue empty"
    return f"queue {queue_length}"


def truncate_middle(text: str, max_len: int) -> str:
    """Shorten ``text`` to ``max_len`` chars, keeping start and end.

    Filenames differ mostly at the end (the extension), so eliding the middle
    keeps buttons recognizable: ``Very Long Album Na…e (Remaster).flac``.
    """
    if max_len < 1:
        raise ValueError("max_len must be >= 1")
    if len(text) <= max_len:
        return text
    if max_len == 1:
        return "…"
    keep_left = (max_len - 1) // 2
    keep_right = max_len - 1 - keep_left
    return f"{text[:keep_left]}…{text[-keep_right:]}"


def format_searching(query: str, found: int) -> str:
    """The status message shown while a search is running."""
    return (
        f"🔍 <b>Searching</b> Soulseek for: <i>{esc(query)}</i>\n"
        f"⏳ Receiving results… <b>{found}</b> unique file(s) so far.\n"
        f"<i>This message updates automatically.</i>"
    )


def format_no_results(query: str) -> str:
    """Shown when a search completes without any matches."""
    return (
        f"😕 <b>No results</b> for: <i>{esc(query)}</i>\n\n"
        f"Try fewer or different keywords — e.g. drop the format "
        f"(<code>flac</code>, <code>320</code>) or use the artist name only."
    )


def format_search_failed(query: str, reason: str | None = None) -> str:
    """Shown when a search could not be completed."""
    detail = f"\n<blockquote>{esc(reason)}</blockquote>" if reason else ""
    return (
        f"⚠️ <b>Search failed</b> for: <i>{esc(query)}</i>{detail}\n\nPlease try again in a moment."
    )


def format_results_page(session: SearchSession, page: Page) -> str:
    """The paginated results message with a numbered list of matches."""
    header = (
        f"🔍 <b>Results</b> for: <i>{esc(session.query)}</i>\n"
        f"<b>{page.total_items}</b> unique file(s) • "
        f"showing <b>{page.first_number}–{page.last_number}</b> • "
        f"page {page.page_index + 1}/{page.total_pages}"
    )
    lines = [header, ""]
    for global_index, match in page.items:
        lines.append(format_match_summary(global_index + 1, match))
    return "\n".join(lines)


def format_match_summary(number: int, match: FileMatch) -> str:
    """A compact two-line summary of one match, as rendered in the results list."""
    users = match.user_count
    user_word = "user" if users == 1 else "users"
    parts = [human_size(match.size)]
    if match.bitrate:
        parts.append(f"{match.bitrate} kbps")
    parts.append(f"{users} {user_word}")
    return f"<b>{number}.</b> {esc(match.name)}\n    {esc(' • '.join(parts))}"


def format_match_detail(match: FileMatch) -> str:
    """A detailed card for a single match (shown after tapping a result)."""
    best = match.best_source
    lines = [f"📄 <b>{esc(match.name)}</b>", ""]
    lines.append(f"<b>Size:</b> {human_size(match.size)}")

    details: list[str] = []
    if match.extension:
        details.append(match.extension.upper())
    if match.bitrate:
        details.append(f"{match.bitrate} kbps")
    if match.duration is not None:
        details.append(human_duration(match.duration))
    if details:
        lines.append(f"<b>Format:</b> {esc(' • '.join(details))}")

    user_word = "user" if match.user_count == 1 else "users"
    lines.append(f"<b>Sources:</b> {match.user_count} {user_word}")
    lines.append(f"<b>Best source:</b> {esc(best.user)} ({human_queue(best.queue_length)})")

    if match.path:
        lines.append(f"<b>Path:</b> <code>{esc(match.path)}</code>")

    if match.user_count > 1:
        others = [s.user for s in match.sources if s.user != best.user]
        shown = ", ".join(esc(u) for u in others[:4])
        if len(others) > 4:
            shown += f", +{len(others) - 4} more"
        lines.append(f"<b>Also on:</b> {shown}")

    return "\n".join(lines)


def _progress_bar(fraction: float | None, width: int = 12) -> str:
    """A compact ``▓▓▓▓░░░░`` progress bar; ``"░" * width`` when unknown."""
    filled = round(width * fraction) if fraction is not None else 0
    return "▓" * filled + "░" * (width - filled)


def format_download_queued(name: str, user: str, size: int) -> str:
    """Shown the moment the download button is tapped."""
    return (
        f"⬇️ <b>Download queued</b>\n"
        f"📄 {esc(name)} ({human_size(size)})\n"
        f"👤 <code>{esc(user)}</code>\n\n"
        f"<i>This message updates automatically.</i>"
    )


def format_download_progress(
    name: str,
    progress: DownloadProgress,
    *,
    expected_size: int = 0,
) -> str:
    """Live status while the file is being fetched from the peer."""
    total = progress.total_bytes or expected_size
    head = f"⬇️ <b>Downloading</b> {esc(name)}\n👤 <code>{esc(progress.user)}</code>\n"

    if progress.state is DownloadState.TRANSFERRING:
        fraction = (
            progress.fraction
            if progress.total_bytes
            else (min(progress.bytes_transferred / expected_size, 1.0) if expected_size else None)
        )
        lines = [head, f"{_progress_bar(fraction)} <b>{int((fraction or 0) * 100)}%</b>"]
        detail = human_size(progress.bytes_transferred)
        if total:
            detail += f" / {human_size(total)}"
        if progress.speed_bps:
            detail += f" • {human_size(int(progress.speed_bps))}/s"
        lines.append(detail)
        return "\n".join(lines)

    # still waiting on the remote user
    queue = (
        f"position <b>{progress.place_in_queue}</b>"
        if progress.place_in_queue
        else "waiting for a free slot"
    )
    return f"{head}\n⏳ Queued at the remote user — {queue}."


def format_download_sending(name: str) -> str:
    """Shown between "file on disk" and "file in Telegram"."""
    return f"✅ <b>Download complete</b> {esc(name)}\n📤 Sending you the file…"


def format_download_complete(name: str) -> str:
    """Shown after the document has been handed to Telegram."""
    return f"✅ <b>Done</b> {esc(name)} was sent as a document."


def format_download_failed(name: str, reason: str | None = None) -> str:
    """Shown when the download or the Telegram upload failed."""
    detail = f"\n<blockquote>{esc(reason)}</blockquote>" if reason else ""
    return f"❌ <b>Download failed</b> {esc(name)}{detail}\n\nPlease try again in a moment."
