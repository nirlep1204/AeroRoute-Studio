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
    solve_bellman_ford,
    solve_bidirectional_search,
    solve_constrained_pareto,
    solve_dijkstra,
    solve_greedy_best_first,
    solve_weighted_astar,
)
from src.solvers.routing import (
    compute_tour_pareto_frontier,
    solve_brute_force,
    solve_cheapest_insertion,
    solve_edf_scheduler,
    solve_genetic,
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
        default_id = self.config.app.default_scenario
        scenarios.sort(key=lambda s: (0 if s.id == default_id else 1, -len(s.nodes), s.name))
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

    def _apply_priority_weights(self, constraints: PlanningConstraints) -> PlanningConstraints:
        presets = self.config.solver.priority_presets
        if constraints.priority != "custom" and constraints.priority in presets:
            w_c, w_t, w_r = presets[constraints.priority]
            return constraints.model_copy(
                update={
                    "weight_cost": float(w_c),
                    "weight_time": float(w_t),
                    "weight_risk": float(w_r),
                }
            )
        return constraints

    def solve(
        self,
        scenario: Scenario,
        algorithm: str,
        constraints: Optional[PlanningConstraints] = None,
    ) -> RouteSolution:
        cfg_constraints = self._apply_priority_weights(
            constraints or PlanningConstraints(mode=scenario.default_mode)
        )
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)

        if cfg_constraints.mode == "point_to_point":
            p2p_dispatch = {
                "astar": solve_astar,
                "weighted_astar": solve_weighted_astar,
                "dijkstra": solve_dijkstra,
                "bellman_ford": solve_bellman_ford,
                "bidirectional": solve_bidirectional_search,
                "greedy_best_first": solve_greedy_best_first,
            }
            if algorithm == "pareto_constrained":
                sol, _ = solve_constrained_pareto(ctx)
                return sol
            return p2p_dispatch.get(algorithm, solve_dijkstra)(ctx)

        tour_dispatch = {
            "brute_force": solve_brute_force,
            "simulated_annealing": solve_simulated_annealing,
            "genetic": solve_genetic,
            "cheapest_insertion": solve_cheapest_insertion,
            "edf_scheduler": solve_edf_scheduler,
            "greedy": solve_greedy,
            "nearest_neighbor": solve_nearest_neighbor,
            "prims_mst": solve_prims_mst,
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
        cfg_constraints = self._apply_priority_weights(
            constraints or PlanningConstraints(mode=scenario.default_mode)
        )
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)

        solutions: List[RouteSolution] = []
        pareto_frontier: List[ParetoPoint] = []

        if cfg_constraints.mode == "point_to_point":
            target_algos = algorithms or [
                "astar",
                "dijkstra",
                "weighted_astar",
                "bidirectional",
                "bellman_ford",
                "greedy_best_first",
                "pareto_constrained",
            ]
            p2p_dispatch: Dict[str, callable] = {
                "astar": solve_astar,
                "dijkstra": solve_dijkstra,
                "weighted_astar": solve_weighted_astar,
                "bidirectional": solve_bidirectional_search,
                "bellman_ford": solve_bellman_ford,
                "greedy_best_first": solve_greedy_best_first,
            }
            for algo in target_algos:
                if algo == "pareto_constrained":
                    sol, p_pts = solve_constrained_pareto(ctx)
                    solutions.append(sol)
                    if include_pareto:
                        pareto_frontier = p_pts
                elif algo in p2p_dispatch:
                    solutions.append(p2p_dispatch[algo](ctx))
        else:
            default_algos = [
                "simulated_annealing",
                "genetic",
                "cheapest_insertion",
                "edf_scheduler",
                "greedy",
                "nearest_neighbor",
                "prims_mst",
            ]
            if len(scenario.nodes) <= self.config.solver.brute_force_max_nodes:
                default_algos.insert(0, "brute_force")
            target_algos = algorithms or default_algos

            dispatch: Dict[str, callable] = {
                "brute_force": solve_brute_force,
                "simulated_annealing": solve_simulated_annealing,
                "genetic": solve_genetic,
                "cheapest_insertion": solve_cheapest_insertion,
                "edf_scheduler": solve_edf_scheduler,
                "greedy": solve_greedy,
                "nearest_neighbor": solve_nearest_neighbor,
                "prims_mst": solve_prims_mst,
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
        recommended = min(feasible_sols, key=lambda s: s.objective_score).algorithm if feasible_sols else None

        summary = {
            "algorithms_evaluated": float(len(solutions)),
            "feasible_count": float(sum(1 for s in solutions if s.is_feasible)),
            "pareto_points": float(len(pareto_frontier)),
        }

        return ComparisonResponse(
            scenario_id=scenario.id,
            scenario_name=scenario.name,
            mode=cfg_constraints.mode,
            priority=cfg_constraints.priority,
            recommended_algorithm=recommended,
            distance_unit=scenario.distance_unit,
            solutions=solutions,
            pareto_frontier=pareto_frontier,
            best_by_cost=best_cost,
            best_by_time=best_time,
            best_by_risk=best_risk,
            summary_stats=summary,
        )
