"""Per-server settings.

Every option the config panel can change is declared once in SCHEMA with its
type, default and where it appears. The panel, the validators and the docs all
read from this table, so adding an option is one entry and nothing else.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from typing import Any

from .db import Database


class Kind(str, Enum):
    BOOL = "bool"
    INT = "int"
    TEXT = "text"
    LONGTEXT = "longtext"
    CHANNEL = "channel"
    CHANNELS = "channels"
    CATEGORY = "category"
    ROLE = "role"
    ROLES = "roles"
    CHOICE = "choice"
    DURATION = "duration"
    EVENTS = "events"
    JSON = "json"


class SettingError(ValueError):
    """The value does not fit the setting."""


@dataclass(frozen=True)
class Setting:
    key: str
    kind: Kind
    default: Any
    label: str
    help: str = ""
    module: str = "general"
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    secret: bool = False

    def coerce(self, value: Any) -> Any:
        """Validate and normalise a value, raising SettingError when it is wrong."""
        k = self.kind
        if value is None:
            if k in (Kind.CHANNEL, Kind.CATEGORY, Kind.ROLE):
                return None
            if k in (Kind.CHANNELS, Kind.ROLES, Kind.EVENTS):
                return []
            raise SettingError(f"{self.label} needs a value.")
        if k is Kind.BOOL:
            if isinstance(value, bool):
                return value
            raise SettingError(f"{self.label} must be on or off.")
        if k in (Kind.INT, Kind.DURATION):
            try:
                number = int(value)
            except (TypeError, ValueError):
                raise SettingError(f"{self.label} must be a number.") from None
            lo = 0 if self.minimum is None else self.minimum
            if number < lo or (self.maximum is not None and number > self.maximum):
                top = f" and {self.maximum}" if self.maximum is not None else " or more"
                raise SettingError(f"{self.label} must be between {lo}{top}." if self.maximum is not None else f"{self.label} must be {lo} or more.")
            return number
        if k in (Kind.TEXT, Kind.LONGTEXT):
            text = str(value).strip()
            limit = 4000 if k is Kind.LONGTEXT else 300
            if len(text) > limit:
                raise SettingError(f"{self.label} can be at most {limit} characters.")
            return text
        if k in (Kind.CHANNEL, Kind.CATEGORY, Kind.ROLE):
            return int(value)
        if k in (Kind.CHANNELS, Kind.ROLES):
            ids = [int(v) for v in value]
            return sorted(set(ids))
        if k is Kind.CHOICE:
            if value not in self.choices:
                raise SettingError(f"{self.label} must be one of {', '.join(self.choices)}.")
            return value
        if k is Kind.EVENTS:
            return sorted({str(v) for v in value})
        if k is Kind.JSON:
            json.dumps(value)
            return value
        raise SettingError(f"Unsupported setting type {k}.")


SCHEMA: dict[str, Setting] = {}
MODULE_ORDER: list[str] = []


def define(key: str, kind: Kind, default: Any, label: str, help: str = "", *, module: str, **extra: Any) -> Setting:
    if key in SCHEMA:
        raise RuntimeError(f"duplicate setting {key}")
    setting = Setting(key=key, kind=kind, default=default, label=label, help=help, module=module, **extra)
    SCHEMA[key] = setting
    if module not in MODULE_ORDER:
        MODULE_ORDER.append(module)
    return setting


def module_settings(module: str) -> list[Setting]:
    return [s for s in SCHEMA.values() if s.module == module]


class SettingsStore:
    """Cached access to settings with write-through to SQLite."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._cache: dict[int, dict[str, Any]] = {}

    async def load(self) -> None:
        self._cache.clear()
        for row in await self.db.all("SELECT guild_id, key, value FROM settings"):
            if row["key"] not in SCHEMA:
                continue
            self._cache.setdefault(row["guild_id"], {})[row["key"]] = json.loads(row["value"])

    def get(self, guild_id: int, key: str) -> Any:
        setting = SCHEMA[key]
        values = self._cache.get(guild_id)
        if values is not None and key in values:
            return values[key]
        return json.loads(json.dumps(setting.default))

    def is_set(self, guild_id: int, key: str) -> bool:
        return key in self._cache.get(guild_id, {})

    async def set(self, guild_id: int, key: str, value: Any) -> Any:
        clean = SCHEMA[key].coerce(value)
        await self.db.execute(
            "INSERT INTO settings (guild_id, key, value) VALUES (?, ?, ?) ON CONFLICT(guild_id, key) DO UPDATE SET value = excluded.value",
            (guild_id, key, json.dumps(clean)),
        )
        self._cache.setdefault(guild_id, {})[key] = clean
        return clean

    async def reset(self, guild_id: int, key: str) -> None:
        await self.db.execute("DELETE FROM settings WHERE guild_id = ? AND key = ?", (guild_id, key))
        self._cache.get(guild_id, {}).pop(key, None)

    async def reset_module(self, guild_id: int, module: str) -> None:
        for setting in module_settings(module):
            await self.reset(guild_id, setting.key)

    def guild(self, guild_id: int) -> GuildSettings:
        return GuildSettings(self, guild_id)

    async def export(self, guild_id: int) -> dict[str, Any]:
        return dict(sorted(self._cache.get(guild_id, {}).items()))

    async def import_(self, guild_id: int, data: dict[str, Any]) -> tuple[int, list[str]]:
        """Apply a previously exported config. Returns the number applied and the rejected keys."""
        applied, rejected = 0, []
        for key, value in data.items():
            if key not in SCHEMA:
                rejected.append(key)
                continue
            try:
                await self.set(guild_id, key, value)
                applied += 1
            except (SettingError, TypeError, ValueError):
                rejected.append(key)
        return applied, rejected


class GuildSettings:
    """Attribute style access for one server: settings["log.channel.mod"]."""

    def __init__(self, store: SettingsStore, guild_id: int) -> None:
        self._store = store
        self._guild_id = guild_id

    def __getitem__(self, key: str) -> Any:
        return self._store.get(self._guild_id, key)

    async def set(self, key: str, value: Any) -> Any:
        return await self._store.set(self._guild_id, key, value)
