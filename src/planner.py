import json
from pathlib import Path
from typing import Dict, List, Optional

from loguru import logger

from src.config import AppConfig
from src.graph import GraphContext
from src.schema import (
    ComparisonResponse,
    ParetoPoint,
    PlanningConstraints,
    RouteSolution,
    Scenario,
)
from src.solvers.pathfinding import (
    solve_astar,
    solve_constrained_pareto,
    solve_dijkstra,
)
from src.solvers.routing import (
    compute_tour_pareto_frontier,
    solve_brute_force,
    solve_greedy,
    solve_nearest_neighbor,
    solve_prims_mst,
    solve_simulated_annealing,
)


class RoutePlannerService:
    def __init__(self, config: Optional[AppConfig] = None, config_path: Optional[str] = None):
        self.config = config or AppConfig.from_yaml(config_path)
        self.scenarios_dir = self.config.resolve_path(self.config.app.scenarios_dir)
        self.output_dir = self.config.resolve_path(self.config.app.output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def list_scenarios(self) -> List[Scenario]:
        scenarios: List[Scenario] = []
        if not self.scenarios_dir.exists():
            return scenarios
        for file_path in sorted(self.scenarios_dir.glob("*.json")):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                scenarios.append(Scenario(**data))
            except Exception as exc:
                logger.warning(f"Skipping invalid scenario {file_path.name}: {exc}")
        return scenarios

    def load_scenario(self, scenario_id: Optional[str] = None) -> Scenario:
        target_id = scenario_id or self.config.app.default_scenario
        for sc in self.list_scenarios():
            if sc.id == target_id:
                return sc
        candidate = Path(target_id)
        if candidate.exists():
            with open(candidate, "r", encoding="utf-8") as f:
                return Scenario(**json.load(f))
        raise FileNotFoundError(f"Scenario '{target_id}' not found in {self.scenarios_dir}")

    def solve(
        self,
        scenario: Scenario,
        algorithm: str,
        constraints: Optional[PlanningConstraints] = None,
    ) -> RouteSolution:
        cfg_constraints = constraints or PlanningConstraints(mode=scenario.default_mode)
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)

        if cfg_constraints.mode == "point_to_point":
            if algorithm == "astar":
                return solve_astar(ctx)
            if algorithm == "pareto_constrained":
                sol, _ = solve_constrained_pareto(ctx)
                return sol
            return solve_dijkstra(ctx)

        tour_dispatch = {
            "brute_force": solve_brute_force,
            "nearest_neighbor": solve_nearest_neighbor,
            "prims_mst": solve_prims_mst,
            "greedy": solve_greedy,
            "simulated_annealing": solve_simulated_annealing,
        }
        solver_fn = tour_dispatch.get(algorithm, solve_simulated_annealing)
        return solver_fn(ctx)

    def compare(
        self,
        scenario: Scenario,
        constraints: Optional[PlanningConstraints] = None,
        algorithms: Optional[List[str]] = None,
        include_pareto: bool = True,
    ) -> ComparisonResponse:
        cfg_constraints = constraints or PlanningConstraints(mode=scenario.default_mode)
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)

        solutions: List[RouteSolution] = []
        pareto_frontier: List[ParetoPoint] = []

        if cfg_constraints.mode == "point_to_point":
            target_algos = algorithms or ["astar", "dijkstra", "pareto_constrained"]
            for algo in target_algos:
                if algo == "astar":
                    solutions.append(solve_astar(ctx))
                elif algo == "dijkstra":
                    solutions.append(solve_dijkstra(ctx))
                elif algo == "pareto_constrained":
                    sol, p_pts = solve_constrained_pareto(ctx)
                    solutions.append(sol)
                    if include_pareto:
                        pareto_frontier = p_pts
        else:
            default_algos = ["simulated_annealing", "greedy", "nearest_neighbor", "prims_mst"]
            if len(scenario.nodes) <= self.config.solver.brute_force_max_nodes:
                default_algos.insert(0, "brute_force")
            target_algos = algorithms or default_algos

            dispatch: Dict[str, callable] = {
                "brute_force": solve_brute_force,
                "nearest_neighbor": solve_nearest_neighbor,
                "prims_mst": solve_prims_mst,
                "greedy": solve_greedy,
                "simulated_annealing": solve_simulated_annealing,
            }
            for algo in target_algos:
                if algo in dispatch:
                    solutions.append(dispatch[algo](ctx))

            if include_pareto:
                pareto_frontier = compute_tour_pareto_frontier(ctx)

        feasible_sols = [s for s in solutions if s.is_feasible] or solutions
        best_cost = min(feasible_sols, key=lambda s: s.total_cost).algorithm if feasible_sols else None
        best_time = min(feasible_sols, key=lambda s: s.total_time).algorithm if feasible_sols else None
        best_risk = min(feasible_sols, key=lambda s: s.cumulative_risk).algorithm if feasible_sols else None

        summary = {
            "algorithms_evaluated": float(len(solutions)),
            "feasible_count": float(sum(1 for s in solutions if s.is_feasible)),
            "pareto_points": float(len(pareto_frontier)),
        }

        return ComparisonResponse(
            scenario_id=scenario.id,
            scenario_name=scenario.name,
            mode=cfg_constraints.mode,
            distance_unit=scenario.distance_unit,
            solutions=solutions,
            pareto_frontier=pareto_frontier,
            best_by_cost=best_cost,
            best_by_time=best_time,
            best_by_risk=best_risk,
            summary_stats=summary,
        )
