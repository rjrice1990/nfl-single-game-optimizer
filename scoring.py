"""FanDuel NFL scoring calculator."""

from scipy.stats import norm
from config import SCORING, DEFENSE_SCORING


class FanDuelScorer:
    """Calculate FanDuel fantasy points from projected stat lines."""

    def calculate(self, stats: dict, position: str) -> float:
        """
        Calculate FanDuel fantasy points from a stat dict.

        Args:
            stats: Dict of projected stats (keys vary by position).
            position: Player position (QB, RB, WR, TE, K, D).

        Returns:
            Projected FanDuel fantasy points.
        """
        if position == "K":
            return self._score_kicker(stats)
        elif position == "D":
            return self._score_defense(stats)
        else:
            return self._score_offense(stats)

    def _score_offense(self, stats: dict) -> float:
        score = 0.0

        # Passing
        pass_yds = stats.get("passing_yards", 0)
        pass_yds_std = stats.get("passing_yards_std", 0)
        score += pass_yds * SCORING["passing_yards_per"]
        score += self._expected_bonus(
            pass_yds, pass_yds_std,
            SCORING["passing_yards_bonus_threshold"],
            SCORING["passing_yards_bonus"],
        )
        score += stats.get("passing_tds", 0) * SCORING["passing_td"]
        score += stats.get("interceptions", 0) * SCORING["interception_thrown"]

        # Rushing
        rush_yds = stats.get("rushing_yards", 0)
        rush_yds_std = stats.get("rushing_yards_std", 0)
        score += rush_yds * SCORING["rushing_yards_per"]
        score += self._expected_bonus(
            rush_yds, rush_yds_std,
            SCORING["rushing_yards_bonus_threshold"],
            SCORING["rushing_yards_bonus"],
        )
        score += stats.get("rushing_tds", 0) * SCORING["rushing_td"]

        # Receiving
        rec_yds = stats.get("receiving_yards", 0)
        rec_yds_std = stats.get("receiving_yards_std", 0)
        score += rec_yds * SCORING["receiving_yards_per"]
        score += self._expected_bonus(
            rec_yds, rec_yds_std,
            SCORING["receiving_yards_bonus_threshold"],
            SCORING["receiving_yards_bonus"],
        )
        score += stats.get("receiving_tds", 0) * SCORING["receiving_td"]
        score += stats.get("receptions", 0) * SCORING["reception"]

        # Misc
        score += stats.get("fumbles_lost", 0) * SCORING["fumble"]
        score += stats.get("two_pt_conversions", 0) * SCORING["two_pt_conversion"]
        score += stats.get("return_tds", 0) * SCORING["return_td"]

        return score

    def _score_kicker(self, stats: dict) -> float:
        score = 0.0
        score += stats.get("fg_made_0_39", 0) * SCORING["fg_0_39"]
        score += stats.get("fg_made_40_49", 0) * SCORING["fg_40_49"]
        score += stats.get("fg_made_50_plus", 0) * SCORING["fg_50_plus"]
        score += stats.get("pat_made", 0) * SCORING["extra_point"]
        return score

    def _score_defense(self, stats: dict) -> float:
        score = 0.0
        score += stats.get("sacks", 0) * DEFENSE_SCORING["sack"]
        score += stats.get("fumble_recoveries", 0) * DEFENSE_SCORING["fumble_recovery"]
        score += stats.get("interceptions", 0) * DEFENSE_SCORING["interception"]
        score += stats.get("return_tds", 0) * DEFENSE_SCORING["return_td"]
        score += stats.get("safeties", 0) * DEFENSE_SCORING["safety"]
        score += stats.get("blocked_punts", 0) * DEFENSE_SCORING["blocked_punt"]

        pts_allowed = stats.get("points_allowed", 21)
        score += self._points_allowed_score(pts_allowed)

        return score

    @staticmethod
    def _points_allowed_score(pts: float) -> float:
        """Score the defense points-allowed bracket."""
        if pts == 0:
            return DEFENSE_SCORING["points_allowed_0"]
        elif pts <= 6:
            return DEFENSE_SCORING["points_allowed_1_6"]
        elif pts <= 13:
            return DEFENSE_SCORING["points_allowed_7_13"]
        elif pts <= 20:
            return DEFENSE_SCORING["points_allowed_14_20"]
        elif pts <= 27:
            return DEFENSE_SCORING["points_allowed_21_27"]
        elif pts <= 34:
            return DEFENSE_SCORING["points_allowed_28_34"]
        else:
            return DEFENSE_SCORING["points_allowed_35_plus"]

    @staticmethod
    def _expected_bonus(
        projected_yards: float,
        weekly_std: float,
        threshold: float,
        bonus_value: float,
    ) -> float:
        """
        Calculate expected bonus points using probability of exceeding threshold.

        Uses normal distribution to model variance in yardage outcomes.
        P(yards >= threshold) * bonus_value
        """
        if projected_yards <= 0:
            return 0.0
        if weekly_std <= 0:
            return bonus_value if projected_yards >= threshold else 0.0
        prob = 1 - norm.cdf(threshold, loc=projected_yards, scale=weekly_std)
        return prob * bonus_value
