"""Wallets: balances, daily rewards, work, payments and leaderboards.

Every change goes through one transaction so two commands at once can never
spend the same money twice.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass

DAY = 86400
WORK_COOLDOWN = 3600
STREAK_STEP = 0.1  # extra reward per day of streak
STREAK_CAP = 10  # days that count toward the bonus
STARTING_BALANCE = 100


class EconomyError(Exception):
    """Raised with a message that is safe to show to the member."""


@dataclass(frozen=True)
class Wallet:
    user_id: int
    balance: int
    streak: int
    last_daily: int
    last_work: int
    won: int
    lost: int
    games: int


def _wallet(row) -> Wallet:
    return Wallet(row["user_id"], row["balance"], row["streak"], row["last_daily"], row["last_work"], row["won"], row["lost"], row["games"])


def _ensure(conn, guild_id: int, user_id: int):
    conn.execute(
        "INSERT OR IGNORE INTO wallets (guild_id, user_id, balance) VALUES (?, ?, ?)",
        (guild_id, user_id, STARTING_BALANCE),
    )
    return conn.execute("SELECT * FROM wallets WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)).fetchone()


def daily_amount(base: int, streak: int) -> int:
    return round(base * (1 + STREAK_STEP * min(streak - 1, STREAK_CAP)))


class EconomyStore:
    def __init__(self, db) -> None:
        self.db = db

    async def wallet(self, guild_id: int, user_id: int) -> Wallet:
        return await self.db.atomic(lambda c: _wallet(_ensure(c, guild_id, user_id)))

    async def claim_daily(self, guild_id: int, user_id: int, base: int, *, at: float | None = None) -> tuple[int, int]:
        """Return (amount, streak). Raises EconomyError with the wait if it is too soon."""
        moment = int(at if at is not None else time.time())

        def work(conn):
            row = _ensure(conn, guild_id, user_id)
            since = moment - row["last_daily"]
            if row["last_daily"] and since < DAY:
                raise EconomyError(f"You already claimed today. Come back <t:{row['last_daily'] + DAY}:R>.")
            streak = row["streak"] + 1 if row["last_daily"] and since < DAY * 2 else 1
            amount = daily_amount(base, streak)
            conn.execute(
                "UPDATE wallets SET balance = balance + ?, streak = ?, last_daily = ? WHERE guild_id = ? AND user_id = ?",
                (amount, streak, moment, guild_id, user_id),
            )
            return amount, streak

        return await self.db.atomic(work)

    async def work(self, guild_id: int, user_id: int, low: int, high: int, rng: random.Random, *, at: float | None = None) -> int:
        moment = int(at if at is not None else time.time())

        def job(conn):
            row = _ensure(conn, guild_id, user_id)
            if moment - row["last_work"] < WORK_COOLDOWN:
                raise EconomyError(f"You are tired. You can work again <t:{row['last_work'] + WORK_COOLDOWN}:R>.")
            amount = rng.randint(min(low, high), max(low, high))
            conn.execute("UPDATE wallets SET balance = balance + ?, last_work = ? WHERE guild_id = ? AND user_id = ?", (amount, moment, guild_id, user_id))
            return amount

        return await self.db.atomic(job)

    async def transfer(self, guild_id: int, sender: int, receiver: int, amount: int) -> None:
        if amount <= 0:
            raise EconomyError("The amount must be above zero.")
        if sender == receiver:
            raise EconomyError("You cannot pay yourself.")

        def move(conn):
            row = _ensure(conn, guild_id, sender)
            _ensure(conn, guild_id, receiver)
            if row["balance"] < amount:
                raise EconomyError(f"You only have {row['balance']:,} in your wallet.")
            conn.execute("UPDATE wallets SET balance = balance - ? WHERE guild_id = ? AND user_id = ?", (amount, guild_id, sender))
            conn.execute("UPDATE wallets SET balance = balance + ? WHERE guild_id = ? AND user_id = ?", (amount, guild_id, receiver))

        await self.db.atomic(move)

    async def stake(self, guild_id: int, user_id: int, bet: int, max_bet: int) -> None:
        """Check a bet can be placed without taking it yet."""
        if bet < 10:
            raise EconomyError("The smallest bet is 10.")
        if bet > max_bet:
            raise EconomyError(f"The largest bet here is {max_bet:,}.")
        wallet = await self.wallet(guild_id, user_id)
        if bet > wallet.balance:
            raise EconomyError(f"You only have {wallet.balance:,} in your wallet.")

    async def settle(self, guild_id: int, user_id: int, bet: int, multiplier: float) -> tuple[int, int]:
        """Take the bet and pay back bet * multiplier. Returns (net change, new balance)."""

        def work(conn):
            row = _ensure(conn, guild_id, user_id)
            if row["balance"] < bet:
                raise EconomyError(f"You only have {row['balance']:,} in your wallet.")
            payout = int(bet * multiplier)
            net = payout - bet
            conn.execute(
                "UPDATE wallets SET balance = balance + ?, games = games + 1, won = won + ?, lost = lost + ? WHERE guild_id = ? AND user_id = ?",
                (net, max(net, 0), max(-net, 0), guild_id, user_id),
            )
            return net, row["balance"] + net

        return await self.db.atomic(work)

    async def leaderboard(self, guild_id: int, limit: int = 10, offset: int = 0) -> list[Wallet]:
        rows = await self.db.all(
            "SELECT * FROM wallets WHERE guild_id = ? ORDER BY balance DESC, user_id LIMIT ? OFFSET ?", (guild_id, limit, offset)
        )
        return [_wallet(r) for r in rows]

    async def rank(self, guild_id: int, user_id: int) -> int:
        wallet = await self.wallet(guild_id, user_id)
        ahead = await self.db.scalar("SELECT COUNT(*) FROM wallets WHERE guild_id = ? AND balance > ?", (guild_id, wallet.balance), default=0)
        return ahead + 1

    async def count(self, guild_id: int) -> int:
        return await self.db.scalar("SELECT COUNT(*) FROM wallets WHERE guild_id = ?", (guild_id,), default=0)

    async def grant(self, guild_id: int, user_id: int, amount: int) -> int:
        """Staff adjustment. Negative amounts take money, down to zero."""

        def work(conn):
            row = _ensure(conn, guild_id, user_id)
            new = max(0, row["balance"] + amount)
            conn.execute("UPDATE wallets SET balance = ? WHERE guild_id = ? AND user_id = ?", (new, guild_id, user_id))
            return new

        return await self.db.atomic(work)
