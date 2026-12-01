"""Money and games: wallets, daily rewards, gambling and neofetch."""

from __future__ import annotations

import logging
import random
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from ..cards import economy as cards
from ..checks import admin_only, guild_only
from ..respond import edit, fail, send
from ..services import games
from ..services.economy import EconomyError, EconomyStore
from ..text import format_duration, now
from ..ui import kit

log = logging.getLogger(__name__)

JOBS = (
    "You rebuilt a stale mirror index.",
    "You tracked down a missing dependency.",
    "You wrote a udev rule that finally worked.",
    "You triaged a pile of bug reports.",
    "You tested an ISO on three different laptops.",
    "You fixed a broken symlink in /etc.",
    "You answered questions in the support channel.",
    "You packaged a small tool for the repo.",
    "You trimmed a bloated initramfs.",
)
LOGO = (Path(__file__).resolve().parent.parent.parent / "assets" / "logo.txt").read_text().splitlines()


def bet_range():
    return app_commands.Range[int, 10, 10_000_000]


class Economy(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.store = EconomyStore(bot.db)
        self.blackjack: dict[int, games.Blackjack] = {}
        self.rng = random.Random()

    # Helpers --------------------------------------------------------------------------

    def settings(self, guild_id: int):
        return self.bot.settings.guild(guild_id)

    async def gate(self, interaction: discord.Interaction, *, gambling: bool = False) -> bool:
        settings = self.settings(interaction.guild_id)
        if not settings["economy.enabled"]:
            await fail(interaction, "The economy is turned off on this server.")
            return False
        allowed = settings["economy.channels"]
        if allowed and interaction.channel_id not in allowed:
            where = " or ".join(f"<#{c}>" for c in allowed[:3])
            await fail(interaction, f"Games only work in {where}.")
            return False
        if gambling and not settings["economy.gambling"]:
            await fail(interaction, "Gambling games are turned off on this server.")
            return False
        return True

    def currency(self, guild_id: int) -> str:
        return self.settings(guild_id)["economy.currency"]

    async def play(self, interaction: discord.Interaction, bet: int, title: str, scene: str, multiplier: float) -> None:
        net, balance = await self.store.settle(interaction.guild_id, interaction.user.id, bet, multiplier)
        await send(interaction, cards.game_card(title, scene, net, balance, self.currency(interaction.guild_id), bet=bet), ephemeral=False)

    async def check_bet(self, interaction: discord.Interaction, bet: int) -> bool:
        try:
            await self.store.stake(interaction.guild_id, interaction.user.id, bet, self.settings(interaction.guild_id)["economy.max_bet"])
        except EconomyError as error:
            await fail(interaction, str(error))
            return False
        return True

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        original = getattr(error, "original", error)
        if isinstance(original, EconomyError):
            await fail(interaction, str(original))
            return
        raise error

    # Wallet ---------------------------------------------------------------------------

    @app_commands.command(description="Your balance, or someone else's")
    @app_commands.describe(member="Defaults to you")
    @guild_only()
    async def balance(self, interaction: discord.Interaction, member: discord.Member | None = None, private: bool = True) -> None:
        if not await self.gate(interaction):
            return
        member = member or interaction.user
        wallet = await self.store.wallet(interaction.guild_id, member.id)
        rank = await self.store.rank(interaction.guild_id, member.id)
        await send(interaction, cards.balance_card(member, wallet, rank, self.currency(interaction.guild_id)), ephemeral=private)

    @app_commands.command(description="Collect your daily reward")
    @guild_only()
    async def daily(self, interaction: discord.Interaction) -> None:
        if not await self.gate(interaction):
            return
        base = self.settings(interaction.guild_id)["economy.daily"]
        amount, streak = await self.store.claim_daily(interaction.guild_id, interaction.user.id, base)
        wallet = await self.store.wallet(interaction.guild_id, interaction.user.id)
        await send(interaction, cards.daily_card(amount, streak, wallet.balance, self.currency(interaction.guild_id)), ephemeral=True)

    @app_commands.command(description="Do a job for some money, once an hour")
    @guild_only()
    async def work(self, interaction: discord.Interaction) -> None:
        if not await self.gate(interaction):
            return
        settings = self.settings(interaction.guild_id)
        amount = await self.store.work(interaction.guild_id, interaction.user.id, settings["economy.work_min"], settings["economy.work_max"], self.rng)
        wallet = await self.store.wallet(interaction.guild_id, interaction.user.id)
        await send(interaction, cards.work_card(self.rng.choice(JOBS), amount, wallet.balance, self.currency(interaction.guild_id)), ephemeral=True)

    @app_commands.command(description="Send money to someone")
    @guild_only()
    async def pay(self, interaction: discord.Interaction, member: discord.Member, amount: app_commands.Range[int, 1, 10_000_000]) -> None:
        if not await self.gate(interaction):
            return
        if member.bot:
            await fail(interaction, "Bots do not need money.")
            return
        await self.store.transfer(interaction.guild_id, interaction.user.id, member.id, amount)
        card = cards.transfer_card(interaction.user.mention, member.mention, amount, self.currency(interaction.guild_id))
        await send(interaction, card, ephemeral=False, allowed_mentions=discord.AllowedMentions(users=[member]))

    @app_commands.command(description="The richest members")
    @guild_only()
    async def leaderboard(self, interaction: discord.Interaction, private: bool = False) -> None:
        if not await self.gate(interaction):
            return
        wallets = await self.store.leaderboard(interaction.guild_id, 10)
        rows = [(i, w) for i, w in enumerate(wallets, 1)]
        total = await self.store.count(interaction.guild_id)
        rank = await self.store.rank(interaction.guild_id, interaction.user.id)
        await send(interaction, cards.leaderboard_card(rows, self.currency(interaction.guild_id), total=total, viewer_rank=rank), ephemeral=private)

    economy = app_commands.Group(name="economy", description="Manage the economy", guild_only=True)

    @economy.command(name="give", description="Add money to a member")
    @admin_only()
    async def give(self, interaction: discord.Interaction, member: discord.Member, amount: app_commands.Range[int, 1, 100_000_000]) -> None:
        new = await self.store.grant(interaction.guild_id, member.id, amount)
        await send(interaction, kit.ok(f"Gave {cards.money(amount, self.currency(interaction.guild_id))} to {member.mention}. They now have {new:,}."), ephemeral=True)

    @economy.command(name="take", description="Remove money from a member")
    @admin_only()
    async def take(self, interaction: discord.Interaction, member: discord.Member, amount: app_commands.Range[int, 1, 100_000_000]) -> None:
        new = await self.store.grant(interaction.guild_id, member.id, -amount)
        await send(interaction, kit.ok(f"Took {cards.money(amount, self.currency(interaction.guild_id))} from {member.mention}. They now have {new:,}."), ephemeral=True)

    # Games ----------------------------------------------------------------------------

    @app_commands.command(description="Call a coin flip")
    @app_commands.choices(call=[app_commands.Choice(name="Heads", value="heads"), app_commands.Choice(name="Tails", value="tails")])
    @app_commands.checks.cooldown(1, 3)
    @guild_only()
    async def coinflip(self, interaction: discord.Interaction, bet: bet_range(), call: app_commands.Choice[str]) -> None:
        if not await self.gate(interaction, gambling=True) or not await self.check_bet(interaction, bet):
            return
        landed = games.flip_coin(self.rng)
        multiplier = games.COIN_MULTIPLIER if landed == call.value else 0.0
        await self.play(interaction, bet, "Coin flip", cards.coin_scene(call.value, landed), multiplier)

    @app_commands.command(description="Spin the slots")
    @app_commands.checks.cooldown(1, 3)
    @guild_only()
    async def slots(self, interaction: discord.Interaction, bet: bet_range()) -> None:
        if not await self.gate(interaction, gambling=True) or not await self.check_bet(interaction, bet):
            return
        reels = games.spin_slots(self.rng)
        await self.play(interaction, bet, "Slots", cards.slots_scene(reels), games.slots_multiplier(reels))

    @app_commands.command(description="Bet on two dice: over seven, under seven or exactly seven")
    @app_commands.choices(guess=[app_commands.Choice(name="Over 7", value="over"), app_commands.Choice(name="Under 7", value="under"), app_commands.Choice(name="Exactly 7", value="seven")])
    @app_commands.checks.cooldown(1, 3)
    @guild_only()
    async def dice(self, interaction: discord.Interaction, bet: bet_range(), guess: app_commands.Choice[str]) -> None:
        if not await self.gate(interaction, gambling=True) or not await self.check_bet(interaction, bet):
            return
        pair = games.roll_pair(self.rng)
        await self.play(interaction, bet, "Dice", cards.dice_scene(guess.name.lower(), pair), games.dice_multiplier(guess.value, pair))

    @app_commands.command(description="Play roulette")
    @app_commands.describe(on="red, black, odd, even, low, high or a number from 0 to 36")
    @app_commands.checks.cooldown(1, 3)
    @guild_only()
    async def roulette(self, interaction: discord.Interaction, bet: bet_range(), on: str) -> None:
        choice = on.strip().lower()
        valid = {"red", "black", "odd", "even", "low", "high"} | {str(n) for n in range(37)}
        if choice not in valid:
            await fail(interaction, "Bet on `red`, `black`, `odd`, `even`, `low`, `high` or a number from 0 to 36.")
            return
        if not await self.gate(interaction, gambling=True) or not await self.check_bet(interaction, bet):
            return
        number = games.spin_roulette(self.rng)
        await self.play(interaction, bet, "Roulette", cards.roulette_scene(choice, number), games.roulette_multiplier(choice, number))

    @app_commands.command(description="Play blackjack against the dealer")
    @guild_only()
    async def blackjack(self, interaction: discord.Interaction, bet: bet_range()) -> None:
        if not await self.gate(interaction, gambling=True) or not await self.check_bet(interaction, bet):
            return
        if interaction.user.id in self.blackjack:
            await fail(interaction, "You already have a hand going. Finish it first.")
            return
        game = games.Blackjack(bet, self.rng)
        if game.finished:
            await self.finish_blackjack(interaction, game, first=True)
            return
        self.blackjack[interaction.user.id] = game
        await send(interaction, cards.blackjack_card(game, interaction.user.id, self.currency(interaction.guild_id)), ephemeral=False)

    async def finish_blackjack(self, interaction: discord.Interaction, game: games.Blackjack, *, first: bool = False) -> None:
        self.blackjack.pop(interaction.user.id, None)
        label, multiplier = game.outcome()
        try:
            net, balance = await self.store.settle(interaction.guild_id, interaction.user.id, game.stake, multiplier)
        except EconomyError as error:
            await fail(interaction, str(error))
            return
        card = cards.blackjack_card(game, interaction.user.id, self.currency(interaction.guild_id), balance=balance, net=net, label=label)
        if first:
            await send(interaction, card, ephemeral=False)
        else:
            await edit(interaction, card)

    async def _blackjack_turn(self, interaction: discord.Interaction, arg: str, move: str) -> None:
        if interaction.user.id != int(arg):
            await fail(interaction, "That is not your hand. Start your own with `/blackjack`.")
            return
        game = self.blackjack.get(interaction.user.id)
        if game is None:
            await fail(interaction, "That hand has expired.")
            return
        if move == "double":
            try:
                await self.store.stake(interaction.guild_id, interaction.user.id, game.bet * 2, 10**9)
            except EconomyError:
                await fail(interaction, "You cannot afford to double.")
                return
        getattr(game, move)()
        if game.finished:
            await self.finish_blackjack(interaction, game)
        else:
            await edit(interaction, cards.blackjack_card(game, interaction.user.id, self.currency(interaction.guild_id)))

    async def on_bj_hit(self, interaction: discord.Interaction, arg: str) -> None:
        await self._blackjack_turn(interaction, arg, "hit")

    async def on_bj_stand(self, interaction: discord.Interaction, arg: str) -> None:
        await self._blackjack_turn(interaction, arg, "stand")

    async def on_bj_double(self, interaction: discord.Interaction, arg: str) -> None:
        await self._blackjack_turn(interaction, arg, "double")

    # Fun ------------------------------------------------------------------------------

    @app_commands.command(description="Show off your setup")
    @guild_only()
    async def neofetch(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        member = member or interaction.user
        seed = random.Random(member.id)
        desktops = ("Hyprland", "KDE Plasma", "Sway", "Niri", "GNOME")
        joined = member.joined_at or now()
        lines = [
            ("OS", "Fiordland Linux"),
            ("Kernel", f"7.{seed.randint(0, 3)}.{seed.randint(1, 9)}-fiord"),
            ("WM", seed.choice(desktops)),
            ("Packages", str(seed.randint(380, 2400))),
            ("Uptime", format_duration(now() - joined)),
            ("Memory", f"{seed.uniform(1.0, 8.0):.1f} / 15.4 GiB"),
        ]
        await send(interaction, cards.neofetch_card(f"{member.name}@fiordland", lines, LOGO), ephemeral=False)


async def setup(bot) -> None:
    await bot.add_cog(Economy(bot))
