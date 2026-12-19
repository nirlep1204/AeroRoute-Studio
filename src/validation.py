from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional, Tuple

from src.capabilities import ALGORITHM_REGISTRY, CompatibilityResult
from src.graph import GraphContext
from src.schema import RouteSolution

OptimalityStatus = Literal["optimal", "pareto_optimal", "approximate", "feasible", "heuristic", "infeasible"]


@dataclass
class ValidationReport:
    is_feasible: bool
    violations: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def _merge_unique(existing: List[str], extra: List[str]) -> List[str]:
    seen = set(existing)
    out = list(existing)
    for item in extra:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _validate_edges_and_turns(ctx: GraphContext, path_ids: List[str], prefix: str = "") -> List[str]:
    violations: List[str] = []
    if len(path_ids) < 2:
        return violations

    indices = [ctx.id_to_idx[nid] for nid in path_ids if nid in ctx.id_to_idx]
    if len(indices) != len(path_ids):
        violations.append(f"{prefix}Unknown node ID in route")
        return violations

    for i in range(len(indices) - 1):
        u, v = indices[i], indices[i + 1]
        if u == v:
            continue
        em = ctx.get_edge(u, v)
        if em.blocked:
            violations.append(f"{prefix}Blocked or missing corridor used: {ctx.nodes[u].name} -> {ctx.nodes[v].name}")
        if i >= 1:
            allowed, _ = ctx.check_turn(indices[i - 1], u, v)
            if not allowed:
                violations.append(f"{prefix}Prohibited turn/U-turn at {ctx.nodes[u].name}")
    return violations


def validate_solution(
    ctx: GraphContext,
    sol: RouteSolution,
    compat: Optional[CompatibilityResult] = None,
) -> ValidationReport:
    """Independently verify route feasibility against graph, constraints, P&D pairs, and fleet bounds."""
    eps = ctx.solver_settings.time_window_eps
    violations: List[str] = []
    warnings: List[str] = list(compat.warnings) if compat else []

    if ctx.n == 0:
        return ValidationReport(is_feasible=False, violations=["Empty scenario graph"], warnings=warnings)

    if not sol.path_ids and not sol.vehicle_routes:
        return ValidationReport(is_feasible=False, violations=["Empty route solution"], warnings=warnings)

    c = ctx.constraints
    if c.mode == "point_to_point":
        if sol.path_ids[0] != ctx.origin_id:
            violations.append(f"Route does not start at origin '{ctx.origin_id}'")
        if sol.path_ids[-1] != ctx.destination_id:
            violations.append(f"Destination '{ctx.destination_id}' unreachable")
        violations.extend(_validate_edges_and_turns(ctx, sol.path_ids))
        if c.enforce_time_windows:
            for st in sol.schedule:
                if st.window_violated:
                    violations.append(
                        f"Time window missed at {st.node_name} (arrived {st.arrival_time + st.wait_time:.2f}h > {st.tw_end:.2f}h)"
                    )
        if c.enforce_capacity and sol.total_load > ctx.capacity + eps:
            violations.append(f"Capacity exceeded: {sol.total_load:.1f} > {ctx.capacity:.1f}")
    else:
        expected_end = ctx.destination_id if ctx.has_fixed_dest else None
        required_ids = {ctx.nodes[i].id for i in ctx.service_indices}
        served_positions: Dict[str, Tuple[int, int]] = {}  # node_id -> (vehicle_id, step_order)

        if sol.vehicle_routes:
            for vr in sol.vehicle_routes:
                prefix = f"[V{vr.vehicle_id}] "
                if not vr.path_ids:
                    continue
                if vr.path_ids[0] != vr.depot_id:
                    violations.append(f"{prefix}Route does not start at depot '{vr.depot_id}'")
                req_end = expected_end or vr.depot_id
                if vr.path_ids[-1] != req_end:
                    violations.append(f"{prefix}Route must end at '{req_end}', got '{vr.path_ids[-1]}'")
                violations.extend(_validate_edges_and_turns(ctx, vr.path_ids, prefix=prefix))

                cap_lim = vr.capacity_limit if vr.capacity_limit is not None else ctx.get_vehicle_capacity(vr.vehicle_id)
                if c.enforce_capacity and vr.total_load > cap_lim + eps:
                    violations.append(f"{prefix}Capacity exceeded: {vr.total_load:.1f} > {cap_lim:.1f}")
                if c.vehicle_shift_hours is not None and vr.total_time > c.vehicle_shift_hours + eps:
                    violations.append(f"{prefix}Shift exceeded: {vr.total_time:.2f}h > {c.vehicle_shift_hours:.2f}h")

                for step_i, st in enumerate(vr.schedule):
                    if c.enforce_time_windows and st.window_violated:
                        violations.append(
                            f"{prefix}Time window missed at {st.node_name} (> {st.tw_end:.2f}h)"
                        )
                    if st.stop_role == "serve" and st.node_id not in served_positions:
                        served_positions[st.node_id] = (vr.vehicle_id, step_i)
                # Fallback if schedule omitted stop_role markers
                if not vr.schedule:
                    for step_i, nid in enumerate(vr.path_ids):
                        if nid not in served_positions:
                            served_positions[nid] = (vr.vehicle_id, step_i)
        else:
            if sol.path_ids[0] != ctx.origin_id:
                violations.append(f"Tour does not start at depot '{ctx.origin_id}'")
            req_end = expected_end or ctx.origin_id
            if sol.path_ids[-1] != req_end:
                violations.append(f"Tour must end at '{req_end}', got '{sol.path_ids[-1]}'")
            violations.extend(_validate_edges_and_turns(ctx, sol.path_ids))
            if c.enforce_capacity and sol.total_load > ctx.capacity + eps:
                violations.append(f"Capacity exceeded: {sol.total_load:.1f} > {ctx.capacity:.1f}")
            if c.vehicle_shift_hours is not None and sol.total_time > c.vehicle_shift_hours + eps:
                violations.append(f"Shift exceeded: {sol.total_time:.2f}h > {c.vehicle_shift_hours:.2f}h")
            for step_i, st in enumerate(sol.schedule):
                if c.enforce_time_windows and st.window_violated:
                    violations.append(f"Time window missed at {st.node_name} (> {st.tw_end:.2f}h)")
                if st.stop_role == "serve" and st.node_id not in served_positions:
                    served_positions[st.node_id] = (1, step_i)

        missing_stops = [nid for nid in required_ids if nid not in served_positions]
        if missing_stops:
            sample = ", ".join(sorted(missing_stops)[:3])
            suffix = f" (+{len(missing_stops) - 3} more)" if len(missing_stops) > 3 else ""
            violations.append(f"Unserved required stop(s): {sample}{suffix}")

        # Pickup & Delivery precedence: must appear on same vehicle with pickup strictly before delivery
        for pair in c.pickup_delivery_pairs:
            if len(pair) != 2:
                continue
            p_id, d_id = pair[0], pair[1]
            p_loc = served_positions.get(p_id)
            d_loc = served_positions.get(d_id)
            if p_loc is None or d_loc is None:
                violations.append(f"Pickup-Delivery pair ({p_id} -> {d_id}) incomplete")
            elif p_loc[0] != d_loc[0]:
                violations.append(
                    f"Pickup-Delivery pair ({p_id} -> {d_id}) split across V{p_loc[0]} and V{d_loc[0]}"
                )
            elif p_loc[1] >= d_loc[1]:
                violations.append(
                    f"Pickup-Delivery precedence violated: {p_id} must precede {d_id} on V{p_loc[0]}"
                )

    # Fleet-wide / Route-wide global bounds
    if c.max_budget is not None and sol.total_cost > c.max_budget + eps:
        violations.append(f"Budget exceeded: {sol.total_cost:.1f} > {c.max_budget:.1f}")
    if c.max_risk is not None and sol.cumulative_risk > c.max_risk + eps:
        violations.append(f"Risk threshold exceeded: {sol.cumulative_risk:.1f} > {c.max_risk:.1f}")
    if c.max_stops is not None:
        max_leg_count = max(
            [max(0, len(vr.path_ids) - 1) for vr in sol.vehicle_routes]
            if sol.vehicle_routes
            else [max(0, len(sol.path_ids) - 1)]
        )
        if max_leg_count > c.max_stops:
            violations.append(f"Max stops exceeded: {max_leg_count} > {c.max_stops}")

    # Preserve any solver-detected violations (e.g., negative cycles or fallback notes)
    merged_violations = _merge_unique(list(sol.violations), violations)
    is_feasible = sol.is_feasible and (len(merged_violations) == 0)
    return ValidationReport(is_feasible=is_feasible, violations=merged_violations, warnings=warnings)


