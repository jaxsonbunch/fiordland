"""Text for the config panel: how values are shown and what needs attention."""

from __future__ import annotations

import discord

from ..schema import MODULES
from ..settings import Kind, Setting, SettingsStore, module_settings
from ..text import clip, format_duration


def _channel(guild: discord.Guild, channel_id: int | None) -> str:
    if not channel_id:
        return "Not set"
    return f"<#{channel_id}>" if guild.get_channel(channel_id) else f"Missing channel `{channel_id}`"


def _role(guild: discord.Guild, role_id: int | None) -> str:
    if not role_id:
        return "Not set"
    return f"<@&{role_id}>" if guild.get_role(role_id) else f"Missing role `{role_id}`"


def value_text(setting: Setting, value, guild: discord.Guild) -> str:
    kind = setting.kind
    if kind is Kind.BOOL:
        return "On" if value else "Off"
    if kind in (Kind.CHANNEL, Kind.CATEGORY):
        return _channel(guild, value)
    if kind is Kind.ROLE:
        return _role(guild, value)
    if kind is Kind.CHANNELS:
        return ", ".join(_channel(guild, c) for c in value[:8]) + (f" and {len(value) - 8} more" if len(value) > 8 else "") if value else "None"
    if kind is Kind.ROLES:
        return ", ".join(_role(guild, r) for r in value[:8]) + (f" and {len(value) - 8} more" if len(value) > 8 else "") if value else "None"
    if kind is Kind.DURATION:
        return format_duration(value)
    if kind is Kind.EVENTS:
        return f"{len(value)} enabled"
    if kind is Kind.JSON:
        return f"{len(value)} configured" if isinstance(value, list) else "Custom"
    if kind in (Kind.TEXT, Kind.LONGTEXT):
        return f"`{clip(value.replace(chr(10), ' / '), 80)}`" if value else "Empty"
    return str(value)


def short_value(setting: Setting, value, guild: discord.Guild) -> str:
    """Plain text of a value for select descriptions, which cannot render mentions."""
    kind = setting.kind
    if kind in (Kind.CHANNEL, Kind.CATEGORY):
        channel = guild.get_channel(value) if value else None
        return f"#{channel.name}" if channel else "Not set"
    if kind is Kind.ROLE:
        role = guild.get_role(value) if value else None
        return f"@{role.name}" if role else "Not set"
    if kind is Kind.CHANNELS:
        names = [f"#{guild.get_channel(c).name}" for c in value if guild.get_channel(c)]
        return ", ".join(names) if names else "None"
    if kind is Kind.ROLES:
        names = [f"@{guild.get_role(r).name}" for r in value if guild.get_role(r)]
        return ", ".join(names) if names else "None"
    text = value_text(setting, value, guild).strip("`")
    return text


STATUS_KEYS = {
    "automod": "automod.enabled",
    "welcome": "welcome.enabled",
    "tickets": "tickets.enabled",
    "starboard": "starboard.enabled",
    "suggestions": "suggestions.enabled",
    "github": "releases.enabled",
    "economy": "economy.enabled",
}


def module_status(store: SettingsStore, guild_id: int, module: str) -> str | None:
    """On or Off for modules that have a master switch."""
    key = STATUS_KEYS.get(module)
    if key is None:
        return None
    return "On" if store.get(guild_id, key) else "Off"


def diagnose(bot, guild: discord.Guild, module: str) -> list[str]:
    """Things that stop a module from working, found by looking at the settings and permissions."""
    s = bot.settings.guild(guild.id)
    me = guild.me
    out: list[str] = []

    def can_post(channel_id: int | None, label: str) -> None:
        channel = guild.get_channel(channel_id) if channel_id else None
        if channel is None:
            return
        perms = channel.permissions_for(me)
        if not (perms.view_channel and perms.send_messages):
            out.append(f"I cannot send messages in {channel.mention}, the {label}.")

    if module == "logging":
        keys = ["log.channel.default"] + [f"log.channel.{c}" for c in ("moderation", "message", "member", "server", "voice", "ticket", "automod")]
        configured = [s[k] for k in keys if s[k]]
        if not configured:
            out.append("No log channel is set, so nothing is logged.")
        for k in keys:
            can_post(s[k], "log channel")
        if not guild.me.guild_permissions.view_audit_log:
            out.append("I cannot view the audit log, so I cannot say who made a change or catch bans done by hand.")
    elif module == "moderation":
        if not (s["log.channel.moderation"] or s["log.channel.default"]):
            out.append("No moderation log channel is set, so cases are not posted anywhere.")
        perms = me.guild_permissions
        missing = [name for name, ok in (("Ban Members", perms.ban_members), ("Kick Members", perms.kick_members), ("Moderate Members", perms.moderate_members)) if not ok]
        if missing:
            out.append("I am missing: " + ", ".join(missing) + ".")
        can_post(s["mod.report_channel"], "report channel")
    elif module == "automod":
        if s["automod.enabled"] and not me.guild_permissions.manage_messages:
            out.append("Automod is on but I do not have Manage Messages.")
        if s["automod.action"] == "timeout" and not me.guild_permissions.moderate_members:
            out.append("The action is timeout but I do not have Moderate Members.")
    elif module == "welcome":
        if s["welcome.enabled"] and not s["welcome.channel"]:
            out.append("Welcome messages are on but no channel is set.")
        can_post(s["welcome.channel"], "welcome channel")
        if s["verify.enabled"] and not s["verify.role"]:
            out.append("Verification is on but no verified role is set.")
        for role_id in s["welcome.autoroles"] + ([s["verify.role"]] if s["verify.role"] else []):
            role = guild.get_role(role_id)
            if role and role >= me.top_role:
                out.append(f"I cannot give {role.mention} because it is above my highest role.")
    elif module == "tickets":
        if s["tickets.enabled"]:
            if not s["tickets.category"]:
                out.append("Tickets are on but no category is set.")
            if not s["tickets.staff_roles"]:
                out.append("No ticket staff role is set, so only administrators can see tickets.")
            if not me.guild_permissions.manage_channels:
                out.append("I need Manage Channels to create tickets.")
            if not (s["log.channel.ticket"] or s["log.channel.default"]):
                out.append("No ticket log channel is set, so transcripts are not kept.")
    elif module == "starboard":
        if s["starboard.enabled"] and not s["starboard.channel"]:
            out.append("The starboard is on but no channel is set.")
        can_post(s["starboard.channel"], "starboard channel")
    elif module == "suggestions":
        if s["suggestions.enabled"] and not s["suggestions.channel"]:
            out.append("Suggestions are on but no channel is set.")
        can_post(s["suggestions.channel"], "suggestions channel")
    elif module == "github":
        can_post(s["releases.channel"], "release channel")
    return out


def overview_lines(bot, guild: discord.Guild) -> str:
    lines = []
    for key, (title, blurb, _icon) in MODULES.items():
        status = module_status(bot.settings, guild.id, key)
        warnings = len(diagnose(bot, guild, key))
        tags = []
        if status:
            tags.append(status)
        if warnings:
            tags.append(f"{warnings} to fix")
        suffix = f"   `{', '.join(tags)}`" if tags else ""
        lines.append(f"**{title}**{suffix}\n-# {blurb}")
    return "\n\n".join(lines)
