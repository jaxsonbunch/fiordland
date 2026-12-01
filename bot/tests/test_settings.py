import pytest

from fiordland_bot import schema  # noqa: F401  registers the settings
from fiordland_bot.db import Database
from fiordland_bot.events import BY_KEY
from fiordland_bot.settings import MODULE_ORDER, SCHEMA, Kind, SettingError, SettingsStore, module_settings
from tests.helpers import sync


def test_every_setting_has_a_module_and_a_valid_default():
    from fiordland_bot.schema import MODULES

    assert set(MODULE_ORDER) == set(MODULES)
    for setting in SCHEMA.values():
        assert setting.module in MODULES, setting.key
        assert setting.label and setting.help, setting.key
        setting.coerce(setting.default)


def test_default_log_events_exist():
    for key in SCHEMA["log.events"].default:
        assert key in BY_KEY


def test_coerce_rules():
    assert SCHEMA["automod.spam_count"].coerce("7") == 7
    with pytest.raises(SettingError):
        SCHEMA["automod.spam_count"].coerce(1)
    with pytest.raises(SettingError):
        SCHEMA["automod.spam_count"].coerce("many")
    with pytest.raises(SettingError):
        SCHEMA["automod.enabled"].coerce("yes")
    with pytest.raises(SettingError):
        SCHEMA["automod.action"].coerce("explode")
    assert SCHEMA["general.staff_roles"].coerce([5, 3, 5]) == [3, 5]
    assert SCHEMA["log.channel.default"].coerce(None) is None
    assert SCHEMA["log.events"].coerce(["b", "a", "a"]) == ["a", "b"]
    with pytest.raises(SettingError):
        SCHEMA["welcome.message"].coerce("x" * 301)


def test_module_listing():
    keys = [s.key for s in module_settings("logging")]
    assert "log.channel.default" in keys and "welcome.enabled" not in keys


@sync
async def test_store_round_trip_and_isolation(tmp_path):
    db = Database(tmp_path / "s.db")
    await db.open()
    store = SettingsStore(db)
    await store.load()
    assert store.get(1, "automod.enabled") is False
    await store.set(1, "automod.enabled", True)
    await store.set(1, "log.channel.moderation", 55)
    assert store.get(1, "automod.enabled") is True
    assert store.get(2, "automod.enabled") is False
    assert store.guild(1)["log.channel.moderation"] == 55

    fresh = SettingsStore(db)
    await fresh.load()
    assert fresh.get(1, "log.channel.moderation") == 55

    await fresh.reset(1, "log.channel.moderation")
    assert fresh.get(1, "log.channel.moderation") is None
    assert not fresh.is_set(1, "log.channel.moderation")
    await db.close()


@sync
async def test_default_is_not_shared_between_callers(tmp_path):
    db = Database(tmp_path / "s.db")
    await db.open()
    store = SettingsStore(db)
    first = store.get(1, "log.events")
    first.append("junk")
    assert "junk" not in store.get(1, "log.events")
    await db.close()


@sync
async def test_export_and_import(tmp_path):
    db = Database(tmp_path / "s.db")
    await db.open()
    store = SettingsStore(db)
    await store.set(1, "welcome.enabled", True)
    await store.set(1, "welcome.message", "Hi {user}")
    data = await store.export(1)
    applied, rejected = await store.import_(2, {**data, "nope.key": 1, "automod.spam_count": 0})
    assert applied == 2 and sorted(rejected) == ["automod.spam_count", "nope.key"]
    assert store.get(2, "welcome.message") == "Hi {user}"
    await db.close()


def test_ticket_categories_default_shape():
    cats = SCHEMA["tickets.categories"].default
    assert 1 <= len(cats) <= 25
    for cat in cats:
        assert len(cat["questions"]) <= 5
        assert len(cat["label"]) <= 80
        assert all(len(q["label"]) <= 45 for q in cat["questions"])
    assert SCHEMA["tickets.categories"].kind is Kind.JSON
