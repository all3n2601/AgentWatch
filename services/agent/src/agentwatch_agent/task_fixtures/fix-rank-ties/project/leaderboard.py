"""Standings for the quiz night leaderboard."""


def rank_players(scores):
    """Return player names in leaderboard order, given a dict of name to score."""
    ordered = sorted(scores.items(), key=lambda item: (item[1], item[0]), reverse=True)
    return [name for name, _score in ordered]
