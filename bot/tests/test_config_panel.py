from fiordland_bot.cogs.config import Panel
from fiordland_bot.events import CATEGORIES
from fiordland_bot.schema import MODULES
from fiordland_bot.settings import SCHEMA, Kind, module_settings
from tests.fakes import components_ok, make_bot, make_guild
from tests.helpers import sync


@sync
async def test_every_page_fits_discord_limits(tmp_path):
    bot = await make_bot(tmp_path)
    guild = make_guild()
    panel = Panel(bot, guild, 42)
    assert components_ok(panel.overview()) == []
    for name in MODULES:
        assert components_ok(panel.module(name)) == [], name
        assert len(module_settings(name)) <= 25
    await bot.close()


@sync
async def test_editors_build_for_every_kind(tmp_path):
    bot = await make_bot(tmp_path)
    panel = Panel(bot, make_guild(), 42)
    back = lambda notice=None: panel.overview()  # noqa: E731
    for setting in SCHEMA.values():
        current = bot.settings.get(1, setting.key)
        if setting.kind in (Kind.CHANNEL, Kind.CHANNELS, Kind.CATEGORY, Kind.ROLE, Kind.ROLES):
            assert components_ok(panel.picker(setting, current, back)) == [], setting.key
        elif setting.kind is Kind.CHOICE:
            assert components_ok(panel.choice_editor(setting, current, back)) == []
        elif setting.kind is Kind.EVENTS:
            for category in CATEGORIES:
                assert components_ok(panel.events_editor(setting, category, back)) == []
    await bot.close()


@sync
async def test_panel_is_locked_to_its_owner(tmp_path):
    bot = await make_bot(tmp_path)
    panel = Panel(bot, make_guild(), 42)
    card = panel.overview()
    assert card.owner_id == 42
    await bot.close()


@sync
async def test_diagnose_flags_missing_setup(tmp_path):
    from fiordland_bot.cards.config import diagnose

    bot = await make_bot(tmp_path)
    guild = make_guild()
    assert any("No log channel" in p for p in diagnose(bot, guild, "logging"))
    await bot.settings.set(1, "log.channel.default", 11)
    assert not any("No log channel" in p for p in diagnose(bot, guild, "logging"))
    await bot.settings.set(1, "tickets.enabled", True)
    problems = diagnose(bot, guild, "tickets")
    assert any("no category" in p for p in problems) and any("staff role" in p for p in problems)
    await bot.close()
