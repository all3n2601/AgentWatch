import unittest

from leaderboard import rank_players

SCORES = {"Cy": 7, "Ann": 9, "Bo": 7, "Abe": 3}


class LeaderboardTests(unittest.TestCase):
    def test_higher_score_comes_first(self):
        self.assertEqual(rank_players({"Abe": 3, "Ann": 9}), ["Ann", "Abe"])

    def test_equal_scores_are_listed_by_name(self):
        self.assertEqual(rank_players(SCORES), ["Ann", "Bo", "Cy", "Abe"])

    def test_empty_leaderboard(self):
        self.assertEqual(rank_players({}), [])
