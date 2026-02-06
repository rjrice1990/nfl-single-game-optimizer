# NFL Single-Game Lineup Optimizer

A Python CLI tool that builds optimized FanDuel NFL single-game (Showdown) lineups. It pulls real player stats from the ESPN API, applies Vegas-line game environment scaling and opponent defense adjustments, then solves for the mathematically optimal lineup(s) using mixed-integer linear programming.

## How It Works

```
FanDuel CSV ──► Parse Players ──► ESPN Stats + Vegas Lines ──► Projections ──► MILP Optimizer ──► Upload-Ready CSV
```

1. **Parse** the FanDuel player pool CSV (entries + player data)
2. **Filter** injured players (IR, Out, optionally Questionable)
3. **Project** fantasy points using ESPN season stats, Vegas implied totals, and opponent defense adjustments
4. **Optimize** lineups via PuLP's CBC solver under salary cap and roster constraints
5. **Output** a CSV that uploads directly to FanDuel

## Lineup Rules

| Slot | Count | Scoring | Salary |
|------|-------|---------|--------|
| MVP | 1 | 1.5x points | 1.5x salary |
| AnyFLEX | 5 | 1x points | 1x salary |

- **Salary cap**: $60,000
- **No position requirements** -- any position can fill any slot

## Installation

```bash
pip install -r requirements.txt
```

> **Note**: On Python 3.13+, you may need to install `nfl_data_py` separately:
> ```bash
> pip install nfl_data_py --no-deps
> pip install appdirs pyarrow
> ```

## Quick Start

```bash
# Pass the CSV directly
python main.py FanDuel-pool.csv -n 6 -o output/lineups.csv

# Or configure everything in settings.yaml and just run
python main.py
```

## Configuration

All settings live in [`settings.yaml`](settings.yaml). CLI arguments override YAML values.

```yaml
# --- Input / Output ---
input_csv: "input/main.csv"
output_csv: "output/"          # Directory or file path
num_lineups: 20

# --- Player Controls ---
lock_mvp: "Drake Maye"         # Force as MVP in all lineups
lock_players:                   # Force into every lineup as FLEX
  - "Jaxon Smith-Njigba"
exclude_players:                # Remove from player pool
  - "Tommy DeVito"

# --- Projection Settings ---
no_projections: false           # true = use FanDuel FPPG instead of ESPN
projection_source: "espn"       # "espn" or "fppg"

# --- Injury Handling ---
exclude_injury_statuses: ["IR", "O", "Out"]
include_questionable: false     # true = keep Q-status players

# --- Lineup Diversity ---
min_diff: 1                     # Min different players between lineups

# --- Projection Tuning ---
opponent_adj_max: 1.10
opponent_adj_min: 0.90
env_factor_max: 1.35
env_factor_min: 0.75
```

## CLI Reference

```
python main.py [input_csv] [options]

positional:
  input_csv                    FanDuel player pool CSV (or set in settings.yaml)

options:
  -o, --output PATH            Output CSV path or directory
  -n, --num-lineups N          Number of lineups to generate
  -c, --config PATH            Path to settings YAML file
  --season YEAR                NFL season year (auto-detected from filename)
  --week WEEK                  NFL week number (auto-detected from filename)
  --no-projections             Use FanDuel FPPG instead of ESPN projections
  --lock-mvp NAME              Force player as MVP
  --lock-players NAME ...      Force players into FLEX
  --exclude-players NAME ...   Exclude players from pool
  --min-diff N                 Min different players between lineups
  -v, --verbose                Print detailed projection breakdown
```

## Projection Engine

Projections are built from three data sources:

| Source | Data | Used For |
|--------|------|----------|
| **ESPN API** | Current-season per-game stats | Base stat rates (yards, TDs, receptions, etc.) |
| **nflverse** | Schedule with Vegas lines | Game environment scaling (implied team totals) |
| **nflverse** | Historical scores | Opponent defense adjustment |

**Projection formula:**
```
projected_stat = (season_total / games_played) * env_factor * opp_adjustment
```

- **Game environment factor**: `implied_team_total / team_season_avg_points` (clamped to configurable bounds)
- **Opponent adjustment**: Points allowed by opponent defense relative to league average (0.90x - 1.10x)
- **Yardage bonuses**: Probabilistic modeling using normal distribution -- `P(yards >= threshold) * bonus_value`

### Player Matching

FanDuel player names are matched to ESPN rosters using a 3-pass system:
1. Exact name match
2. Normalized match (strip suffixes like Jr./III, remove punctuation)
3. Fuzzy match (Levenshtein ratio >= 80%)

Unmatched players fall back to FanDuel's own FPPG values.

## Project Structure

```
main.py           CLI entry point, config merging, pipeline orchestration
parser.py         FanDuel CSV parser (hybrid entry + player pool format)
projections.py    ESPN API integration, game environment, opponent adjustments
scoring.py        FanDuel scoring rules with probabilistic yardage bonuses
optimizer.py      PuLP MILP solver with lineup diversity constraints
output.py         FanDuel upload CSV writer (preserves entry/contest IDs)
config.py         Scoring constants + YAML settings loader
settings.yaml     User-facing configuration
```

## FanDuel Scoring Rules

### Offense
| Stat | Points |
|------|--------|
| Reception | +0.5 |
| Receiving yard | +0.1 |
| 100+ receiving yard bonus | +3 |
| Receiving TD | +6 |
| Rushing yard | +0.1 |
| 100+ rushing yard bonus | +3 |
| Rushing TD | +6 |
| Passing yard | +0.04 |
| 300+ passing yard bonus | +3 |
| Passing TD | +4 |
| Interception thrown | -1 |
| Fumble lost | -2 |
| 2-pt conversion | +2 |
| Return TD | +6 |

### Kicker
| Stat | Points |
|------|--------|
| FG 0-39 yds | +3 |
| FG 40-49 yds | +4 |
| FG 50+ yds | +5 |
| Extra point | +1 |

### Defense/ST
| Stat | Points |
|------|--------|
| Sack | +1 |
| Interception | +2 |
| Fumble recovery | +2 |
| Return TD | +6 |
| Safety | +2 |
| Blocked punt | +2 |
| 0 points allowed | +10 |
| 1-6 points allowed | +7 |
| 7-13 points allowed | +4 |
| 14-20 points allowed | +1 |
| 21-27 points allowed | 0 |
| 28-34 points allowed | -1 |
| 35+ points allowed | -4 |
