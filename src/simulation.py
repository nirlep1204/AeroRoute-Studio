import heapq
import math
import random
from typing import Dict, List, Literal, Optional, Tuple

from src.config import SolverSettings
from src.graph import GraphContext
from src.schema import (
    CongestionComparisonResponse,
    CongestionEdgeStat,
    CoverageNodeStatus,
    CoverageResponse,
    DynamicIncident,
    DynamicSimulationResponse,
    DynamicTimelineFrame,
    FacilityPlacement,
    ReliabilityCandidate,
    ReliabilityResponse,
    RouteSolution,
    Scenario,
)
from src.solvers.pathfinding import solve_astar, solve_dijkstra, solve_yens_k_shortest


def _bpr_time(t_free: float, flow: float, capacity: float, alpha: float = 0.15, beta: float = 4.0) -> float:
    cap = max(1.0, capacity)
    return t_free * (1.0 + alpha * ((flow / cap) ** beta))


def _bpr_marginal_time(t_free: float, flow: float, capacity: float, alpha: float = 0.15, beta: float = 4.0) -> float:
    """Marginal social cost t(f) + f * dt/df = t_free * (1 + alpha*(beta+1)*(f/cap)^beta)."""
    cap = max(1.0, capacity)
    return t_free * (1.0 + alpha * (beta + 1.0) * ((flow / cap) ** beta))


