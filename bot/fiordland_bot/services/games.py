"""Game rules. Pure functions and small state machines with no Discord in them.

Every payout is a multiplier of the bet that is paid back in total, so 0 loses
the bet, 1 returns it and 2 doubles it. Randomness comes from a Random instance
passed in, which keeps the games testable.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

# Slots ----------------------------------------------------------------------------------

# name, weight, multiplier for three of a kind
SLOT_SYMBOLS: tuple[tuple[str, int, int], ...] = (
    ("cpu", 40, 4),
    ("disc", 26, 8),
    ("heart", 16, 15),
    ("star", 10, 30),
    ("crown", 8, 100),
)
SLOT_PAIR = 0.75


def spin_slots(rng: random.Random) -> list[str]:
    names = [s[0] for s in SLOT_SYMBOLS]
    weights = [s[1] for s in SLOT_SYMBOLS]
    return rng.choices(names, weights, k=3)


def slots_multiplier(reels: list[str]) -> float:
    if len(set(reels)) == 1:
        return float(next(m for n, _, m in SLOT_SYMBOLS if n == reels[0]))
    if len(set(reels)) == 2:
        return SLOT_PAIR
    return 0.0


def slots_return_to_player() -> float:
    """Exact expected return of one spin."""
    total = sum(w for _, w, _ in SLOT_SYMBOLS)
    p = {n: w / total for n, w, _ in SLOT_SYMBOLS}
    triple = sum(p[n] ** 3 * m for n, _, m in SLOT_SYMBOLS)
    all_triples = sum(p[n] ** 3 for n in p)
    all_distinct = sum(6 * p[a] * p[b] * p[c] for a in p for b in p for c in p if a < b < c)
    pair = 1 - all_triples - all_distinct
    return triple + pair * SLOT_PAIR


# Coin flip ------------------------------------------------------------------------------

COIN_MULTIPLIER = 1.95


def flip_coin(rng: random.Random) -> str:
    return rng.choice(("heads", "tails"))


# Dice (two dice, over or under seven) ---------------------------------------------------

DICE_MULTIPLIERS = {"over": 2.2, "under": 2.2, "seven": 5.5}


def roll_pair(rng: random.Random) -> tuple[int, int]:
    return rng.randint(1, 6), rng.randint(1, 6)


def dice_multiplier(guess: str, dice: tuple[int, int]) -> float:
    total = sum(dice)
    won = (guess == "over" and total > 7) or (guess == "under" and total < 7) or (guess == "seven" and total == 7)
    return DICE_MULTIPLIERS[guess] if won else 0.0


# Roulette (European, one zero) ----------------------------------------------------------

RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def pocket_colour(number: int) -> str:
    if number == 0:
        return "green"
    return "red" if number in RED else "black"


def spin_roulette(rng: random.Random) -> int:
    return rng.randint(0, 36)


def roulette_multiplier(bet_on: str, number: int) -> float:
    """bet_on is red, black, odd, even, low, high or a number from 0 to 36."""
    if bet_on.isdigit():
        return 36.0 if int(bet_on) == number else 0.0
    if number == 0:
        return 0.0
    wins = {
        "red": pocket_colour(number) == "red",
        "black": pocket_colour(number) == "black",
        "odd": number % 2 == 1,
        "even": number % 2 == 0,
        "low": number <= 18,
        "high": number >= 19,
    }
    return 2.0 if wins.get(bet_on) else 0.0


# Blackjack ------------------------------------------------------------------------------

RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
SUITS = ("spades", "hearts", "diamonds", "clubs")
Card = tuple[str, str]


def hand_value(cards: list[Card]) -> int:
    total = 0
    aces = 0
    for rank, _ in cards:
        if rank == "A":
            aces += 1
            total += 11
        elif rank in ("J", "Q", "K"):
            total += 10
        else:
            total += int(rank)
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return total


def is_blackjack(cards: list[Card]) -> bool:
    return len(cards) == 2 and hand_value(cards) == 21


@dataclass
class Blackjack:
    bet: int
    rng: random.Random = field(default_factory=random.Random, repr=False)
    deck: list[Card] = field(default_factory=list)
    player: list[Card] = field(default_factory=list)
    dealer: list[Card] = field(default_factory=list)
    doubled: bool = False
    finished: bool = False

    def __post_init__(self) -> None:
        self.deck = [(r, s) for r in RANKS for s in SUITS] * 2
        self.rng.shuffle(self.deck)
        self.player = [self.deck.pop(), self.deck.pop()]
        self.dealer = [self.deck.pop(), self.deck.pop()]
        if is_blackjack(self.player) or is_blackjack(self.dealer):
            self.finished = True

    @property
    def can_double(self) -> bool:
        return len(self.player) == 2 and not self.finished

    def hit(self) -> None:
        self.player.append(self.deck.pop())
        if hand_value(self.player) >= 21:
            self.stand()

    def double(self) -> None:
        self.doubled = True
        self.player.append(self.deck.pop())
        self.stand()

    def stand(self) -> None:
        while hand_value(self.dealer) < 17:
            self.dealer.append(self.deck.pop())
        self.finished = True

    @property
    def stake(self) -> int:
        return self.bet * (2 if self.doubled else 1)

    def outcome(self) -> tuple[str, float]:
        """Return a label and the total multiplier of the stake paid back."""
        mine, theirs = hand_value(self.player), hand_value(self.dealer)
        if is_blackjack(self.player) and is_blackjack(self.dealer):
            return "push", 1.0
        if is_blackjack(self.player):
            return "blackjack", 2.5
        if is_blackjack(self.dealer):
            return "dealer blackjack", 0.0
        if mine > 21:
            return "bust", 0.0
        if theirs > 21 or mine > theirs:
            return "win", 2.0
        if mine == theirs:
            return "push", 1.0
        return "lose", 0.0
