"""PuLP-based MILP lineup optimizer for FanDuel single-game contests."""

from dataclasses import dataclass
from typing import List, Optional, Set
import pulp

from config import SALARY_CAP, MVP_POINT_MULTIPLIER
from parser import Player


@dataclass
class Lineup:
    mvp: Player
    mvp_index: int
    flex: List[Player]
    flex_indices: Set[int]
    total_salary: int
    total_projected: float


class LineupOptimizer:
    """Generate optimal FanDuel single-game lineups using MILP."""

    def __init__(
        self,
        players: List[Player],
        num_lineups: int = 1,
        min_diff: int = 1,
        lock_mvp: Optional[str] = None,
        lock_players: Optional[List[str]] = None,
        exclude_players: Optional[List[str]] = None,
    ):
        """
        Args:
            players: List of eligible Player objects with projected_points set.
            num_lineups: Number of unique lineups to generate.
            min_diff: Minimum number of different players between any two lineups.
            lock_mvp: Player display name to force as MVP.
            lock_players: Player display names to force into every lineup (as FLEX).
            exclude_players: Player display names to exclude.
        """
        # Apply exclusions
        if exclude_players:
            exclude_lower = {n.lower() for n in exclude_players}
            players = [p for p in players if p.display_name.lower() not in exclude_lower]

        self.players = players
        self.num_lineups = num_lineups
        self.min_diff = min_diff
        self.lock_mvp = lock_mvp
        self.lock_players = lock_players or []
        self.lineups: List[Lineup] = []

    def optimize(self) -> List[Lineup]:
        """Generate num_lineups optimal lineups."""
        previous: List[Lineup] = []

        for lineup_num in range(self.num_lineups):
            lineup = self._solve_single(previous, lineup_num)
            if lineup is None:
                print(f"  Warning: Could only generate {lineup_num} lineups "
                      f"(solver became infeasible).")
                break
            previous.append(lineup)
            self.lineups.append(lineup)

        return self.lineups

    def _solve_single(self, previous: List[Lineup], lineup_num: int) -> Optional[Lineup]:
        """Solve for one optimal lineup with exclusion constraints."""
        n = len(self.players)
        prob = pulp.LpProblem(f"FD_SingleGame_{lineup_num}", pulp.LpMaximize)

        # Decision variables
        mvp = [pulp.LpVariable(f"mvp_{i}", cat="Binary") for i in range(n)]
        flex = [pulp.LpVariable(f"flex_{i}", cat="Binary") for i in range(n)]

        # Objective: maximize total projected points (MVP at 1.5x)
        prob += pulp.lpSum(
            mvp[i] * self.players[i].projected_points * MVP_POINT_MULTIPLIER
            + flex[i] * self.players[i].projected_points
            for i in range(n)
        )

        # Constraint: exactly 1 MVP
        prob += pulp.lpSum(mvp[i] for i in range(n)) == 1

        # Constraint: exactly 5 FLEX
        prob += pulp.lpSum(flex[i] for i in range(n)) == 5

        # Constraint: player can be MVP or FLEX, not both
        for i in range(n):
            prob += mvp[i] + flex[i] <= 1

        # Constraint: salary cap
        prob += pulp.lpSum(
            mvp[i] * self.players[i].mvp_salary
            + flex[i] * self.players[i].salary
            for i in range(n)
        ) <= SALARY_CAP

        # Constraint: lock MVP if specified
        if self.lock_mvp:
            lock_lower = self.lock_mvp.lower()
            for i in range(n):
                if self.players[i].display_name.lower() == lock_lower:
                    prob += mvp[i] == 1
                else:
                    prob += mvp[i] == 0

        # Constraint: lock players into lineup (as FLEX)
        if self.lock_players:
            lock_lower = {name.lower() for name in self.lock_players}
            for i in range(n):
                if self.players[i].display_name.lower() in lock_lower:
                    prob += flex[i] == 1

        # Exclusion constraints: each new lineup must differ from all previous
        for prev in previous:
            # Sum of overlapping assignments must be <= 6 - min_diff
            max_overlap = 6 - self.min_diff
            prob += (
                mvp[prev.mvp_index]
                + pulp.lpSum(flex[j] for j in prev.flex_indices)
            ) <= max_overlap

        # Solve (suppress solver output)
        prob.solve(pulp.PULP_CBC_CMD(msg=0))

        if pulp.LpStatus[prob.status] != "Optimal":
            return None

        # Extract solution
        mvp_idx = None
        flex_idxs = []
        for i in range(n):
            if pulp.value(mvp[i]) is not None and pulp.value(mvp[i]) > 0.5:
                mvp_idx = i
            if pulp.value(flex[i]) is not None and pulp.value(flex[i]) > 0.5:
                flex_idxs.append(i)

        if mvp_idx is None:
            return None

        total_salary = (
            self.players[mvp_idx].mvp_salary
            + sum(self.players[j].salary for j in flex_idxs)
        )
        total_projected = (
            self.players[mvp_idx].projected_points * MVP_POINT_MULTIPLIER
            + sum(self.players[j].projected_points for j in flex_idxs)
        )

        return Lineup(
            mvp=self.players[mvp_idx],
            mvp_index=mvp_idx,
            flex=[self.players[j] for j in flex_idxs],
            flex_indices=set(flex_idxs),
            total_salary=total_salary,
            total_projected=total_projected,
        )