def run_dynamic_simulation(
    scenario: Scenario,
    ctx: GraphContext,
    incidents: List[DynamicIncident],
    solver_settings: SolverSettings,
    algorithm: str = "astar",
) -> DynamicSimulationResponse:
    """Event-driven vehicle simulation that triggers online replanning upon mid-route incidents."""
    work_scenario = scenario.model_copy(deep=True)
    work_constraints = ctx.constraints.model_copy(deep=True)

    solver_fn = solve_dijkstra if algorithm == "dijkstra" else solve_astar
    initial_sol: RouteSolution = solver_fn(ctx)
    initial_path = list(initial_sol.path_ids)

    frames: List[DynamicTimelineFrame] = []
    if len(initial_path) < 2:
        n0 = ctx.nodes[ctx.origin_idx]
        frames.append(
            DynamicTimelineFrame(
                step=0,
                sim_hour=ctx.start_time,
                current_node_id=n0.id,
                current_node_name=n0.name,
                x=n0.x,
                y=n0.y,
                remaining_path_ids=initial_path,
                event_note="Single-node / unreachable initial route.",
            )
        )
        return DynamicSimulationResponse(
            scenario_id=scenario.id,
            initial_path_ids=initial_path,
            final_executed_path_ids=initial_path,
            static_expected_time_h=initial_sol.total_time,
            dynamic_actual_time_h=0.0,
            dynamic_total_distance=0.0,
            dynamic_total_cost=0.0,
            replans_count=0,
            reached_destination=n0.id == ctx.destination_id,
            frames=frames,
        )

    sim_hour = ctx.start_time
    cum_dist = 0.0
    cum_cost = 0.0
    curr_path = list(initial_path)
    executed_path = [curr_path[0]]
    triggered_keys = set()
    active_labels: List[str] = []
    replans = 0
    step_num = 0
    curr_ctx = ctx
    dest_id = ctx.destination_id

    start_node = curr_ctx.nodes[curr_ctx.id_to_idx[curr_path[0]]]
    frames.append(
        DynamicTimelineFrame(
            step=step_num,
            sim_hour=round(sim_hour, 3),
            current_node_id=start_node.id,
            current_node_name=start_node.name,
            next_node_id=curr_path[1] if len(curr_path) > 1 else None,
            x=start_node.x,
            y=start_node.y,
            remaining_path_ids=list(curr_path),
            event_note=f"Dispatch departed {start_node.name} at {sim_hour:.2f}h.",
        )
    )

    guard = 0
    while len(curr_path) > 1 and guard < max(30, ctx.n * 4):
        guard += 1
        step_num += 1
        u_id, v_id = curr_path[0], curr_path[1]
        u_idx, v_idx = curr_ctx.id_to_idx[u_id], curr_ctx.id_to_idx[v_id]
        em = curr_ctx.get_edge(u_idx, v_idx)

        leg_time = curr_ctx.get_edge_travel_time(u_idx, v_idx, sim_hour)
        next_hour = sim_hour + leg_time
        cum_dist += em.distance
        cum_cost += em.cost
        sim_hour = next_hour

        executed_path.append(v_id)
        curr_path = curr_path[1:]
        v_node = curr_ctx.nodes[v_idx]

        # Activate any incident whose trigger_hour has arrived
        newly_hit = False
        notes: List[str] = [f"Arrived at {v_node.name} (+{leg_time * 60:.1f} min)."]
        for idx, inc in enumerate(incidents):
            inc_key = (idx, inc.edge_source, inc.edge_target)
            if inc_key in triggered_keys:
                continue
            if sim_hour >= inc.trigger_hour - 1e-6:
                triggered_keys.add(inc_key)
                newly_hit = True
                active_labels.append(f"{inc.label} ({inc.edge_source}->{inc.edge_target})")
                if inc.kind == "block":
                    work_constraints.blocked_edges.append([inc.edge_source, inc.edge_target])
                    notes.append(f"Incident active: {inc.label} BLOCKED {inc.edge_source}->{inc.edge_target}.")
                else:
                    for edge in work_scenario.edges:
                        if {edge.source, edge.target} == {inc.edge_source, inc.edge_target}:
                            edge.traffic_factor = max(0.5, edge.traffic_factor * inc.traffic_multiplier)
                    notes.append(
                        f"Incident active: {inc.label} slowdown x{inc.traffic_multiplier:.1f} on {inc.edge_source}->{inc.edge_target}."
                    )

        replan_flag = False
        replan_blocked = False
        if newly_hit and v_id != dest_id:
            # Rebuild context from current position & current clock time and replan
            replan_constraints = work_constraints.model_copy(
                update={"origin_id": v_id, "start_time": sim_hour}
            )
            curr_ctx = GraphContext(work_scenario, replan_constraints, solver_settings)
            new_sol = solver_fn(curr_ctx)
            if new_sol.is_feasible and len(new_sol.path_ids) >= 2:
                if new_sol.path_ids != curr_path:
                    replans += 1
                    replan_flag = True
                curr_path = list(new_sol.path_ids)
                notes.append(f"Replan triggered (#{replans}) via {' -> '.join(new_sol.path_names[:4])}.")
            else:
                # No feasible detour exists around newly blocked edges — halt safely instead of driving through obstacles
                replan_blocked = True
                curr_path = [v_id]
                notes.append("Route blocked — no feasible detour to destination.")

        frames.append(
            DynamicTimelineFrame(
                step=step_num,
                sim_hour=round(sim_hour, 3),
                current_node_id=v_node.id,
                current_node_name=v_node.name,
                next_node_id=curr_path[1] if len(curr_path) > 1 else None,
                x=v_node.x,
                y=v_node.y,
                remaining_path_ids=list(curr_path),
                active_incidents=list(active_labels),
                replan_triggered=replan_flag,
                event_note=" ".join(notes),
                cumulative_distance=round(cum_dist, 3),
                cumulative_cost=round(cum_cost, 2),
                cumulative_time_h=round(sim_hour - ctx.start_time, 3),
            )
        )
        if v_id == dest_id or replan_blocked:
            break

    return DynamicSimulationResponse(
        scenario_id=scenario.id,
        initial_path_ids=initial_path,
        final_executed_path_ids=executed_path,
        static_expected_time_h=round(initial_sol.total_time, 3),
        dynamic_actual_time_h=round(sim_hour - ctx.start_time, 3),
        dynamic_total_distance=round(cum_dist, 3),
        dynamic_total_cost=round(cum_cost, 2),
        replans_count=replans,
        reached_destination=(executed_path[-1] == dest_id),
        frames=frames,
    )


