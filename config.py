"""Configuration for FanDuel NFL Single-Game Optimizer.

Scoring constants are hardcoded (FanDuel rules don't change).
User-facing settings are loaded from settings.yaml.
"""

import os
import yaml

# --- Path to settings file (next to this script) ---
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(_SCRIPT_DIR, "settings.yaml")


def load_settings(path: str = None) -> dict:
    """Load user settings from a YAML file."""
    path = path or SETTINGS_PATH
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data


# Load settings at import time (modules can reference these)
_settings = load_settings()

# --- Lineup Structure (from YAML, with defaults) ---
SALARY_CAP = _settings.get("salary_cap", 60_000)
LINEUP_SIZE = 6
MVP_COUNT = 1
FLEX_COUNT = 5
MVP_POINT_MULTIPLIER = _settings.get("mvp_point_multiplier", 1.5)
MVP_SALARY_MULTIPLIER = _settings.get("mvp_salary_multiplier", 1.5)

# --- FanDuel Offensive Scoring (hardcoded -- FanDuel rules) ---
SCORING = {
    "reception": 0.5,
    "receiving_yards_per": 0.1,
    "receiving_yards_bonus_threshold": 100,
    "receiving_yards_bonus": 3.0,
    "receiving_td": 6.0,
    "rushing_yards_per": 0.1,
    "rushing_yards_bonus_threshold": 100,
    "rushing_yards_bonus": 3.0,
    "rushing_td": 6.0,
    "passing_yards_per": 0.04,
    "passing_yards_bonus_threshold": 300,
    "passing_yards_bonus": 3.0,
    "passing_td": 4.0,
    "interception_thrown": -1.0,
    "fumble": -2.0,
    "return_td": 6.0,
    "fumble_recovery_td": 6.0,
    "two_pt_conversion": 2.0,
    "fg_0_39": 3.0,
    "fg_40_49": 4.0,
    "fg_50_plus": 5.0,
    "extra_point": 1.0,
}

# --- FanDuel Defense Scoring (hardcoded) ---
DEFENSE_SCORING = {
    "sack": 1.0,
    "fumble_recovery": 2.0,
    "return_td": 6.0,
    "extra_point_return": 2.0,
    "safety": 2.0,
    "blocked_punt": 2.0,
    "interception": 2.0,
    "points_allowed_0": 10.0,
    "points_allowed_1_6": 7.0,
    "points_allowed_7_13": 4.0,
    "points_allowed_14_20": 1.0,
    "points_allowed_21_27": 0.0,
    "points_allowed_28_34": -1.0,
    "points_allowed_35_plus": -4.0,
}

# --- Projection Tuning (from YAML) ---
OPP_ADJ_MAX = _settings.get("opponent_adj_max", 1.10)
OPP_ADJ_MIN = _settings.get("opponent_adj_min", 0.90)
ENV_FACTOR_MAX = _settings.get("env_factor_max", 1.35)
ENV_FACTOR_MIN = _settings.get("env_factor_min", 0.75)

# --- Injury Statuses to Exclude (from YAML) ---
EXCLUDED_INJURY_STATUSES = _settings.get("exclude_injury_statuses", ["IR", "O", "Out"])

# --- CSV Parsing ---
PLAYER_POOL_HEADER_KEYWORD = "Player ID + Player Name"
