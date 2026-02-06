"""NFL projection engine using ESPN API for current-season stats."""

import json
import urllib.request
import warnings
import numpy as np
import pandas as pd
from thefuzz import fuzz

from config import (
    OPP_ADJ_MAX,
    OPP_ADJ_MIN,
    ENV_FACTOR_MAX,
    ENV_FACTOR_MIN,
)
from scoring import FanDuelScorer
from parser import Player

warnings.filterwarnings("ignore", category=FutureWarning)

scorer = FanDuelScorer()

# ESPN team abbreviation -> ESPN team ID mapping
ESPN_TEAM_IDS = {
    "ATL": 1, "BUF": 2, "CHI": 3, "CIN": 4, "CLE": 5, "DAL": 6,
    "DEN": 7, "DET": 8, "GB": 9, "TEN": 10, "IND": 11, "KC": 12,
    "LV": 13, "LAR": 14, "MIA": 15, "MIN": 16, "NE": 17, "NO": 18,
    "NYG": 19, "NYJ": 20, "PHI": 21, "ARI": 22, "PIT": 23, "LAC": 24,
    "SF": 25, "SEA": 26, "TB": 27, "WSH": 28, "CAR": 29, "JAX": 30,
    "BAL": 33, "HOU": 34,
}

# Reverse: ESPN ID -> abbreviation
ESPN_ID_TO_ABBREV = {v: k for k, v in ESPN_TEAM_IDS.items()}


