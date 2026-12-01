import random

import pytest

from fiordland_bot.services.economy import DAY, EconomyError, EconomyStore, daily_amount

from tests.fakes import make_bot
from tests.helpers import sync


async def store(tmp_path):
    bot = await make_bot(tmp_path)
    return bot, EconomyStore(bot.db)


@sync
async def test_new_wallet_starts_with_a_little(tmp_path):
    bot, s = await store(tmp_path)
    assert (await s.wallet(1, 5)).balance == 100
    await bot.close()


@sync
async def test_daily_streak_grows_and_resets(tmp_path):
    bot, s = await store(tmp_path)
    a, streak = await s.claim_daily(1, 5, 500, at=1_000_000)
    assert (a, streak) == (500, 1)
    with pytest.raises(EconomyError):
        await s.claim_daily(1, 5, 500, at=1_000_000 + 100)
    a2, streak2 = await s.claim_daily(1, 5, 500, at=1_000_000 + DAY + 5)
    assert streak2 == 2 and a2 == daily_amount(500, 2) == 550
    a3, streak3 = await s.claim_daily(1, 5, 500, at=1_000_000 + DAY * 5)
    assert streak3 == 1
    await bot.close()


@sync
async def test_work_has_a_cooldown(tmp_path):
    bot, s = await store(tmp_path)
    rng = random.Random(1)
    paid = await s.work(1, 5, 80, 240, rng, at=5_000_000)
    assert 80 <= paid <= 240
    with pytest.raises(EconomyError):
        await s.work(1, 5, 80, 240, rng, at=5_000_100)
    await s.work(1, 5, 80, 240, rng, at=5_000_000 + 3601)
    await bot.close()


@sync
async def test_transfer_checks_balance_and_moves_money(tmp_path):
    bot, s = await store(tmp_path)
    await s.transfer(1, 5, 6, 60)
    assert (await s.wallet(1, 5)).balance == 40 and (await s.wallet(1, 6)).balance == 160
    with pytest.raises(EconomyError):
        await s.transfer(1, 5, 6, 500)
    with pytest.raises(EconomyError):
        await s.transfer(1, 5, 5, 10)
    with pytest.raises(EconomyError):
        await s.transfer(1, 5, 6, -4)
    await bot.close()


@sync
async def test_settle_pays_and_tracks_results(tmp_path):
    bot, s = await store(tmp_path)
    net, balance = await s.settle(1, 5, 50, 2.0)
    assert (net, balance) == (50, 150)
    net, balance = await s.settle(1, 5, 50, 0.0)
    assert (net, balance) == (-50, 100)
    w = await s.wallet(1, 5)
    assert (w.games, w.won, w.lost) == (2, 50, 50)
    with pytest.raises(EconomyError):
        await s.settle(1, 5, 5000, 2.0)
    await bot.close()


@sync
async def test_bets_are_limited(tmp_path):
    bot, s = await store(tmp_path)
    with pytest.raises(EconomyError):
        await s.stake(1, 5, 5, 1000)
    with pytest.raises(EconomyError):
        await s.stake(1, 5, 2000, 1000)
    with pytest.raises(EconomyError):
        await s.stake(1, 5, 500, 1000)
    await s.stake(1, 5, 100, 1000)
    await bot.close()


@sync
async def test_leaderboard_orders_by_balance(tmp_path):
    bot, s = await store(tmp_path)
    await s.grant(1, 1, 900)
    await s.grant(1, 2, 300)
    board = await s.leaderboard(1)
    assert [w.user_id for w in board] == [1, 2]
    assert await s.rank(1, 2) == 2
    assert await s.grant(1, 2, -10**6) == 0
    await bot.close()
