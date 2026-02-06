"""FanDuel NFL Single-Game Lineup Optimizer -- CLI entry point."""

import argparse
import os
import re
import sys
from datetime import datetime

from config import (
    SALARY_CAP, EXCLUDED_INJURY_STATUSES, MVP_POINT_MULTIPLIER,
    load_settings, SETTINGS_PATH,
)
from parser import parse_fanduel_csv
from optimizer import LineupOptimizer
from output import write_output


def detect_season_week(game_date_str: str = None):
    """
    Auto-detect the NFL season and approximate week.

    NFL seasons run Sep-Feb. The 'season year' is the year of September.
    """
    now = datetime.now()

    if game_date_str:
        try:
            dt = datetime.strptime(game_date_str, "%Y-%m-%d")
        except ValueError:
            dt = now
    else:
        dt = now

    if dt.month >= 9:
        season = dt.year
    else:
        season = dt.year - 1

    season_start = datetime(season, 9, 1)
    days_to_thursday = (3 - season_start.weekday()) % 7
    first_thursday = season_start.replace(day=1 + days_to_thursday)

    days_since = (dt - first_thursday).days
    week = max(1, (days_since // 7) + 1)
    week = min(week, 22)

    return season, week


def extract_date_from_filename(filename: str) -> str:
    """Try to extract a date (YYYY-MM-DD) from the CSV filename."""
    match = re.search(r"(\d{4}-\d{2}-\d{2})", filename)
    if match:
        return match.group(1)
    return None


def build_config(cli_args) -> dict:
    """
    Merge YAML settings with CLI arguments.

    Priority: CLI args > settings.yaml > defaults.
    """
    # Load YAML settings
    yaml_path = cli_args.config if cli_args.config else SETTINGS_PATH
    settings = load_settings(yaml_path)

    # Resolve input_csv: CLI arg takes priority, then YAML
    input_csv = cli_args.input_csv
    if not input_csv:
        input_csv = settings.get("input_csv", "")
    if not input_csv:
        print("Error: No input CSV specified. Set it in settings.yaml or pass as argument.")
        sys.exit(1)

    # Resolve output path
    output = cli_args.output
    if not output:
        output = settings.get("output_csv", "")
    # Auto-generate filename from input if output is blank or a directory
    base = os.path.splitext(os.path.basename(input_csv))[0]
    auto_filename = f"optimized_{base}.csv"
    if not output:
        output = os.path.join(os.path.dirname(input_csv) or ".", auto_filename)
    elif os.path.isdir(output) or output.endswith(("/", "\\")):
        os.makedirs(output, exist_ok=True)
        output = os.path.join(output, auto_filename)

    # Merge all settings (CLI overrides YAML)
    def _cli_or_yaml(cli_val, yaml_key, default):
        """Return CLI value if set, otherwise YAML, otherwise default."""
        if cli_val is not None:
            return cli_val
        return settings.get(yaml_key, default)

    no_proj_yaml = settings.get("no_projections", False)
    proj_source = settings.get("projection_source", "espn")
    if proj_source == "fppg":
        no_proj_yaml = True

    return {
        "input_csv": input_csv,
        "output": output,
        "num_lineups": _cli_or_yaml(
            cli_args.num_lineups if cli_args.num_lineups != 1 else None,
            "num_lineups", 1,
        ),
        "season": _cli_or_yaml(cli_args.season, "season", None),
        "week": _cli_or_yaml(cli_args.week, "week", None),
        "no_projections": cli_args.no_projections or no_proj_yaml,
        "min_diff": _cli_or_yaml(
            cli_args.min_diff if cli_args.min_diff != 1 else None,
            "min_diff", 1,
        ),
        "lock_mvp": _cli_or_yaml(cli_args.lock_mvp, "lock_mvp", ""),
        "lock_players": cli_args.lock_players if cli_args.lock_players else settings.get("lock_players", []),
        "exclude_players": cli_args.exclude_players if cli_args.exclude_players else settings.get("exclude_players", []),
        "verbose": cli_args.verbose or settings.get("verbose", False),
        "include_questionable": settings.get("include_questionable", False),
    }


def main():
    parser = argparse.ArgumentParser(
        description="FanDuel NFL Single-Game Lineup Optimizer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Settings are loaded from settings.yaml. CLI args override YAML values.

Examples:
  python main.py pool.csv -n 6 -o output.csv
  python main.py pool.csv --no-projections -n 3
  python main.py                              (uses settings.yaml for everything)
        """,
    )
    parser.add_argument("input_csv", nargs="?", default=None,
                        help="Path to FanDuel player pool CSV (or set in settings.yaml)")
    parser.add_argument("-o", "--output", default=None, help="Output CSV path")
    parser.add_argument("-n", "--num-lineups", type=int, default=1,
                        help="Number of lineups to generate")
    parser.add_argument("--season", type=int, default=None, help="NFL season year")
    parser.add_argument("--week", type=int, default=None, help="NFL week number")
    parser.add_argument("--no-projections", action="store_true",
                        help="Skip ESPN projections; use FanDuel FPPG instead")
    parser.add_argument("--min-diff", type=int, default=1,
                        help="Min different players between lineups")
    parser.add_argument("--exclude-players", nargs="*", default=None,
                        help="Player names to exclude")
    parser.add_argument("--lock-players", nargs="*", default=None,
                        help="Player names to force into every lineup (as FLEX)")
    parser.add_argument("--lock-mvp", default=None,
                        help="Player name to force as MVP in all lineups")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="Print detailed projection data")
    parser.add_argument("-c", "--config", default=None,
                        help="Path to settings YAML file (default: settings.yaml)")

    args = parser.parse_args()

    # Build merged config
    cfg = build_config(args)

    # Validate input file
    if not os.path.isfile(cfg["input_csv"]):
        print(f"Error: Input file not found: {cfg['input_csv']}")
        sys.exit(1)

    print("=" * 60)
    print("  FanDuel NFL Single-Game Lineup Optimizer")
    print("=" * 60)

    # --- Step 1: Parse CSV ---
    print("\n[1/5] Parsing FanDuel CSV...")
    entries, players, teams = parse_fanduel_csv(cfg["input_csv"])
    print(f"  Entries: {len(entries)} | Players: {len(players)} | Teams: {', '.join(teams)}")

    if len(players) < 6:
        print("Error: Not enough players in the pool to form a lineup.")
        sys.exit(1)

    game_str = players[0].game if players else "Unknown"
    print(f"  Game: {game_str}")

    # --- Step 2: Detect season/week ---
    date_str = extract_date_from_filename(os.path.basename(cfg["input_csv"]))
    season = cfg["season"]
    week = cfg["week"]
    if not season or not week:
        auto_season, auto_week = detect_season_week(date_str)
        season = season or auto_season
        week = week or auto_week
    print(f"  Season: {season} | Week: {week}")

    # --- Step 3: Filter injured players ---
    print("\n[2/5] Filtering injured players...")
    excluded_statuses = [s.upper() for s in EXCLUDED_INJURY_STATUSES]
    if not cfg["include_questionable"]:
        excluded_statuses.append("Q")
    eligible = []
    excluded_injury = []
    for p in players:
        if p.injury_indicator.upper() in excluded_statuses:
            excluded_injury.append(p)
        else:
            eligible.append(p)

    print(f"  Excluded (IR/Out): {len(excluded_injury)}")
    if cfg["verbose"] and excluded_injury:
        for p in excluded_injury:
            print(f"    {p.display_name} ({p.position}, {p.team}) - {p.injury_indicator}: {p.injury_details}")
    print(f"  Eligible: {len(eligible)}")

    if len(eligible) < 6:
        print("Error: Fewer than 6 eligible players after injury filter.")
        sys.exit(1)

    # --- Step 4: Build projections ---
    print("\n[3/5] Building projections...")
    if cfg["no_projections"]:
        print("  Using FanDuel FPPG (projections disabled)")
        for p in eligible:
            p.projected_points = p.fppg
    else:
        try:
            from projections import ProjectionEngine
            engine = ProjectionEngine(season, week)
            eligible = engine.project_all(eligible, teams, verbose=cfg["verbose"])
        except Exception as e:
            print(f"  Warning: Projection engine failed: {e}")
            print("  Falling back to FanDuel FPPG...")
            for p in eligible:
                p.projected_points = p.fppg

    # --- Step 5: Optimize lineups ---
    num_lineups = cfg["num_lineups"]
    print(f"\n[4/5] Optimizing {num_lineups} lineup(s)...")
    opt = LineupOptimizer(
        players=eligible,
        num_lineups=num_lineups,
        min_diff=cfg["min_diff"],
        lock_mvp=cfg["lock_mvp"] or None,
        lock_players=cfg["lock_players"] or None,
        exclude_players=cfg["exclude_players"] or None,
    )
    lineups = opt.optimize()

    if not lineups:
        print("Error: Could not generate any valid lineups.")
        sys.exit(1)

    # Print lineup summaries
    for i, lineup in enumerate(lineups):
        print(f"\n  --- Lineup {i + 1} ---")
        print(f"  MVP: {lineup.mvp.display_name:25s} ({lineup.mvp.position:2s}, {lineup.mvp.team}) "
              f"Proj: {lineup.mvp.projected_points:.1f} x{MVP_POINT_MULTIPLIER} = "
              f"{lineup.mvp.projected_points * MVP_POINT_MULTIPLIER:.1f}  |  "
              f"Salary: ${lineup.mvp.mvp_salary:,}")
        for fp in lineup.flex:
            print(f"  FLX: {fp.display_name:25s} ({fp.position:2s}, {fp.team}) "
                  f"Proj: {fp.projected_points:5.1f}             |  "
                  f"Salary: ${fp.salary:,}")
        print(f"  Total Projected: {lineup.total_projected:.1f}  |  "
              f"Salary: ${lineup.total_salary:,} / ${SALARY_CAP:,}")

    # --- Step 6: Write output ---
    print(f"\n[5/5] Writing output...")
    write_output(lineups, entries, cfg["output"])

    print(f"\n{'=' * 60}")
    print(f"  Done! Generated {len(lineups)} lineup(s).")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