def _espn_fetch(url: str) -> dict:
    """Fetch JSON from an ESPN API endpoint."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())


class ProjectionEngine:
    """Build player projections from ESPN API stats + nflverse schedule data."""

    def __init__(self, season: int, week: int):
        self.season = season
        self.week = week
        self.schedules = pd.DataFrame()
        self._load_schedule()

    def _load_schedule(self):
        """Load schedule from nflverse for Vegas lines."""
        try:
            import nfl_data_py as nfl
            print("  Loading schedule data for Vegas lines...")
            self.schedules = nfl.import_schedules([self.season])
        except Exception as e:
            print(f"  Warning: Could not load schedule data: {e}")
            self.schedules = pd.DataFrame()

    # ------------------------------------------------------------------
    # ESPN roster + stats fetching
    # ------------------------------------------------------------------

    def _fetch_team_roster(self, team_abbrev: str) -> list:
        """Fetch ESPN roster for a team. Returns list of {espn_id, name, position}."""
        team_id = ESPN_TEAM_IDS.get(team_abbrev)
        if team_id is None:
            print(f"  Warning: Unknown team abbreviation '{team_abbrev}'")
            return []

        url = f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/{team_id}/roster"
        try:
            data = _espn_fetch(url)
        except Exception as e:
            print(f"  Warning: Could not fetch roster for {team_abbrev}: {e}")
            return []

        players = []
        for group in data.get("athletes", []):
            for item in group.get("items", []):
                players.append({
                    "espn_id": item.get("id", ""),
                    "name": item.get("displayName", ""),
                    "position": item.get("position", {}).get("abbreviation", ""),
                })
        return players

    def _fetch_player_stats(self, espn_id: str, season: int) -> dict:
        """
        Fetch season stats for a player from ESPN core API.

        Returns dict with stat categories as keys, each containing
        a dict of stat_name -> {value, perGameValue}.
        """
        url = (
            f"https://sports.core.api.espn.com/v2/sports/football/leagues/nfl"
            f"/seasons/{season}/types/2/athletes/{espn_id}/statistics"
        )
        try:
            data = _espn_fetch(url)
        except Exception:
            return {}

        result = {}
        splits = data.get("splits", {})
        for cat in splits.get("categories", []):
            cat_name = cat.get("name", "")
            cat_stats = {}
            for stat in cat.get("stats", []):
                sname = stat.get("name", "")
                cat_stats[sname] = {
                    "value": stat.get("value", 0),
                    "perGame": stat.get("perGameValue", 0),
                }
            result[cat_name] = cat_stats
        return result

    def _fetch_team_stats(self, team_abbrev: str, season: int) -> dict:
        """Fetch team-level aggregate stats (for DST projections)."""
        team_id = ESPN_TEAM_IDS.get(team_abbrev)
        if team_id is None:
            return {}

        url = (
            f"https://sports.core.api.espn.com/v2/sports/football/leagues/nfl"
            f"/seasons/{season}/types/2/teams/{team_id}/statistics"
        )
        try:
            data = _espn_fetch(url)
        except Exception:
            return {}

        result = {}
        splits = data.get("splits", {})
        for cat in splits.get("categories", []):
            cat_name = cat.get("name", "")
            cat_stats = {}
            for stat in cat.get("stats", []):
                sname = stat.get("name", "")
                cat_stats[sname] = {
                    "value": stat.get("value", 0),
                    "perGame": stat.get("perGameValue", 0),
                }
            result[cat_name] = cat_stats
        return result

    # ------------------------------------------------------------------
    # Player matching (FanDuel -> ESPN)
    # ------------------------------------------------------------------

    def _match_players(self, fd_players: list, espn_rosters: dict) -> dict:
        """
        Match FanDuel players to ESPN player IDs.

        Args:
            fd_players: List of Player objects from FanDuel CSV.
            espn_rosters: Dict {team_abbrev: [list of ESPN roster entries]}.

        Returns:
            Dict mapping fd_id -> espn_id.
        """
        matches = {}

        for fd_player in fd_players:
            if fd_player.position == "D":
                continue  # DST handled separately

            team_roster = espn_rosters.get(fd_player.team, [])
            if not team_roster:
                continue

            # Pass 1: Exact name match
            matched = False
            for espn_p in team_roster:
                if espn_p["name"] == fd_player.display_name:
                    matches[fd_player.fd_id] = espn_p["espn_id"]
                    matched = True
                    break

            if matched:
                continue

            # Pass 2: Normalized name match
            fd_norm = self._normalize_name(fd_player.display_name)
            for espn_p in team_roster:
                if self._normalize_name(espn_p["name"]) == fd_norm:
                    matches[fd_player.fd_id] = espn_p["espn_id"]
                    matched = True
                    break

            if matched:
                continue

            # Pass 3: Fuzzy match
            best_score = 0
            best_id = None
            for espn_p in team_roster:
                ratio = fuzz.ratio(fd_player.display_name.lower(), espn_p["name"].lower())
                if ratio > best_score and ratio >= 80:
                    best_score = ratio
                    best_id = espn_p["espn_id"]

            if best_id:
                matches[fd_player.fd_id] = best_id

        return matches

    @staticmethod
    def _normalize_name(name: str) -> str:
        """Normalize player name for matching."""
        name = name.lower().strip()
        for suffix in [" jr.", " sr.", " iii", " ii", " iv", " v"]:
            if name.endswith(suffix):
                name = name[: -len(suffix)]
        name = name.replace(".", "").replace("'", "").replace("-", " ")
        return " ".join(name.split())

    # ------------------------------------------------------------------
    # Game environment (Vegas lines from nflverse)
    # ------------------------------------------------------------------

    def _get_game_environment(self, team: str, opponent: str) -> dict:
        """Extract Vegas implied totals from schedule data."""
        if self.schedules.empty:
            return self._default_game_env()

        game = self.schedules[
            (
                ((self.schedules["home_team"] == team) & (self.schedules["away_team"] == opponent))
                | ((self.schedules["home_team"] == opponent) & (self.schedules["away_team"] == team))
            )
            & (self.schedules["week"] == self.week)
        ]

        if game.empty:
            return self._default_game_env()

        row = game.iloc[0]
        total = row.get("total_line", 45.0)
        spread = row.get("spread_line", 0.0)

        if pd.isna(total):
            total = 45.0
        if pd.isna(spread):
            spread = 0.0

        is_home = row["home_team"] == team
        if is_home:
            implied_team = (total - spread) / 2
            implied_opp = (total + spread) / 2
        else:
            implied_team = (total + spread) / 2
            implied_opp = (total - spread) / 2

        return {
            "implied_team_total": max(implied_team, 10),
            "implied_opponent_total": max(implied_opp, 10),
            "spread": spread if is_home else -spread,
            "over_under": total,
        }

    @staticmethod
    def _default_game_env():
        return {
            "implied_team_total": 22.5,
            "implied_opponent_total": 22.5,
            "spread": 0,
            "over_under": 45.0,
        }

    def _team_season_avg_points(self, team: str) -> float:
        """Average real points scored by this team this season."""
        if self.schedules.empty:
            return 22.5

        past = self.schedules[self.schedules["week"] < self.week]
        home = past[past["home_team"] == team]["home_score"]
        away = past[past["away_team"] == team]["away_score"]
        scores = pd.concat([home, away]).dropna()
        return scores.mean() if len(scores) > 0 else 22.5

    # ------------------------------------------------------------------
    # Stat extraction helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _get_stat(stats: dict, category: str, name: str, per_game: bool = True) -> float:
        """Extract a stat value from ESPN stats dict."""
        cat = stats.get(category, {})
        stat = cat.get(name, {})
        if per_game:
            val = stat.get("perGame", 0)
            return float(val) if val else 0.0
        val = stat.get("value", 0)
        return float(val) if val else 0.0

    @staticmethod
    def _get_games_played(stats: dict) -> int:
        """Extract games played from ESPN stats."""
        for cat_name in ["general", "passing", "rushing", "receiving"]:
            cat = stats.get(cat_name, {})
            gp = cat.get("gamesPlayed", {})
            val = gp.get("value", 0)
            if val:
                return int(val)
            # Also check teamGamesPlayed
            tgp = cat.get("teamGamesPlayed", {})
            val = tgp.get("value", 0)
            if val:
                return int(val)
        return 0

    # ------------------------------------------------------------------
    # Offensive projections from ESPN stats
    # ------------------------------------------------------------------

    def _project_offense_espn(
        self, espn_stats: dict, position: str, team: str,
        opponent: str, game_env: dict, opp_adj: float,
    ) -> dict:
        """Build projected stat line from ESPN season stats."""
        games = self._get_games_played(espn_stats)
        if games == 0:
            return {}

        # Game environment scaling factor
        team_avg_pts = self._team_season_avg_points(team)
        env_factor = game_env["implied_team_total"] / team_avg_pts if team_avg_pts > 0 else 1.0
        env_factor = max(ENV_FACTOR_MIN, min(env_factor, ENV_FACTOR_MAX))

        combined = env_factor * opp_adj

        stats = {}

        # Passing
        pass_yds_total = self._get_stat(espn_stats, "passing", "passingYards", per_game=False)
        pass_td_total = self._get_stat(espn_stats, "passing", "passingTouchdowns", per_game=False)
        int_total = self._get_stat(espn_stats, "passing", "interceptions", per_game=False)

        if pass_yds_total > 0 or position == "QB":
            stats["passing_yards"] = (pass_yds_total / games) * combined
            stats["passing_yards_std"] = stats["passing_yards"] * 0.35  # Estimate ~35% CV
            stats["passing_tds"] = (pass_td_total / games) * combined
            stats["interceptions"] = int_total / games  # Don't scale INTs by game env

        # Rushing
        rush_yds_total = self._get_stat(espn_stats, "rushing", "rushingYards", per_game=False)
        rush_td_total = self._get_stat(espn_stats, "rushing", "rushingTouchdowns", per_game=False)
        stats["rushing_yards"] = (rush_yds_total / games) * combined
        stats["rushing_yards_std"] = stats["rushing_yards"] * 0.45  # RB yards more variable
        stats["rushing_tds"] = (rush_td_total / games) * combined

        # Receiving
        rec_total = self._get_stat(espn_stats, "receiving", "receptions", per_game=False)
        rec_yds_total = self._get_stat(espn_stats, "receiving", "receivingYards", per_game=False)
        rec_td_total = self._get_stat(espn_stats, "receiving", "receivingTouchdowns", per_game=False)
        stats["receptions"] = (rec_total / games) * combined
        stats["receiving_yards"] = (rec_yds_total / games) * combined
        stats["receiving_yards_std"] = stats["receiving_yards"] * 0.40
        stats["receiving_tds"] = (rec_td_total / games) * combined

        # Fumbles
        fum_lost = self._get_stat(espn_stats, "general", "fumblesLost", per_game=False)
        stats["fumbles_lost"] = fum_lost / games

        # 2-pt conversions
        two_pt_pass = self._get_stat(espn_stats, "passing", "twoPointPassConvs", per_game=False)
        two_pt_rush = self._get_stat(espn_stats, "rushing", "twoPointRushConvs", per_game=False)
        two_pt_rec = self._get_stat(espn_stats, "receiving", "twoPointRecConvs", per_game=False)
        stats["two_pt_conversions"] = (two_pt_pass + two_pt_rush + two_pt_rec) / games

        stats["return_tds"] = 0.0  # Rare, not worth projecting

        return stats

    # ------------------------------------------------------------------
    # Kicker projections
    # ------------------------------------------------------------------

    def _project_kicker(self, team: str, game_env: dict) -> dict:
        """Build kicker projection from team scoring patterns."""
        if self.schedules.empty:
            return {"fg_made_0_39": 1.0, "fg_made_40_49": 0.4, "fg_made_50_plus": 0.15, "pat_made": 2.5}

        past = self.schedules[
            (self.schedules["week"] < self.week)
            & ((self.schedules["home_team"] == team) | (self.schedules["away_team"] == team))
        ]

        if past.empty:
            return {"fg_made_0_39": 1.0, "fg_made_40_49": 0.4, "fg_made_50_plus": 0.15, "pat_made": 2.5}

        home_pts = past[past["home_team"] == team]["home_score"]
        away_pts = past[past["away_team"] == team]["away_score"]
        avg_pts = pd.concat([home_pts, away_pts]).dropna().mean()

        team_avg = self._team_season_avg_points(team)
        env_factor = game_env["implied_team_total"] / team_avg if team_avg > 0 else 1.0
        env_factor = max(ENV_FACTOR_MIN, min(env_factor, ENV_FACTOR_MAX))
        avg_pts *= env_factor

        est_tds = (avg_pts * 0.60) / 7.0
        est_fg_pts = avg_pts * 0.40
        est_fgs = est_fg_pts / 3.5

        return {
            "fg_made_0_39": est_fgs * 0.55,
            "fg_made_40_49": est_fgs * 0.30,
            "fg_made_50_plus": est_fgs * 0.15,
            "pat_made": est_tds,
        }

    # ------------------------------------------------------------------
    # Defense/ST projections from ESPN team stats
    # ------------------------------------------------------------------

    def _project_defense(self, team: str, opponent: str, game_env: dict) -> dict:
        """Build DST projection from ESPN team defensive stats."""
        defaults = {
            "sacks": 2.0,
            "fumble_recoveries": 0.7,
            "interceptions": 0.8,
            "return_tds": 0.05,
            "safeties": 0.02,
            "blocked_punts": 0.03,
            "points_allowed": game_env["implied_opponent_total"],
        }

        # Fetch team defensive stats
        team_stats = self._fetch_team_stats(team, self.season)
        if not team_stats:
            return defaults

        # Extract defensive stats
        def_cat = team_stats.get("defensive", {})
        games = 0
        tgp = def_cat.get("teamGamesPlayed", {})
        games = int(tgp.get("value", 0)) if tgp else 0
        if games == 0:
            return defaults

        sacks_total = def_cat.get("sacks", {}).get("value", 0)
        ints_total = def_cat.get("interceptions", {}).get("value", 0)

        # Also check defensiveInterceptions category
        def_int_cat = team_stats.get("defensiveInterceptions", {})
        if def_int_cat:
            ints_alt = def_int_cat.get("interceptions", {}).get("value", 0)
            if ints_alt > ints_total:
                ints_total = ints_alt

        # Fumble recoveries from the general/defensive category
        fum_rec = def_cat.get("fumblesRecovered", {}).get("value", 0)

        stats = {
            "sacks": float(sacks_total) / games if sacks_total else defaults["sacks"],
            "fumble_recoveries": float(fum_rec) / games if fum_rec else defaults["fumble_recoveries"],
            "interceptions": float(ints_total) / games if ints_total else defaults["interceptions"],
            "return_tds": defaults["return_tds"],
            "safeties": defaults["safeties"],
            "blocked_punts": defaults["blocked_punts"],
            "points_allowed": game_env["implied_opponent_total"],
        }

        return stats

    # ------------------------------------------------------------------
    # Opponent adjustment from schedule scores
    # ------------------------------------------------------------------

    def _compute_opp_adjustments(self, teams: list) -> dict:
        """
        Compute opponent defensive adjustment factors from schedule scores.

        For each team in the game, check how many points per game opponents
        typically score against them, relative to league average.
        """
        adjustments = {}

        if self.schedules.empty:
            for t in teams:
                adjustments[t] = 1.0
            return adjustments

        past = self.schedules[
            (self.schedules["week"] < self.week)
            & self.schedules["home_score"].notna()
        ]

        if past.empty:
            for t in teams:
                adjustments[t] = 1.0
            return adjustments

        # League average points per game
        all_scores = pd.concat([past["home_score"], past["away_score"]]).dropna()
        league_avg = all_scores.mean() if len(all_scores) > 0 else 22.5

        for team in teams:
            # Points allowed by this team (opponent's score)
            home_allowed = past[past["home_team"] == team]["away_score"]
            away_allowed = past[past["away_team"] == team]["home_score"]
            allowed = pd.concat([home_allowed, away_allowed]).dropna()

            if len(allowed) == 0:
                adjustments[team] = 1.0
                continue

            team_avg_allowed = allowed.mean()
            # Higher points allowed = weaker defense = higher adjustment for opposing offense
            ratio = team_avg_allowed / league_avg if league_avg > 0 else 1.0
            # Clamp to OPP_ADJ_MIN to OPP_ADJ_MAX
            adj = max(OPP_ADJ_MIN, min(OPP_ADJ_MAX, ratio))
            adjustments[team] = adj

        return adjustments

    # ------------------------------------------------------------------
    # Main projection pipeline
    # ------------------------------------------------------------------

    def project_all(self, fd_players: list, teams: list, verbose: bool = False) -> list:
        """
        Generate projections for all players using ESPN API.

        Args:
            fd_players: List of Player objects from the FanDuel CSV.
            teams: Two team abbreviations in the game.
            verbose: Print detailed projection info.

        Returns:
            Updated list of Player objects with projected_points filled in.
        """
        # Step 1: Fetch ESPN rosters for both teams
        print("  Fetching ESPN rosters...")
        espn_rosters = {}
        for team in teams:
            espn_rosters[team] = self._fetch_team_roster(team)
            print(f"    {team}: {len(espn_rosters[team])} players")

        # Step 2: Match FanDuel players to ESPN IDs
        print("  Matching players...")
        matches = self._match_players(fd_players, espn_rosters)
        matched_count = len(matches)
        unmatched = [p for p in fd_players if p.fd_id not in matches and p.position != "D"]
        print(f"  Matched: {matched_count} | Unmatched: {len(unmatched)} | DST: handled separately")

        if verbose and unmatched:
            for p in unmatched:
                print(f"    [unmatched] {p.display_name} ({p.position}, {p.team}) -> using FPPG {p.fppg:.1f}")

        # Step 3: Fetch ESPN stats for all matched players
        print("  Fetching player stats from ESPN...")
        espn_stats_cache = {}
        for fd_id, espn_id in matches.items():
            espn_stats_cache[fd_id] = self._fetch_player_stats(espn_id, self.season)

        # Step 4: Game environment + opponent adjustments
        game_env_cache = {}
        if len(teams) >= 2:
            for t in teams:
                opp = [x for x in teams if x != t][0]
                game_env_cache[t] = self._get_game_environment(t, opp)
        else:
            game_env_cache = {t: self._default_game_env() for t in teams}

        # Opponent adjustment: how good/bad is opponent's defense?
        # For player on team A, the adjustment is based on how many points team B allows
        opp_adjustments = self._compute_opp_adjustments(teams)

        if verbose:
            for t in teams:
                env = game_env_cache.get(t, {})
                opp = [x for x in teams if x != t][0]
                opp_adj = opp_adjustments.get(opp, 1.0)
                print(f"    {t}: implied total={env.get('implied_team_total', '?'):.1f}, "
                      f"vs {opp} defense adj={opp_adj:.3f}")

        # Step 5: Project each player
        for player in fd_players:
            if player.position == "D":
                opp = player.opponent
                game_env = game_env_cache.get(player.team, self._default_game_env())
                stats = self._project_defense(player.team, opp, game_env)
                player.projected_points = scorer.calculate(stats, "D")

            elif player.fd_id in matches and player.fd_id in espn_stats_cache:
                espn_stats = espn_stats_cache[player.fd_id]
                game_env = game_env_cache.get(player.team, self._default_game_env())

                # Opponent adjustment for the player's team's opponent
                opp_adj = opp_adjustments.get(player.opponent, 1.0)

                if player.position == "K":
                    stats = self._project_kicker(player.team, game_env)
                    player.projected_points = scorer.calculate(stats, "K")
                else:
                    stats = self._project_offense_espn(
                        espn_stats, player.position, player.team,
                        player.opponent, game_env, opp_adj,
                    )
                    if stats:
                        player.projected_points = scorer.calculate(stats, player.position)
                    else:
                        player.projected_points = player.fppg
            else:
                discount = 0.90 if player.games_played < 5 else 1.0
                player.projected_points = player.fppg * discount

            if verbose:
                print(f"    {player.display_name:25s} ({player.position:2s}, {player.team}) "
                      f"-> Proj: {player.projected_points:6.2f}  |  FPPG: {player.fppg:6.2f}  |  "
                      f"Salary: ${player.salary:,}")

        return fd_players
