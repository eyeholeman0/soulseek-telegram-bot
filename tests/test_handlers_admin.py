"""Tests for the /admin command suite (allowlist management)."""

from __future__ import annotations

from soulseek_bot.bot.handlers.admin import ADMIN_ONLY_TEXT, USAGE_TEXT, AdminHandlers
from soulseek_bot.services.access import AccessControl
from tests.fakes import FakeBot, FakeMessage, FakeUpdate


def admin_update(text: str, user_id: int = 1) -> tuple[FakeUpdate, FakeMessage]:
    message = FakeMessage(text=text)
    return FakeUpdate(message=message, user_id=user_id), message


class TestGating:
    async def test_panel_lists_access_and_usage(self, context, access):
        update, message = admin_update("/admin")

        await AdminHandlers(access).on_admin(update, context)

        assert "Admin:" in message.last_reply_text
        assert "1" in message.last_reply_text
        assert "/admin allow" in message.last_reply_text

    async def test_non_admin_is_refused(self, context):
        handlers = AdminHandlers(AccessControl(admin_id=999, allowed={999, 1}))

        update, message = admin_update("/admin", user_id=1)
        await handlers.on_admin(update, context)

        assert message.last_reply_text == ADMIN_ONLY_TEXT

    async def test_disallowed_user_gets_denied_text(self, context):
        handlers = AdminHandlers(AccessControl(admin_id=999, allowed={999}))

        update, message = admin_update("/admin", user_id=1)
        await handlers.on_admin(update, context)

        assert "private" in message.last_reply_text

    async def test_missing_message_is_tolerated(self, context, access):
        await AdminHandlers(access).on_admin(FakeUpdate(message=None), context)


class TestAllowDisallow:
    async def test_allow_adds_user(self, context, access):
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin allow 42")
        await handlers.on_admin(update, context)

        assert "42" in message.last_reply_text
        assert access.is_allowed(42)

    async def test_allow_accepts_at_username(self, context, access):
        context.bot = FakeBot({"@someuser": 777})
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin allow @someuser")
        await handlers.on_admin(update, context)

        assert "777" in message.last_reply_text
        assert access.is_allowed(777)

    async def test_allow_reports_unresolvable_username(self, context, access):
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin allow @ghost")
        await handlers.on_admin(update, context)

        assert "Could not resolve" in message.last_reply_text
        assert access.allowed_ids == frozenset({1})

    async def test_allow_without_argument_shows_usage(self, context, access):
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin allow")
        await handlers.on_admin(update, context)

        assert USAGE_TEXT in message.last_reply_text
        assert access.allowed_ids == frozenset({1})

    async def test_allow_rejects_garbage_target(self, context, access):
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin allow not-a-user")
        await handlers.on_admin(update, context)

        assert "not a user ID" in message.last_reply_text

    async def test_allow_twice_reports_already_allowed(self, context, access):
        handlers = AdminHandlers(access)
        update, _ = admin_update("/admin allow 42")
        await handlers.on_admin(update, context)

        update, message = admin_update("/admin allow 42")
        await handlers.on_admin(update, context)

        assert "already allowed" in message.last_reply_text

    async def test_disallow_removes_user(self, context, access):
        access.add(42)
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin disallow 42")
        await handlers.on_admin(update, context)

        assert "42" in message.last_reply_text
        assert not access.is_allowed(42)

    async def test_disallow_refuses_admin(self, context, access):
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin disallow 1")
        await handlers.on_admin(update, context)

        assert "cannot be removed" in message.last_reply_text
        assert access.is_allowed(1)

    async def test_disallow_unknown_user_reports(self, context, access):
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin disallow 42")
        await handlers.on_admin(update, context)

        assert "not on the allowlist" in message.last_reply_text


class TestListAndRouting:
    async def test_list_shows_members(self, context, access):
        access.add(42)
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin list")
        await handlers.on_admin(update, context)

        assert "Admin:" in message.last_reply_text
        assert "42" in message.last_reply_text

    async def test_unknown_subcommand_shows_usage(self, context, access):
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin frobnicate")
        await handlers.on_admin(update, context)

        assert "Unknown admin command" in message.last_reply_text
        assert USAGE_TEXT in message.last_reply_text

    async def test_username_suffix_on_command_is_ignored(self, context, access):
        handlers = AdminHandlers(access)

        update, message = admin_update("/admin@my_bot allow 42")
        await handlers.on_admin(update, context)

        assert "42" in message.last_reply_text
        assert access.is_allowed(42)