def classify_optimality_status(
    sol: RouteSolution,
    compat: Optional[CompatibilityResult] = None,
) -> OptimalityStatus:
    """Distinguish mathematically optimal, pareto-optimal, approximate, heuristic, and infeasible outputs."""
    if not sol.is_feasible:
        return "infeasible"

    # Never report a solver as mathematically optimal when running under incompatible assumptions
    if compat and not compat.compatible:
        return "approximate"

    # Brute force delegated to SA for N > brute_force_max_nodes is heuristic, not exact
    if sol.algorithm == "brute_force" and "Delegated to SA" in (sol.display_name or ""):
        return "heuristic"

    spec = ALGORITHM_REGISTRY.get(sol.algorithm)
    if spec is None:
        return "feasible"
    if spec.guarantee == "exact":
        return "optimal"
    if spec.guarantee == "pareto_exact":
        return "pareto_optimal"
    if spec.guarantee == "bounded_approx":
        return "approximate"
    return "heuristic"


def apply_validation(
    ctx: GraphContext,
    sol: RouteSolution,
    compat: Optional[CompatibilityResult] = None,
) -> RouteSolution:
    report = validate_solution(ctx, sol, compat=compat)
    sol.is_feasible = report.is_feasible
    sol.violations = report.violations
    if report.warnings:
        sol.capability_warnings = _merge_unique(list(sol.capability_warnings), report.warnings)
    if compat and not compat.compatible:
        sol.capability_warnings = _merge_unique(list(sol.capability_warnings), compat.reasons)
    sol.optimality_status = classify_optimality_status(sol, compat=compat)
    return sol
