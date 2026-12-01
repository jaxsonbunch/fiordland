"""Cards for the economy and games."""

from __future__ import annotations

from collections.abc import Sequence

import discord

from .. import theme
from ..emoji import emojis
from ..services import games
from ..services.economy import Wallet
from ..ui.kit import Card, fields, stats
from ..ui.persistent import action_button

MEDAL = ("1st", "2nd", "3rd")


def money(amount: int, currency: str) -> str:
    return f"{amount:,} {currency}"


def symbol(name: str) -> str:
    """A custom icon when the bot has uploaded it, otherwise the plain word."""
    return emojis(name) or f"[{name}]"


def balance_card(member: discord.abc.User, wallet: Wallet, rank: int, currency: str) -> Card:
    record = f"{wallet.games:,} games, {money(wallet.won, currency)} won, {money(wallet.lost, currency)} lost" if wallet.games else "No games played yet."
    return Card(
        title=member.display_name,
        description=stats([("wallet", money(wallet.balance, currency))]),
        accent=theme.ACCENT,
        thumbnail=member.display_avatar.url,
        blocks=fields([("Rank", f"#{rank}"), ("Daily streak", f"{wallet.streak} days" if wallet.streak else None), ("Record", record)]),
    )


def daily_card(amount: int, streak: int, balance: int, currency: str) -> Card:
    return Card(
        title="Daily reward",
        description=f"You collected **{money(amount, currency)}**.",
        accent=theme.OK,
        blocks=[stats([("streak", f"{streak} {'day' if streak == 1 else 'days'}"), ("wallet", money(balance, currency))])],
        footer="Come back within a day to keep the streak and earn a bigger reward",
    )


def work_card(job: str, amount: int, balance: int, currency: str) -> Card:
    return Card(title="Work", description=f"{job} You earned **{money(amount, currency)}**.", accent=theme.OK, blocks=[stats([("wallet", money(balance, currency))])])


def transfer_card(sender: str, receiver: str, amount: int, currency: str) -> Card:
    return Card(description=f"{sender} paid {receiver} **{money(amount, currency)}**.", accent=theme.ACCENT)


def leaderboard_card(rows: Sequence[tuple[int, Wallet]], currency: str, *, total: int, viewer_rank: int | None = None) -> Card:
    if not rows:
        return Card(title="Leaderboard", description="Nobody has any money yet. Claim `/daily` to be first.", accent=theme.MUTED)
    lines = []
    for rank, wallet in rows:
        label = MEDAL[rank - 1] if rank <= 3 else f"{rank}th"
        lines.append(f"`{label:>4}`  <@{wallet.user_id}>  **{money(wallet.balance, currency)}**")
    foot = f"{total:,} people have a wallet" + (f". You are #{viewer_rank}" if viewer_rank else "")
    return Card(title="Richest members", description="\n".join(lines), accent=theme.GOLD, footer=foot)


def _result(net: int, currency: str) -> tuple[str, int]:
    if net > 0:
        return f"You won **{money(net, currency)}**.", theme.OK
    if net < 0:
        return f"You lost **{money(-net, currency)}**.", theme.DANGER
    return "You got your bet back.", theme.MUTED


def game_card(title: str, scene: str, net: int, balance: int, currency: str, *, bet: int) -> Card:
    outcome, accent = _result(net, currency)
    return Card(title=title, description=f"{scene}\n\n{outcome}", accent=accent, blocks=[stats([("bet", money(bet, currency)), ("wallet", money(balance, currency))])])


def slots_scene(reels: Sequence[str]) -> str:
    return "   ".join(symbol(r) for r in reels)


def coin_scene(guess: str, landed: str) -> str:
    return f"You called **{guess}**. It landed on **{landed}**."


def dice_scene(guess: str, dice: tuple[int, int]) -> str:
    return f"You bet **{guess}**. The dice show **{dice[0]}** and **{dice[1]}**, a total of **{sum(dice)}**."


def roulette_scene(bet_on: str, number: int) -> str:
    return f"You bet **{bet_on}**. The ball landed on **{number} {games.pocket_colour(number)}**."


def hand_text(cards: Sequence[games.Card], *, hide_second: bool = False) -> str:
    shown = [f"`{r} of {s}`" for r, s in cards]
    if hide_second:
        shown = [shown[0], "`hidden`"]
        return " ".join(shown)
    return " ".join(shown) + f"  (**{games.hand_value(list(cards))}**)"


def blackjack_card(game: games.Blackjack, owner: int, currency: str, *, balance: int | None = None, net: int | None = None, label: str = "") -> Card:
    done = game.finished
    scene = f"**Dealer**\n{hand_text(game.dealer, hide_second=not done)}\n\n**You**\n{hand_text(game.player)}"
    actions = []
    if not done:
        actions = [
            action_button("Hit", "economy", "bj_hit", owner, style=discord.ButtonStyle.primary),
            action_button("Stand", "economy", "bj_stand", owner),
        ]
        if game.can_double:
            actions.append(action_button("Double", "economy", "bj_double", owner))
        accent = theme.ACCENT
        tail = [stats([("bet", money(game.stake, currency))])]
    else:
        outcome, accent = _result(net or 0, currency)
        scene += f"\n\n{label.capitalize()}. {outcome}"
        tail = [stats([("bet", money(game.stake, currency)), ("wallet", money(balance or 0, currency))])]
    return Card(title="Blackjack", description=scene, accent=accent, blocks=tail, actions=actions, owner_id=None)


def neofetch_card(user: str, lines: Sequence[tuple[str, str]], logo: Sequence[str]) -> Card:
    """The logo on the left and the system lines on the right, the way fastfetch prints it."""
    width = max(len(row) for row in logo)
    art = [row.ljust(width) for row in logo]
    info = ["", user, "", *[f"{key}  {value}" for key, value in lines]]
    out = []
    for i in range(max(len(art), len(info))):
        left = art[i] if i < len(art) else " " * width
        right = info[i] if i < len(info) else ""
        out.append(f"{left}   {right}".rstrip())
    return Card(description="```\n" + "\n".join(out) + "\n```", accent=theme.ACCENT)
