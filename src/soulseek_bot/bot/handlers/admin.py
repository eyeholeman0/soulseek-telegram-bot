"""Admin-only commands: the allowlist today, more control/observability later.

Everything admin-facing lives behind a single ``/admin`` command with a small
subcommand table. Future admin features (statistics, service control, …) are
one table entry plus one ``_cmd_*`` method — no new wiring needed.
"""

from __future__ import annotations

import logging
from typing import Any

from telegram import Update
from telegram.ext import ContextTypes

from soulseek_bot.bot.formatting import DENIED_TEXT, esc
from soulseek_bot.bot.utils import safe_reply
from soulseek_bot.services.access import AccessControl

logger = logging.getLogger(__name__)

ADMIN_ONLY_TEXT = "🚫 This command is for the bot admin."

USAGE_TEXT = """\
🛠 <b>Admin commands</b>

/admin — this panel
/admin list — show the allowlist
/admin allow &lt;id|@username&gt; — grant access
/admin disallow &lt;id|@username&gt; — revoke access"""


class AdminHandlers:
    """Routes ``/admin`` subcommands; holds the :class:`AccessControl` to manage."""

    def __init__(self, access: AccessControl) -> None:
        self._access = access
        # Subcommand table: new admin features plug in here (e.g. "stats").
        self._subcommands = {
            "allow": self._cmd_allow,
            "disallow": self._cmd_disallow,
            "list": self._cmd_list,
        }

    # ------------------------------------------------------------------
    # routing
    # ------------------------------------------------------------------

    async def on_admin(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Dispatch ``/admin [subcommand [args…]]``."""
        message = update.effective_message
        user = update.effective_user
        if message is None or user is None:
            return
        if not self._access.is_allowed(user.id):
            logger.info("Rejected /admin from user %s (not in allowlist)", user.id)
            await safe_reply(message, DENIED_TEXT)
            return
        if not self._access.is_admin(user.id):
            logger.warning("Rejected /admin from user %s (not the admin)", user.id)
            await safe_reply(message, ADMIN_ONLY_TEXT)
            return

        args = (message.text or "").split()[1:]  # drop "/admin" (and any @botname)
        if not args:
            await self._cmd_panel(message, context, args)
            return

        subcommand = args[0].lower()
        handler = self._subcommands.get(subcommand)
        if handler is None:
            await safe_reply(
                message,
                f"🤷 Unknown admin command: <code>{esc(args[0])}</code>\n\n{USAGE_TEXT}",
            )
            return
        await handler(message, context, args[1:])

    # ------------------------------------------------------------------
    # subcommands
    # ------------------------------------------------------------------

    async def _cmd_panel(
        self, message: Any, context: ContextTypes.DEFAULT_TYPE, args: list[str]
    ) -> None:
        await safe_reply(message, f"{self._render_allowlist()}\n\n{USAGE_TEXT}")

    async def _cmd_list(
        self, message: Any, context: ContextTypes.DEFAULT_TYPE, args: list[str]
    ) -> None:
        await safe_reply(message, self._render_allowlist())

    async def _cmd_allow(
        self, message: Any, context: ContextTypes.DEFAULT_TYPE, args: list[str]
    ) -> None:
        user_id = await self._resolve_target(message, context, args)
        if user_id is None:
            return
        if self._access.add(user_id):
            await safe_reply(message, f"✅ <code>{user_id}</code> can now use the bot.")
        else:
            await safe_reply(message, f"ℹ️ <code>{user_id}</code> is already allowed.")

    async def _cmd_disallow(
        self, message: Any, context: ContextTypes.DEFAULT_TYPE, args: list[str]
    ) -> None:
        user_id = await self._resolve_target(message, context, args)
        if user_id is None:
            return
        if self._access.is_admin(user_id):
            await safe_reply(message, "🚫 The admin cannot be removed from the allowlist.")
            return
        if self._access.remove(user_id):
            await safe_reply(message, f"✅ <code>{user_id}</code> can no longer use the bot.")
        else:
            await safe_reply(message, f"ℹ️ <code>{user_id}</code> is not on the allowlist.")

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def _render_allowlist(self) -> str:
        admin_id = self._access.admin_id
        lines = ["🛠 <b>Bot access</b>", "", f"<b>Admin:</b> <code>{admin_id}</code>", ""]
        others = sorted(uid for uid in self._access.allowed_ids if uid != admin_id)
        if not others:
            lines.append("<b>Allowed users:</b> just the admin.")
        else:
            lines.append(f"<b>Allowed users:</b> {len(others) + 1} total")
            lines.append(f"• <code>{admin_id}</code> (admin)")
            lines.extend(f"• <code>{uid}</code>" for uid in others)
        return "\n".join(lines)

    async def _resolve_target(
        self, message: Any, context: ContextTypes.DEFAULT_TYPE, args: list[str]
    ) -> int | None:
        """Turn ``args[0]`` (numeric ID or @username) into a user ID.

        Replies with a usage hint and returns ``None`` when the argument is
        missing or cannot be resolved.
        """
        if not args:
            await safe_reply(message, f"❓ Missing user. Usage: see /admin\n\n{USAGE_TEXT}")
            return None
        raw = args[0]
        if raw.lstrip("-").isdigit():
            return int(raw)
        if raw.startswith("@"):
            bot = getattr(context, "bot", None)
            if bot is not None:
                try:
                    chat = await bot.get_chat(raw)
                except Exception:
                    logger.info("Could not resolve %s to a user id", raw, exc_info=True)
                else:
                    return int(chat.id)
            await safe_reply(
                message,
                f"❓ Could not resolve <code>{esc(raw)}</code> — use the numeric user ID "
                f"(ask the person to message @userinfobot).",
            )
            return None
        await safe_reply(message, f"❓ <code>{esc(raw)}</code> is not a user ID or @username.")
        return None
