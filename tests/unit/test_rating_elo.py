"""The Elo rating math — pure functions with injected parameters."""
from kongfuchess.server.rating import expected_score, updated_rating

K, SCALE, FLOOR = 32, 400, 100


def test_equal_ratings_expect_a_draw():
    assert expected_score(1200, 1200, SCALE) == 0.5


def test_the_two_expectations_sum_to_one():
    assert round(expected_score(1300, 1100, SCALE) + expected_score(1100, 1300, SCALE), 6) == 1.0


def test_a_win_gains_and_a_loss_drops_by_the_same_amount_between_equals():
    winner = updated_rating(1200, 1200, 1.0, K, SCALE, FLOOR)
    loser = updated_rating(1200, 1200, 0.0, K, SCALE, FLOOR)
    assert winner == 1216 and loser == 1184


def test_a_draw_between_equals_leaves_the_rating_unchanged():
    assert updated_rating(1200, 1200, 0.5, K, SCALE, FLOOR) == 1200


def test_the_rating_never_drops_below_the_floor():
    assert updated_rating(FLOOR, 3000, 0.0, K, SCALE, FLOOR) == FLOOR