def _shortest_path_cost_dict(
    ctx: GraphContext,
    edge_weight_fn,
    start: int,
    goal: int,
) -> List[int]:
    dist = {start: 0.0}
    parent: Dict[int, Optional[int]] = {start: None}
    pq: List[Tuple[float, int]] = [(0.0, start)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == goal:
            break
        if d > dist.get(u, float("inf")) + 1e-12:
            continue
        for v in ctx.adj[u]:
            em = ctx.get_edge(u, v)
            if em.blocked:
                continue
            w = edge_weight_fn(u, v, em)
            nd = d + w
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                parent[v] = u
                heapq.heappush(pq, (nd, v))
    if goal not in parent:
        return []
    path: List[int] = []
    cur: Optional[int] = goal
    while cur is not None:
        path.append(cur)
        cur = parent[cur]
    path.reverse()
    return path


def run_bpr_congestion_simulation(
    scenario: Scenario,
    ctx: GraphContext,
    solver_settings: SolverSettings,
    num_vehicles: int = 30,
    close_edges: Optional[List[List[str]]] = None,
) -> CongestionComparisonResponse:
    """Compare Selfish User Equilibrium vs System-Optimal BPR traffic assignment."""
    if close_edges:
        merged_blocked = list(ctx.constraints.blocked_edges) + list(close_edges)
        c2 = ctx.constraints.model_copy(update={"blocked_edges": merged_blocked})
        work_ctx = GraphContext(scenario, c2, solver_settings)
    else:
        work_ctx = ctx

    n_veh = max(1, min(300, num_vehicles))
    s_idx, g_idx = work_ctx.origin_idx, work_ctx.dest_idx

    def simulate_regime(marginal: bool) -> Tuple[Dict[Tuple[int, int], int], float]:
        flows: Dict[Tuple[int, int], int] = {}
        # Assign vehicles in waves/single units using current BPR flows
        for _ in range(n_veh):
            def weight_fn(u: int, v: int, em, _m=marginal, _f=flows) -> float:
                cur = float(_f.get((u, v), 0))
                if _m:
                    return _bpr_marginal_time(em.travel_time, cur, em.road_capacity)
                return _bpr_time(em.travel_time, cur, em.road_capacity)

            path = _shortest_path_cost_dict(work_ctx, weight_fn, s_idx, g_idx)
            if len(path) < 2:
                break
            for i in range(len(path) - 1):
                u, v = path[i], path[i + 1]
                flows[(u, v)] = flows.get((u, v), 0) + 1
                if not work_ctx.explicit_edges.get((u, v)) or not work_ctx.explicit_edges[(u, v)].one_way:
                    flows[(v, u)] = flows.get((v, u), 0) + 1

        # Evaluate realized average travel time across vehicles along used edges
        total_vht = 0.0
        seen_undir = set()
        for (u, v), f in flows.items():
            key = (min(u, v), max(u, v))
            edge_obj = work_ctx.explicit_edges.get((u, v))
            if not (edge_obj and edge_obj.one_way):
                if key in seen_undir:
                    continue
                seen_undir.add(key)
            em = work_ctx.get_edge(u, v)
            t_bpr = _bpr_time(em.travel_time, float(f), em.road_capacity)
            total_vht += t_bpr * f
        avg_min = (total_vht / max(1, n_veh)) * 60.0
        return flows, avg_min

    selfish_flows, selfish_avg = simulate_regime(marginal=False)
    optimal_flows, optimal_avg = simulate_regime(marginal=True)

    edge_stats: List[CongestionEdgeStat] = []
    seen_edges = set()
    max_s_vc = 0.0
    max_o_vc = 0.0
    bottleneck_name: Optional[str] = None
    best_bottleneck_vc = -1.0

    for (u, v), em in work_ctx.edge_metrics.items():
        if em.blocked:
            continue
        edge_obj = work_ctx.explicit_edges.get((u, v))
        is_oneway = bool(edge_obj and edge_obj.one_way)
        dedup_key = (u, v) if is_oneway else (min(u, v), max(u, v))
        if dedup_key in seen_edges:
            continue
        seen_edges.add(dedup_key)

        sf = selfish_flows.get((u, v), 0)
        of = optimal_flows.get((u, v), 0)
        if sf == 0 and of == 0 and work_ctx.n > 20:
            continue
        cap = max(1.0, em.road_capacity)
        s_vc = sf / cap
        o_vc = of / cap
        max_s_vc = max(max_s_vc, s_vc)
        max_o_vc = max(max_o_vc, o_vc)
        s_t_min = _bpr_time(em.travel_time, float(sf), cap) * 60.0
        o_t_min = _bpr_time(em.travel_time, float(of), cap) * 60.0
        e_name = (
            edge_obj.name
            if (edge_obj and edge_obj.name)
            else f"{work_ctx.nodes[u].name}-{work_ctx.nodes[v].name}"
        )
        if s_vc > best_bottleneck_vc:
            best_bottleneck_vc = s_vc
            bottleneck_name = e_name
        edge_stats.append(
            CongestionEdgeStat(
                source_id=work_ctx.nodes[u].id,
                target_id=work_ctx.nodes[v].id,
                edge_name=e_name,
                road_type=em.road_type,
                capacity=cap,
                selfish_flow=sf,
                selfish_vc_ratio=round(s_vc, 2),
                selfish_time_min=round(s_t_min, 2),
                optimal_flow=of,
                optimal_vc_ratio=round(o_vc, 2),
                optimal_time_min=round(o_t_min, 2),
            )
        )

    edge_stats.sort(key=lambda e: e.selfish_vc_ratio, reverse=True)
    savings_pct = ((selfish_avg - optimal_avg) / max(1e-6, selfish_avg)) * 100.0
    return CongestionComparisonResponse(
        scenario_id=scenario.id,
        num_vehicles=n_veh,
        selfish_avg_time_min=round(selfish_avg, 2),
        optimal_avg_time_min=round(optimal_avg, 2),
        system_savings_pct=round(savings_pct, 2),
        selfish_max_vc=round(max_s_vc, 2),
        optimal_max_vc=round(max_o_vc, 2),
        bottleneck_edge=bottleneck_name,
        edge_stats=edge_stats[:20],
    )


def run_reliability_analysis(
    ctx: GraphContext,
    sla_minutes: float = 12.0,
    num_samples: int = 400,
    seed: int = 42,
) -> ReliabilityResponse:
    """Monte Carlo & CVaR-95 reliability analysis across diverse candidate routes."""
    rng = random.Random(seed)
    k_sols = solve_yens_k_shortest(ctx, k=4)
    if not k_sols:
        k_sols = [solve_dijkstra(ctx)]

    # Also add safest-priority route if distinct
    safest_c = ctx.constraints.model_copy(
        update={"priority": "risk", "weight_cost": 0.0, "weight_time": 0.1, "weight_risk": 0.9}
    )
    safest_ctx = GraphContext(ctx.scenario, safest_c, ctx.solver_settings)
    safest_sol = solve_dijkstra(safest_ctx)
    seen_paths = {tuple(s.path_ids) for s in k_sols}
    if len(safest_sol.path_ids) >= 2 and tuple(safest_sol.path_ids) not in seen_paths:
        k_sols.append(safest_sol)

    n_mc = max(50, min(2000, num_samples))
    candidates: List[ReliabilityCandidate] = []

    for idx, sol in enumerate(k_sols, start=1):
        p_ids = sol.path_ids
        if len(p_ids) < 2:
            continue
        node_indices = [ctx.id_to_idx[nid] for nid in p_ids]
        leg_means: List[float] = []
        leg_stds: List[float] = []
        for i in range(len(node_indices) - 1):
            u, v = node_indices[i], node_indices[i + 1]
            em = ctx.get_edge(u, v)
            mean_min = em.travel_time * 60.0
            # Higher uncertainty on arterial/bridge/traffic/high-risk roads unless explicit std provided
            std_min = (
                em.travel_time_std * 60.0
                if em.travel_time_std > 0
                else mean_min * (0.10 + 0.06 * max(0.0, em.traffic_factor - 1.0) + 0.015 * em.edge_risk)
            )
            leg_means.append(mean_min)
            leg_stds.append(max(0.05, std_min))

        samples: List[float] = []
        for _ in range(n_mc):
            tot = 0.0
            for m, s in zip(leg_means, leg_stds, strict=True):
                # Clipped positive Gaussian shock
                tot += max(m * 0.65, rng.gauss(m, s))
            samples.append(tot)

        samples.sort()
        mean_v = sum(samples) / n_mc
        var_v = sum((x - mean_v) ** 2 for x in samples) / n_mc
        std_v = math.sqrt(var_v)
        p95_idx = min(n_mc - 1, int(0.95 * n_mc))
        p95_v = samples[p95_idx]
        tail = samples[p95_idx:]
        cvar_v = sum(tail) / max(1, len(tail))
        prob_sla = sum(1 for x in samples if x <= sla_minutes) / n_mc

        candidates.append(
            ReliabilityCandidate(
                label=f"Option-{idx} ({sol.display_name.split()[0]})",
                path_ids=sol.path_ids,
                path_names=sol.path_names,
                mean_time_min=round(mean_v, 2),
                std_time_min=round(std_v, 2),
                p95_time_min=round(p95_v, 2),
                cvar_95_min=round(cvar_v, 2),
                prob_within_sla=round(prob_sla, 3),
                total_cost=sol.total_cost,
                cumulative_risk=sol.cumulative_risk,
            )
        )

    if not candidates:
        return ReliabilityResponse(
            scenario_id=ctx.scenario.id,
            sla_minutes=sla_minutes,
            num_samples=n_mc,
            best_expected_label="None",
            best_reliable_label="None",
            candidates=[],
        )

    best_exp = min(candidates, key=lambda c: c.mean_time_min).label
    best_rel = max(candidates, key=lambda c: (c.prob_within_sla, -c.cvar_95_min)).label
    return ReliabilityResponse(
        scenario_id=ctx.scenario.id,
        sla_minutes=sla_minutes,
        num_samples=n_mc,
        best_expected_label=best_exp,
        best_reliable_label=best_rel,
        candidates=candidates,
    )


def run_coverage_analysis(
    ctx: GraphContext,
    sla_minutes: float = 8.0,
    max_new_stations: int = 2,
    station_ids: Optional[List[str]] = None,
) -> CoverageResponse:
    """Hospital / ambulance response-time isochrones & greedy Max-Coverage station siting."""
    n = ctx.n
    # All-pairs travel time matrix in minutes
    tt_min = [[float("inf")] * n for _ in range(n)]
    for src in range(n):
        tt_min[src][src] = 0.0
        pq: List[Tuple[float, int]] = [(0.0, src)]
        while pq:
            d, u = heapq.heappop(pq)
            if d > tt_min[src][u] + 1e-12:
                continue
            for v in ctx.adj[u]:
                em = ctx.get_edge(u, v)
                if em.blocked:
                    continue
                nd = d + em.travel_time * 60.0
                if nd < tt_min[src][v]:
                    tt_min[src][v] = nd
                    heapq.heappush(pq, (nd, v))

    # Default stations: origin hub + any critical/hub hospital/depot nodes named or typed critical/hub
    existing: List[int] = []
    if station_ids:
        for sid in station_ids:
            if sid in ctx.id_to_idx:
                existing.append(ctx.id_to_idx[sid])
    if not existing:
        for i, node in enumerate(ctx.nodes):
            if i == ctx.origin_idx or node.node_type == "critical":
                existing.append(i)
    if not existing:
        existing = [ctx.origin_idx]

    def nearest_station(active_stations: List[int], target: int) -> Tuple[float, int]:
        best_t = float("inf")
        best_s = active_stations[0]
        for s in active_stations:
            # Bidirectional minimum so ambulances dispatch from station s -> target
            if tt_min[s][target] < best_t:
                best_t = tt_min[s][target]
                best_s = s
        return best_t, best_s

    covered_base = sum(1 for j in range(n) if nearest_station(existing, j)[0] <= sla_minutes)
    baseline_pct = (covered_base / max(1, n)) * 100.0

    # Greedy max-coverage + p-median tie-break over candidate junctions
    chosen_stations = list(existing)
    placements: List[FacilityPlacement] = []
    for _ in range(max(0, min(5, max_new_stations))):
        cur_covered = {j for j in range(n) if nearest_station(chosen_stations, j)[0] <= sla_minutes}
        best_cand: Optional[int] = None
        best_gain = -1
        best_total_resp = float("inf")

        for cand in range(n):
            if cand in chosen_stations:
                continue
            new_cov = {j for j in range(n) if tt_min[cand][j] <= sla_minutes} - cur_covered
            tot_resp = sum(min(nearest_station(chosen_stations, j)[0], tt_min[cand][j]) for j in range(n) if tt_min[cand][j] < float("inf"))
            gain = len(new_cov)
            if gain > best_gain or (gain == best_gain and tot_resp < best_total_resp):
                best_gain = gain
                best_total_resp = tot_resp
                best_cand = cand

        if best_cand is None or len(cur_covered) == n:
            break
        chosen_stations.append(best_cand)
        new_cov_cnt = sum(1 for j in range(n) if nearest_station(chosen_stations, j)[0] <= sla_minutes)
        cn = ctx.nodes[best_cand]
        placements.append(
            FacilityPlacement(
                node_id=cn.id,
                node_name=cn.name,
                x=cn.x,
                y=cn.y,
                newly_covered_count=best_gain,
                cumulative_coverage_pct=round((new_cov_cnt / max(1, n)) * 100.0, 1),
            )
        )

    statuses: List[CoverageNodeStatus] = []
    underserved: List[str] = []
    for j, node in enumerate(ctx.nodes):
        best_t, best_s = nearest_station(existing, j)
        band: Literal["fast", "within_sla", "exceeds_sla"]
        if best_t > sla_minutes:
            underserved.append(node.id)
            band = "exceeds_sla"
        elif best_t <= sla_minutes * 0.5:
            band = "fast"
        else:
            band = "within_sla"
        statuses.append(
            CoverageNodeStatus(
                node_id=node.id,
                node_name=node.name,
                x=node.x,
                y=node.y,
                min_response_min=round(best_t if best_t < float("inf") else 999.0, 2),
                nearest_station_id=ctx.nodes[best_s].id,
                band=band,
            )
        )

    improved_pct = placements[-1].cumulative_coverage_pct if placements else round(baseline_pct, 1)
    return CoverageResponse(
        scenario_id=ctx.scenario.id,
        sla_minutes=sla_minutes,
        existing_stations=[ctx.nodes[i].id for i in existing],
        baseline_coverage_pct=round(baseline_pct, 1),
        improved_coverage_pct=improved_pct,
        underserved_node_ids=underserved,
        recommended_stations=placements,
        node_statuses=statuses,
    )
