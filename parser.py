"""Parse FanDuel single-game CSV player pool and entry data."""

import csv
from dataclasses import dataclass, field
from typing import List, Tuple, Optional
from config import PLAYER_POOL_HEADER_KEYWORD


@dataclass
class Player:
    fd_id: str              # e.g. "126046-129458"
    fd_id_name: str         # e.g. "126046-129458:Jaxon Smith-Njigba"
    display_name: str       # e.g. "Jaxon Smith-Njigba"
    first_name: str
    last_name: str
    position: str           # QB, RB, WR, TE, K, D
    fppg: float
    games_played: int
    salary: int
    mvp_salary: int
    game: str               # e.g. "SEA@NE"
    team: str
    opponent: str
    injury_indicator: str   # "IR", "Q", "D", "O", or ""
    injury_details: str
    projected_points: float = 0.0


@dataclass
class EntryRow:
    entry_id: str
    contest_id: str
    contest_name: str
    entry_fee: str


def parse_fanduel_csv(filepath: str) -> Tuple[List[EntryRow], List[Player], List[str]]:
    """
    Parse a FanDuel single-game CSV file.

    Returns:
        - List of EntryRow objects (entries that can be filled with lineups)
        - List of Player objects from the player pool
        - List of two team abbreviations in the game (e.g. ["SEA", "NE"])
    """
    with open(filepath, "r", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        all_rows = list(reader)

    # Find the player pool header row by scanning for the keyword
    pool_header_row_idx = None
    pool_col_start = None
    for row_idx, row in enumerate(all_rows):
        for col_idx, cell in enumerate(row):
            if cell.strip() == PLAYER_POOL_HEADER_KEYWORD:
                pool_header_row_idx = row_idx
                pool_col_start = col_idx
                break
        if pool_header_row_idx is not None:
            break

    if pool_header_row_idx is None:
        raise ValueError(
            f"Could not find '{PLAYER_POOL_HEADER_KEYWORD}' header in CSV. "
            "Is this a valid FanDuel player pool export?"
        )

    # Extract player pool column headers
    pool_headers = all_rows[pool_header_row_idx][pool_col_start:]

    # Build column index map for player pool
    col_map = {}
    for i, h in enumerate(pool_headers):
        h = h.strip()
        if h:
            col_map[h] = i

    # Extract entry rows (rows after the main header that have non-empty entry_id)
    entries = []
    for row_idx in range(1, len(all_rows)):
        row = all_rows[row_idx]
        if len(row) > 0 and row[0].strip():
            entries.append(EntryRow(
                entry_id=row[0].strip().strip('"'),
                contest_id=row[1].strip().strip('"') if len(row) > 1 else "",
                contest_name=row[2].strip().strip('"') if len(row) > 2 else "",
                entry_fee=row[3].strip().strip('"') if len(row) > 3 else "",
            ))

    # Extract players from pool data (rows after the pool header)
    players = []
    teams_found = set()

    for row_idx in range(pool_header_row_idx + 1, len(all_rows)):
        row = all_rows[row_idx]
        if len(row) <= pool_col_start:
            continue

        pool_data = row[pool_col_start:]

        # Get the Player ID + Player Name field
        id_name_field = _get_col(pool_data, col_map, "Player ID + Player Name", "")
        if not id_name_field:
            continue

        # Parse ID and display name from "126046-129458:Jaxon Smith-Njigba"
        if ":" in id_name_field:
            fd_id, display_name = id_name_field.split(":", 1)
        else:
            fd_id = id_name_field
            display_name = ""

        position = _get_col(pool_data, col_map, "Position", "")
        if not position:
            continue

        # Parse numeric fields
        fppg_str = _get_col(pool_data, col_map, "FPPG", "0")
        fppg = float(fppg_str) if fppg_str else 0.0

        played_str = _get_col(pool_data, col_map, "Played", "0")
        games_played = int(played_str) if played_str else 0

        salary_str = _get_col(pool_data, col_map, "Salary", "0")
        salary = int(salary_str) if salary_str else 0

        mvp_salary_str = _get_col(pool_data, col_map, "MVP 1.5x Salary", "0")
        mvp_salary = int(mvp_salary_str) if mvp_salary_str else 0

        game = _get_col(pool_data, col_map, "Game", "")
        team = _get_col(pool_data, col_map, "Team", "")
        opponent = _get_col(pool_data, col_map, "Opponent", "")
        injury_indicator = _get_col(pool_data, col_map, "Injury Indicator", "")
        injury_details = _get_col(pool_data, col_map, "Injury Details", "")
        first_name = _get_col(pool_data, col_map, "First Name", "")
        last_name = _get_col(pool_data, col_map, "Last Name", "")

        if team:
            teams_found.add(team)

        players.append(Player(
            fd_id=fd_id.strip(),
            fd_id_name=id_name_field.strip(),
            display_name=display_name.strip(),
            first_name=first_name.strip(),
            last_name=last_name.strip(),
            position=position.strip(),
            fppg=fppg,
            games_played=games_played,
            salary=salary,
            mvp_salary=mvp_salary,
            game=game.strip(),
            team=team.strip(),
            opponent=opponent.strip(),
            injury_indicator=injury_indicator.strip(),
            injury_details=injury_details.strip(),
        ))

    teams = sorted(teams_found)
    return entries, players, teams


def _get_col(pool_data: list, col_map: dict, col_name: str, default: str) -> str:
    """Safely get a column value from pool data."""
    idx = col_map.get(col_name)
    if idx is None or idx >= len(pool_data):
        return default
    val = pool_data[idx].strip().strip('"')
    return val if val else default
