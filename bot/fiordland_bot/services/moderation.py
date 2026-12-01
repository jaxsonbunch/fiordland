"""Carries out moderation actions and records them as cases."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import timedelta

import discord

from ..cards import mod as cards
from ..text import clip, format_duration
from .cases import Case, CaseStore, parse_escalation, rule_for

log = logging.getLogger(__name__)

MAX_TIMEOUT = timedelta(days=28)

# Which log event a case is filed under.
LOG_EVENT = {"ban": "member_ban", "tempban": "member_ban", "softban": "member_ban", "unban": "member_unban", "kick": "member_kick", "timeout": "member_timeout", "untimeout": "member_timeout"}


class ModerationError(Exception):
    """A failure with a message that is safe to show to the moderator."""


@dataclass
class ActionResult:
    case: Case
    dm_sent: bool | None = None
    escalation: Case | None = None


def _audit_reason(moderator: discord.abc.User, reason: str | None) -> str:
    return clip(f"{moderator}: {reason or 'No reason given'}", 500)


class ModerationService:
    def __init__(self, bot) -> None:
        self.bot = bot
        self.cases: CaseStore = bot.cases

    # Entry point ------------------------------------------------------------

    async def act(
        self,
        guild: discord.Guild,
        action: str,
        target: discord.Member | discord.User | discord.Object,
        moderator: discord.abc.User,
        reason: str | None = None,
        *,
        duration: timedelta | None = None,
        delete_days: int | None = None,
        notify: bool = True,
        source: str = "bot",
    ) -> ActionResult:
        settings = self.bot.settings.guild(guild.id)
        reason = (reason or "").strip() or None
        if settings["mod.require_reason"] and reason is None and source == "bot" and action not in ("untimeout", "unban"):
            raise ModerationError("This server requires a reason for every action.")
        if delete_days is None:
            delete_days = settings["mod.delete_days"]

        expires_at: int | None = None
        if action == "timeout":
            duration = duration or timedelta(seconds=settings["mod.default_timeout"])
            if duration > MAX_TIMEOUT:
                raise ModerationError("Discord limits a timeout to 28 days.")
            expires_at = int(time.time() + duration.total_seconds())
        elif action == "tempban":
            if duration is None:
                raise ModerationError("A temporary ban needs a length.")
            expires_at = int(time.time() + duration.total_seconds())

        dm_sent = None
        wants_dm = notify and settings["mod.dm_on_action"] and settings_dm_allowed(self.bot, guild) and action in ("warn", "timeout", "kick", "ban", "tempban", "softban")
        member = target if isinstance(target, discord.Member) else None
        if wants_dm and isinstance(target, (discord.Member, discord.User)) and not target.bot:
            dm_sent = await self._notify(guild, target, action, reason, duration, await self.cases.next_number(guild.id), settings["mod.appeal_text"])

        await self._perform(guild, action, target, moderator, reason, duration, delete_days)

        case = await self.cases.create(guild.id, target.id, moderator.id, action, reason, expires_at=expires_at, source=source)
        await self._lift_earlier(guild, target, action)
        await self._log(guild, case, target)

        escalation = None
        if action == "warn":
            escalation = await self._escalate(guild, target, member)
        return ActionResult(case, dm_sent, escalation)

    # Discord side --------------------------------------------------------------

    async def _perform(self, guild, action, target, moderator, reason, duration, delete_days) -> None:
        why = _audit_reason(moderator, reason)
        try:
            if action == "timeout":
                if not isinstance(target, discord.Member):
                    raise ModerationError("That person is not in the server.")
                await target.timeout(duration, reason=why)
            elif action == "untimeout":
                if not isinstance(target, discord.Member):
                    raise ModerationError("That person is not in the server.")
                await target.timeout(None, reason=why)
            elif action == "kick":
                if not isinstance(target, discord.Member):
                    raise ModerationError("That person is not in the server.")
                await guild.kick(target, reason=why)
            elif action in ("ban", "tempban"):
                await guild.ban(target, reason=why, delete_message_seconds=delete_days * 86400)
            elif action == "softban":
                await guild.ban(target, reason=why, delete_message_seconds=max(delete_days, 1) * 86400)
                await guild.unban(target, reason=why)
            elif action == "unban":
                await guild.unban(target, reason=why)
        except discord.Forbidden:
            raise ModerationError("I do not have permission to do that. Check my role position and permissions.") from None
        except discord.NotFound:
            raise ModerationError("I could not find that person or ban.") from None
        except discord.HTTPException as error:
            raise ModerationError(f"Discord refused the request: {error.text or error.status}") from None

    async def _lift_earlier(self, guild, target, action: str) -> None:
        if action == "unban":
            await self.cases.lift_user(guild.id, target.id, ("ban", "tempban"))
        elif action == "untimeout":
            await self.cases.lift_user(guild.id, target.id, ("timeout",))

    async def _notify(self, guild, target, action, reason, duration, case_number, appeal) -> bool:
        view = cards.notice_card(
            guild.name,
            action,
            reason=reason,
            case_number=case_number,
            duration=format_duration(duration) if duration else None,
            appeal=appeal,
            guild_icon=guild.icon.url if guild.icon else None,
        )
        try:
            await target.send(view=view)
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    # Records ----------------------------------------------------------------------

    async def _log(self, guild, case: Case, target) -> None:
        name = str(target) if isinstance(target, (discord.Member, discord.User)) else f"<@{target.id}>"
        avatar = target.display_avatar.url if isinstance(target, (discord.Member, discord.User)) else None
        moderator = guild.get_member(case.moderator_id)
        view = cards.case_card(case, member=name, member_id=case.user_id, moderator=str(moderator) if moderator else f"<@{case.moderator_id}>", avatar=avatar)
        message = await self.bot.logs.send_now(guild, LOG_EVENT.get(case.action, "case_created"), view)
        if message is not None:
            await self.cases.set_log_message(case.id, message.channel.id, message.id)
            case.log_channel_id, case.log_message_id = message.channel.id, message.id

    async def _escalate(self, guild, target, member) -> Case | None:
        rules = parse_escalation(self.bot.settings.get(guild.id, "mod.escalation"))
        count = await self.cases.active_warnings(guild.id, target.id)
        rule = rule_for(rules, count)
        if rule is None:
            return None
        if rule.action in ("timeout", "kick") and member is None:
            return None
        try:
            result = await self.act(
                guild,
                "tempban" if rule.action == "ban" and rule.duration else rule.action,
                target,
                self.bot.user,
                f"Reached {count} active warnings.",
                duration=rule.duration,
                source="bot",
            )
        except ModerationError:
            log.warning("escalation failed for %s in %s", target.id, guild.id)
            return None
        return result.case

    # Expiry ----------------------------------------------------------------------------

    async def expire_due(self) -> int:
        """Lift temporary bans that ran out and close finished timeouts."""
        lifted = 0
        for case in await self.cases.due():
            guild = self.bot.get_guild(case.guild_id)
            if guild is None:
                continue
            if case.action == "tempban":
                try:
                    await self.act(guild, "unban", discord.Object(id=case.user_id), self.bot.user, f"Temporary ban from case {case.number} ended.", source="bot")
                except ModerationError:
                    pass
            await self.cases.deactivate(guild.id, case.number)
            lifted += 1
        return lifted


def settings_dm_allowed(bot, guild) -> bool:
    return bot.settings.get(guild.id, "general.dm_notices")
