"""Permission checks shared by the commands."""

from __future__ import annotations

import discord
from discord import app_commands


class NotAllowed(app_commands.CheckFailure):
    """Raised with a message that is safe to show to the member."""


def _role_ids(member: discord.abc.User) -> set[int]:
    return {role.id for role in getattr(member, "roles", [])}


def is_admin(bot, member: discord.Member) -> bool:
    perms = member.guild_permissions
    if perms.administrator or perms.manage_guild:
        return True
    configured = set(bot.settings.get(member.guild.id, "general.admin_roles"))
    return bool(configured & _role_ids(member))


def is_staff(bot, member: discord.Member) -> bool:
    if is_admin(bot, member):
        return True
    perms = member.guild_permissions
    if perms.moderate_members or perms.manage_messages or perms.kick_members or perms.ban_members:
        return True
    configured = set(bot.settings.get(member.guild.id, "general.staff_roles"))
    return bool(configured & _role_ids(member))


def guild_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise NotAllowed("This only works inside a server.")
        return True

    return app_commands.check(predicate)


def admin_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            raise NotAllowed("This only works inside a server.")
        if not is_admin(interaction.client, interaction.user):
            raise NotAllowed("You need Manage Server or an admin role to do that.")
        return True

    return app_commands.check(predicate)


def staff_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            raise NotAllowed("This only works inside a server.")
        if not is_staff(interaction.client, interaction.user):
            raise NotAllowed("Only staff can use that.")
        return True

    return app_commands.check(predicate)


def can_act_on(actor: discord.Member, target: discord.Member | discord.User, bot_member: discord.Member | None = None) -> str | None:
    """Return why actor cannot moderate target, or None when they can."""
    if not isinstance(target, discord.Member):
        return None
    guild = actor.guild
    if target.id == actor.id:
        return "You cannot do that to yourself."
    if target.id == guild.owner_id:
        return "You cannot do that to the server owner."
    if target.bot and bot_member is not None and target.id == bot_member.id:
        return "I will not do that to myself."
    if actor.id != guild.owner_id and target.top_role >= actor.top_role:
        return "That member has a role equal to or higher than yours."
    if bot_member is not None and target.top_role >= bot_member.top_role:
        return "That member has a role equal to or higher than mine."
    return None
