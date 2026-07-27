# server/rating.py
"""Elo rating math — pure functions, parameters injected (no magic numbers).

`score` is 1.0 for a win, 0.0 for a loss, 0.5 for a draw. The result is a rounded integer rating that
never drops below the floor. Used when a game is decided (a capture of the king, or a Phase-5
disconnect forfeit); starting ratings come from config (rating.initial)."""


def expected_score(rating, opponent_rating, scale) -> float:
    """The logistic expectation that `rating` beats `opponent_rating` (0..1)."""
    return 1.0 / (1.0 + 10 ** ((opponent_rating - rating) / scale))


def updated_rating(rating, opponent_rating, score, k_factor, scale, floor) -> int:
    """`rating`'s new value after a game scored `score`, moved by up to `k_factor`, not below `floor`."""
    expected = expected_score(rating, opponent_rating, scale)
    return max(floor, round(rating + k_factor * (score - expected)))
