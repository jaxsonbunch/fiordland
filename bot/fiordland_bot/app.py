"""The bot: startup, shared services and error handling."""

from __future__ import annotations

import json
import logging
import os

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from . import schema  # noqa: F401  registers the settings
from .checks import NotAllowed
from .db import Database
from .emoji import emojis
from .respond import NO_MENTIONS, send
from .services.cases import CaseStore
from .services.logs import LogService
from .services.moderation import ModerationService
from .settings import SettingsStore
from .state import CRED_FILE, DB_FILE
from .ui import kit
from .ui.persistent import ActionButton, ActionSelect

log = logging.getLogger("fiordland")

EXTENSIONS = (
    "fiordland_bot.cogs.distro",
    "fiordland_bot.cogs.config",
    "fiordland_bot.cogs.logging",
    "fiordland_bot.cogs.moderation",
    "fiordland_bot.cogs.automod",
    "fiordland_bot.cogs.tickets",
    "fiordland_bot.cogs.welcome",
    "fiordland_bot.cogs.utility",
    "fiordland_bot.cogs.economy",
    "fiordland_bot.cogs.embeds",
    "fiordland_bot.cogs.community",
    "fiordland_bot.cogs.sticky",
)


def make_intents() -> discord.Intents:
    intents = discord.Intents.default()
    intents.members = True  # joins, leaves, role changes, welcome and verification
    intents.message_content = True  # automod, message logs, issue links
    return intents


class FiordlandBot(commands.Bot):
    def __init__(self, *, db_path: str | os.PathLike | None = None) -> None:
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=make_intents(),
            allowed_mentions=NO_MENTIONS,
            help_command=None,
            max_messages=5000,
        )
        self.db = Database(db_path or DB_FILE)
        self.settings = SettingsStore(self.db)
        self.cases = CaseStore(self.db)
        self.logs = LogService(self)
        self.moderation = ModerationService(self)
        self.http_session: aiohttp.ClientSession | None = None
        self.tree.error(self.on_tree_error)

    # Lifecycle ---------------------------------------------------------------------

    async def setup_hook(self) -> None:
        await self.db.open()
        await self.settings.load()
        self.http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), headers={"User-Agent": "fiordland-bot"})
        await self.sync_emoji()
        self.add_dynamic_items(ActionButton, ActionSelect)
        for extension in EXTENSIONS:
            await self.load_extension(extension)
        await self.tree.sync()

    async def close(self) -> None:
        if self.http_session:
            await self.http_session.close()
        await self.db.close()
        await super().close()

    async def sync_emoji(self) -> None:
        raw = await self.db.scalar("SELECT value FROM kv WHERE key = 'emoji'", default="{}")
        state: dict[str, str] = json.loads(raw)
        await emojis.sync(self, state)
        await self.db.execute("INSERT INTO kv (key, value) VALUES ('emoji', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (json.dumps(state),))

    # Helpers -------------------------------------------------------------------------

    async def fetch_json(self, url: str, **kwargs):
        assert self.http_session is not None
        async with self.http_session.get(url, **kwargs) as response:
            response.raise_for_status()
            return await response.json()

    # Errors ----------------------------------------------------------------------------

    async def on_tree_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if isinstance(error, NotAllowed):
            message = str(error)
        elif isinstance(error, app_commands.CommandOnCooldown):
            message = f"Slow down. Try again in {error.retry_after:.0f} seconds."
        elif isinstance(error, app_commands.MissingPermissions):
            message = "You do not have permission to do that."
        elif isinstance(error, app_commands.BotMissingPermissions):
            message = "I am missing permissions: " + ", ".join(p.replace("_", " ") for p in error.missing_permissions) + "."
        elif isinstance(error, app_commands.CheckFailure):
            message = "You cannot use that here."
        else:
            log.exception("command failed", exc_info=error)
            message = "Something went wrong. It has been logged."
        try:
            await send(interaction, kit.error(message), ephemeral=True)
        except discord.HTTPException:
            pass


def read_token() -> str:
    return CRED_FILE.read_text().strip() if CRED_FILE.exists() else os.environ["DISCORD_BOT_TOKEN"]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    FiordlandBot().run(read_token(), log_handler=None)
