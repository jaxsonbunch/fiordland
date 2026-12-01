import random

from fiordland_bot.services import games as g


def test_slots_return_is_fair_but_not_generous():
    assert 0.90 <= g.slots_return_to_player() <= 0.98


def test_slots_simulation_matches_the_maths():
    rng = random.Random(7)
    n = 200_000
    average = sum(g.slots_multiplier(g.spin_slots(rng)) for _ in range(n)) / n
    assert abs(average - g.slots_return_to_player()) < 0.05


def test_slots_paytable():
    assert g.slots_multiplier(["crown"] * 3) == 100
    assert g.slots_multiplier(["cpu", "cpu", "star"]) == g.SLOT_PAIR
    assert g.slots_multiplier(["cpu", "disc", "star"]) == 0


def test_dice_and_coin_never_pay_more_than_fair():
    assert g.COIN_MULTIPLIER * 0.5 < 1
    assert g.DICE_MULTIPLIERS["over"] * 15 / 36 < 1
    assert g.DICE_MULTIPLIERS["seven"] * 6 / 36 < 1


def test_dice_outcomes():
    assert g.dice_multiplier("over", (6, 5)) == 2.2
    assert g.dice_multiplier("under", (1, 2)) == 2.2
    assert g.dice_multiplier("seven", (3, 4)) == 5.5
    assert g.dice_multiplier("over", (3, 4)) == 0


def test_roulette():
    assert g.roulette_multiplier("17", 17) == 36
    assert g.roulette_multiplier("red", 1) == 2
    assert g.roulette_multiplier("black", 2) == 2
    assert g.roulette_multiplier("red", 0) == 0
    assert g.roulette_multiplier("even", 0) == 0
    assert g.roulette_multiplier("low", 18) == 2 and g.roulette_multiplier("high", 18) == 0
    assert g.pocket_colour(0) == "green"


def test_hand_values_handle_aces():
    assert g.hand_value([("A", "spades"), ("K", "hearts")]) == 21
    assert g.hand_value([("A", "spades"), ("A", "hearts"), ("9", "clubs")]) == 21
    assert g.hand_value([("A", "spades"), ("9", "hearts"), ("5", "clubs")]) == 15
    assert g.hand_value([("K", "spades"), ("Q", "hearts"), ("5", "clubs")]) == 25


def stacked(player, dealer, deck=()):
    game = g.Blackjack(100, random.Random(1))
    game.player, game.dealer, game.finished, game.doubled = list(player), list(dealer), False, False
    game.deck = list(deck)
    return game


def test_blackjack_pays_three_to_two():
    game = stacked([("A", "s"), ("K", "h")], [("9", "c"), ("8", "d")])
    assert game.outcome() == ("blackjack", 2.5)


def test_blackjack_dealer_draws_to_seventeen_and_player_can_win():
    game = stacked([("10", "s"), ("9", "h")], [("10", "c"), ("5", "d")], deck=[("6", "x")])
    game.stand()
    assert game.finished and g.hand_value(game.dealer) == 21
    assert game.outcome() == ("lose", 0.0)


def test_blackjack_bust_and_push_and_double():
    bust = stacked([("10", "s"), ("9", "h")], [("10", "c"), ("7", "d")], deck=[("5", "x")])
    bust.hit()
    assert bust.finished and bust.outcome() == ("bust", 0.0)
    push = stacked([("10", "s"), ("8", "h")], [("10", "c"), ("8", "d")])
    push.stand()
    assert push.outcome() == ("push", 1.0)
    double = stacked([("5", "s"), ("6", "h")], [("10", "c"), ("7", "d")], deck=[("10", "x")])
    double.double()
    assert double.stake == 200 and double.outcome() == ("win", 2.0)
