import json
import os
import re
from typing import Callable, Dict, List, Optional

from loguru import logger

from src.capabilities import ALGORITHM_REGISTRY, check_algorithm_compatibility
from src.config import AppConfig
from src.graph import GraphContext
from src.osm_import import import_osm_scenario
from src.schema import (
    AlternativeRoute,
    ComparisonResponse,
    CongestionComparisonResponse,
    CongestionRequest,
    CoverageRequest,
    CoverageResponse,
    DynamicSimulationRequest,
    DynamicSimulationResponse,
    OsmImportRequest,
    ParetoPoint,
    PlanningConstraints,
    ReliabilityRequest,
    ReliabilityResponse,
    RouteSolution,
    ScalingBenchmarkRequest,
    ScalingBenchmarkResponse,
    Scenario,
)
from src.simulation import (
    run_bpr_congestion_simulation,
    run_coverage_analysis,
    run_dynamic_simulation,
    run_reliability_analysis,
)
from src.solvers.alns import solve_alns
from src.solvers.pathfinding import (
    solve_alt,
    solve_astar,
    solve_bellman_ford,
    solve_bidirectional_search,
    solve_constrained_pareto,
    solve_contraction_hierarchies,
    solve_dijkstra,
    solve_greedy_best_first,
    solve_namoa_star,
    solve_weighted_astar,
    solve_yens_k_shortest,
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
from src.solvers.scaling import run_scaling_study
from src.solvers.vrp_adapters import (
    solve_clarke_wright,
    solve_fleet_dispatch,
    solve_fleet_sa,
    solve_ortools,
    solve_pyvrp,
    solve_sweep_vrp,
)
from src.storage import ScenarioSQLiteStore
from src.validation import apply_validation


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
        target_id = (scenario_id or self.config.app.default_scenario).strip()
        if not target_id or "/" in target_id or "\\" in target_id or ".." in target_id:
            raise FileNotFoundError(f"Scenario '{target_id}' not found in {self.scenarios_dir}")
        for sc in self.list_scenarios():
            if sc.id == target_id:
                return sc
        try:
            stored = self._get_store().get_scenario(target_id)
            if stored is not None:
                return stored
        except Exception:
            pass
        raise FileNotFoundError(f"Scenario '{target_id}' not found in {self.scenarios_dir}")

    def _get_store(self) -> ScenarioSQLiteStore:
        return ScenarioSQLiteStore(self.scenarios_dir / "scenarios.db")

    def save_scenario(self, scenario: Scenario) -> Scenario:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", scenario.id.strip()).strip("_")
        if not safe_id:
            raise ValueError("Scenario ID must contain alphanumeric characters.")
        if len(scenario.nodes) < 2:
            raise ValueError("A city map must contain at least 2 nodes.")
        clean_scenario = scenario.model_copy(update={"id": safe_id})
        self.scenarios_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.scenarios_dir / f"{safe_id}.json"
        tmp_path = out_path.with_suffix(".json.tmp")
        tmp_path.write_text(clean_scenario.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp_path, out_path)
        try:
            self._get_store().upsert_scenario(clean_scenario)
        except Exception as exc:
            logger.warning(f"SQLite upsert skipped: {exc}")
        return clean_scenario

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

    def _execute_solver(self, ctx: GraphContext, algorithm: str) -> RouteSolution:
        if ctx.constraints.mode == "point_to_point":
            p2p_dispatch = {
                "astar": solve_astar,
                "weighted_astar": solve_weighted_astar,
                "dijkstra": solve_dijkstra,
                "bellman_ford": solve_bellman_ford,
                "bidirectional": solve_bidirectional_search,
                "greedy_best_first": solve_greedy_best_first,
                "alt": solve_alt,
                "ch": solve_contraction_hierarchies,
            }
            if algorithm == "pareto_constrained":
                sol, _ = solve_constrained_pareto(ctx)
                return sol
            if algorithm == "namoa_star":
                sol, _ = solve_namoa_star(ctx)
                return sol
            if algorithm not in p2p_dispatch:
                raise ValueError(f"Unsupported point-to-point algorithm '{algorithm}'.")
            return p2p_dispatch[algorithm](ctx)

        tour_dispatch: Dict[str, Callable[[GraphContext], RouteSolution]] = {
            "brute_force": solve_brute_force,
            "simulated_annealing": solve_simulated_annealing,
            "genetic": solve_genetic,
            "cheapest_insertion": solve_cheapest_insertion,
            "edf_scheduler": solve_edf_scheduler,
            "greedy": solve_greedy,
            "nearest_neighbor": solve_nearest_neighbor,
            "prims_mst": solve_prims_mst,
            "pyvrp": solve_pyvrp,
            "ortools": solve_ortools,
            "fleet_dispatch": solve_fleet_dispatch,
            "clarke_wright": solve_clarke_wright,
            "sweep_vrp": solve_sweep_vrp,
            "fleet_sa": solve_fleet_sa,
            "alns": solve_alns,
        }
        if algorithm not in tour_dispatch:
            raise ValueError(f"Unsupported tour algorithm '{algorithm}'.")
        return tour_dispatch[algorithm](ctx)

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
        compat = check_algorithm_compatibility(algorithm, ctx)
        active_algo = algorithm
        fallback_note: Optional[str] = None

        if not compat.compatible:
            if cfg_constraints.strict_compatibility:
                raise ValueError("; ".join(compat.reasons))
            if cfg_constraints.fallback_on_incompatible and compat.recommended_fallback:
                active_algo = compat.recommended_fallback
                fallback_note = (
                    f"'{algorithm}' incompatible ({'; '.join(compat.reasons)}); "
                    f"explicitly fell back to '{active_algo}'."
                )
            elif algorithm not in ALGORITHM_REGISTRY:
                raise ValueError("; ".join(compat.reasons))

        sol = self._execute_solver(ctx, active_algo)
        if fallback_note:
            sol.capability_warnings.append(fallback_note)
            if active_algo != algorithm:
                sol.display_name = f"{sol.display_name} (Fallback from {algorithm})"
        return apply_validation(ctx, sol, compat=check_algorithm_compatibility(active_algo, ctx))

    def evaluate_explicit_path(
        self,
        scenario: Scenario,
        path_ids: List[str],
        algorithm: str = "pareto_constrained",
        constraints: Optional[PlanningConstraints] = None,
    ) -> RouteSolution:
        cfg_constraints = self._apply_priority_weights(
            constraints or PlanningConstraints(mode=scenario.default_mode)
        )
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)
        indices = [ctx.id_to_idx[pid] for pid in path_ids if pid in ctx.id_to_idx]
        ev = ctx.evaluate_path(indices, mode=cfg_constraints.mode)
        sol = RouteSolution(
            algorithm=algorithm,
            display_name="Constrained Pareto Selection" if algorithm == "pareto_constrained" else algorithm,
            mode=cfg_constraints.mode,
            path_ids=[ctx.nodes[i].id for i in indices],
            path_names=[ctx.nodes[i].name for i in indices],
            total_distance=ev["total_distance"],
            total_time=ev["total_time"],
            total_cost=ev["total_cost"],
            cumulative_risk=ev["cumulative_risk"],
            total_load=ev["total_load"],
            objective_score=ev["objective_score"],
            runtime_ms=0.0,
            is_feasible=ev["is_feasible"],
            violations=ev["violations"],
            schedule=ev["schedule"],
        )
        return apply_validation(ctx, sol)

    def compare(
        self,
        scenario: Scenario,
        constraints: Optional[PlanningConstraints] = None,
        algorithms: Optional[List[str]] = None,
        include_pareto: bool = True,
        include_sota: bool = False,
        include_tier3: bool = False,
    ) -> ComparisonResponse:
        cfg_constraints = self._apply_priority_weights(
            constraints or PlanningConstraints(mode=scenario.default_mode)
        )
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)

        solutions: List[RouteSolution] = []
        pareto_frontier: List[ParetoPoint] = []

        if cfg_constraints.mode == "point_to_point":
            if algorithms:
                target_algos = algorithms
            else:
                target_algos = [
                    "astar",
                    "dijkstra",
                    "weighted_astar",
                    "bidirectional",
                    "bellman_ford",
                    "greedy_best_first",
                    "pareto_constrained",
                ]
                if include_tier3:
                    target_algos = [*target_algos, "alt", "ch", "namoa_star"]
            p2p_dispatch: Dict[str, Callable[[GraphContext], RouteSolution]] = {
                "astar": solve_astar,
                "dijkstra": solve_dijkstra,
                "weighted_astar": solve_weighted_astar,
                "bidirectional": solve_bidirectional_search,
                "bellman_ford": solve_bellman_ford,
                "greedy_best_first": solve_greedy_best_first,
                "alt": solve_alt,
                "ch": solve_contraction_hierarchies,
            }
            for algo in target_algos:
                if algo == "pareto_constrained":
                    sol, p_pts = solve_constrained_pareto(ctx)
                    solutions.append(sol)
                    if include_pareto:
                        pareto_frontier = p_pts
                elif algo == "namoa_star":
                    sol, n_pts = solve_namoa_star(ctx)
                    solutions.append(sol)
                    if include_pareto and not pareto_frontier:
                        pareto_frontier = n_pts
                elif algo in p2p_dispatch:
                    solutions.append(p2p_dispatch[algo](ctx))
        else:
            is_multi_fleet = (
                cfg_constraints.num_vehicles > 1
                or len(cfg_constraints.depot_ids) > 1
                or len(cfg_constraints.pickup_delivery_pairs) > 0
            )
            if algorithms:
                target_algos = algorithms
            elif is_multi_fleet:
                target_algos = [
                    "pyvrp",
                    "ortools",
                    "alns",
                    "fleet_sa",
                    "clarke_wright",
                    "sweep_vrp",
                    "fleet_dispatch",
                ]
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
                if len(ctx.service_indices) <= self.config.solver.brute_force_max_nodes:
                    default_algos.insert(0, "brute_force")
                if include_sota:
                    default_algos = ["pyvrp", "ortools", *default_algos]
                target_algos = default_algos

            dispatch: Dict[str, Callable[[GraphContext], RouteSolution]] = {
                "brute_force": solve_brute_force,
                "simulated_annealing": solve_simulated_annealing,
                "genetic": solve_genetic,
                "cheapest_insertion": solve_cheapest_insertion,
                "edf_scheduler": solve_edf_scheduler,
                "greedy": solve_greedy,
                "nearest_neighbor": solve_nearest_neighbor,
                "prims_mst": solve_prims_mst,
                "pyvrp": solve_pyvrp,
                "ortools": solve_ortools,
                "fleet_dispatch": solve_fleet_dispatch,
                "clarke_wright": solve_clarke_wright,
                "sweep_vrp": solve_sweep_vrp,
                "fleet_sa": solve_fleet_sa,
                "alns": solve_alns,
            }
            for algo in target_algos:
                if algo in dispatch:
                    solutions.append(dispatch[algo](ctx))

            if include_pareto and not is_multi_fleet:
                pareto_frontier = compute_tour_pareto_frontier(ctx)

        solutions = [
            apply_validation(ctx, s, compat=check_algorithm_compatibility(s.algorithm, ctx))
            for s in solutions
        ]

        feasible_sols = [s for s in solutions if s.is_feasible]
        rank_pool = feasible_sols or solutions
        best_cost = min(rank_pool, key=lambda s: s.total_cost).algorithm if rank_pool else None
        best_time = min(rank_pool, key=lambda s: s.total_time).algorithm if rank_pool else None
        best_risk = min(rank_pool, key=lambda s: s.cumulative_risk).algorithm if rank_pool else None
        rec_sol = min(rank_pool, key=lambda s: s.objective_score) if rank_pool else None
        recommended = rec_sol.algorithm if rec_sol else None

        if feasible_sols:
            best_obj = max(1e-9, min(s.objective_score for s in feasible_sols))
            for s in feasible_sols:
                s.optimality_gap_pct = round(max(0.0, ((s.objective_score - best_obj) / best_obj) * 100.0), 2)

        # Time-dependent Departure Time Advisor
        dep_rec: Optional[str] = None
        best_dep_hr: Optional[float] = None
        dep_savings_min: Optional[float] = None
        if ctx.use_time_dependent and cfg_constraints.mode == "point_to_point" and rec_sol and rec_sol.is_feasible:
            base_time = rec_sol.total_time
            best_t = base_time
            best_h = ctx.start_time
            for offset in (-0.5, -0.25, 0.25, 0.5, 1.0, 1.5, 2.0):
                cand_h = round(max(0.0, min(23.0, ctx.start_time + offset)), 2)
                if abs(cand_h - ctx.start_time) < 1e-3:
                    continue
                alt_c = cfg_constraints.model_copy(update={"start_time": cand_h})
                alt_ctx = GraphContext(scenario, alt_c, self.config.solver)
                alt_sol = solve_astar(alt_ctx)
                if alt_sol.is_feasible and alt_sol.total_time < best_t - 0.015:
                    best_t = alt_sol.total_time
                    best_h = cand_h
            if best_h != ctx.start_time:
                save_m = round((base_time - best_t) * 60.0, 1)
                h1, m1 = int(best_h), int(round((best_h % 1) * 60))
                h0, m0 = int(ctx.start_time), int(round((ctx.start_time % 1) * 60))
                dep_rec = f"Leave at {h1:02d}:{m1:02d} instead of {h0:02d}:{m0:02d} to save {save_m} min"
                best_dep_hr = best_h
                dep_savings_min = save_m

        # "Why This Route?" Explainer
        route_expl = self._build_route_explanation(ctx, cfg_constraints, rec_sol)
        if rec_sol and route_expl:
            rec_sol.explanation = route_expl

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
            departure_recommendation=dep_rec,
            best_departure_hour=best_dep_hr,
            departure_savings_min=dep_savings_min,
            route_explanation=route_expl,
        )

    def _build_route_explanation(
        self,
        ctx: GraphContext,
        constraints: PlanningConstraints,
        sol: Optional[RouteSolution],
    ) -> Optional[str]:
        if not sol:
            return None
        reasons: List[str] = []
        if not sol.is_feasible:
            return f"Infeasible under current constraints ({len(sol.violations)} violation(s): {sol.violations[0]})."

        reasons.append(f"{sol.display_name} selected under '{constraints.priority}' priority")
        if ctx.use_metric_closure and constraints.mode == "tour":
            serve_cnt = sum(1 for s in sol.schedule if s.stop_role == "serve")
            transit_cnt = sum(1 for s in sol.schedule if s.stop_role == "transit")
            reasons.append(f"metric-closure street tour ({serve_cnt} served, {transit_cnt} transit hops)")
        if sol.vehicle_routes and len(sol.vehicle_routes) > 1:
            reasons.append(f"dispatched across {len(sol.vehicle_routes)} vehicles")

        blocked_names: List[str] = []
        for u, v in ctx.blocked_pairs:
            if u < v or (u, v) not in ctx.blocked_pairs or (v, u) not in ctx.blocked_pairs:
                edge = ctx.explicit_edges.get((u, v))
                label = edge.name if (edge and edge.name) else f"{ctx.nodes[u].name}-{ctx.nodes[v].name}"
                if label not in blocked_names:
                    blocked_names.append(label)
        if blocked_names:
            sample = ", ".join(blocked_names[:2])
            extra = f" (+{len(blocked_names) - 2} more)" if len(blocked_names) > 2 else ""
            reasons.append(f"avoided blocked road(s): {sample}{extra}")

        if constraints.prohibit_uturns or constraints.left_turn_penalty > 0:
            reasons.append("enforced turn restrictions")
        if ctx.use_time_dependent:
            reasons.append(f"FIFO time-of-day speeds from {ctx.start_time:.2f}h")
        return "; ".join(reasons) + "."

    def alternatives(
        self,
        scenario: Scenario,
        constraints: Optional[PlanningConstraints] = None,
        k: int = 3,
    ) -> List[AlternativeRoute]:
        cfg_constraints = self._apply_priority_weights(
            constraints or PlanningConstraints(mode="point_to_point")
        ).model_copy(update={"mode": "point_to_point"})
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)
        sols = solve_yens_k_shortest(ctx, k=k)
        return [
            AlternativeRoute(
                rank=idx + 1,
                label=sol.display_name,
                path_ids=sol.path_ids,
                path_names=sol.path_names,
                total_distance=sol.total_distance,
                total_time=sol.total_time,
                total_cost=sol.total_cost,
                cumulative_risk=sol.cumulative_risk,
                is_feasible=sol.is_feasible,
            )
            for idx, sol in enumerate(sols)
        ]

    def dynamic_simulate(
        self,
        scenario: Scenario,
        req: DynamicSimulationRequest,
    ) -> DynamicSimulationResponse:
        cfg_constraints = self._apply_priority_weights(req.constraints)
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)
        return run_dynamic_simulation(
            scenario, ctx, req.incidents, self.config.solver, algorithm=req.algorithm
        )

    def congestion_simulate(
        self,
        scenario: Scenario,
        req: CongestionRequest,
    ) -> CongestionComparisonResponse:
        cfg_constraints = self._apply_priority_weights(req.constraints).model_copy(
            update={"mode": "point_to_point"}
        )
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)
        return run_bpr_congestion_simulation(
            scenario,
            ctx,
            self.config.solver,
            num_vehicles=req.num_vehicles,
            close_edges=req.close_bridge_or_edges,
        )

    def reliability_analyze(
        self,
        scenario: Scenario,
        req: ReliabilityRequest,
    ) -> ReliabilityResponse:
        cfg_constraints = self._apply_priority_weights(req.constraints).model_copy(
            update={"mode": "point_to_point"}
        )
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)
        return run_reliability_analysis(
            ctx, sla_minutes=req.sla_minutes, num_samples=req.num_samples, seed=req.seed
        )

    def coverage_analyze(
        self,
        scenario: Scenario,
        req: CoverageRequest,
    ) -> CoverageResponse:
        cfg_constraints = self._apply_priority_weights(req.constraints)
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)
        return run_coverage_analysis(
            ctx,
            sla_minutes=req.sla_minutes,
            max_new_stations=req.max_new_stations,
            station_ids=req.station_ids or None,
        )

    def scaling_benchmark(self, req: ScalingBenchmarkRequest) -> ScalingBenchmarkResponse:
        return run_scaling_study(req.node_counts, self.config.solver, seed=req.seed)

    def import_osm(self, req: OsmImportRequest) -> Scenario:
        sc = import_osm_scenario(req)
        if req.save:
            return self.save_scenario(sc)
        return sc

    def stream_tour_progress(
        self,
        scenario: Scenario,
        constraints: Optional[PlanningConstraints] = None,
        timeout_sec: float = 1.5,
    ):
        """Generator yielding anytime SA improvement events + final solution."""
        cfg_constraints = self._apply_priority_weights(
            constraints or PlanningConstraints(mode="tour")
        )
        ctx = GraphContext(scenario, cfg_constraints, self.config.solver)
        events: List[Dict[str, object]] = []

        def on_improve(step: int, score: float, path: List[int]) -> None:
            if len(events) < 25:
                events.append(
                    {
                        "type": "progress",
                        "step": step,
                        "objective_score": round(score, 4),
                        "path_ids": [ctx.nodes[i].id for i in path],
                    }
                )

        final_sol = solve_simulated_annealing(
            ctx,
            progress_callback=on_improve,
            timeout_sec=timeout_sec,
        )
        for ev in events:
            yield f"data: {json.dumps(ev)}\n\n"
        yield f"data: {json.dumps({'type': 'complete', 'solution': final_sol.model_dump()})}\n\n"
