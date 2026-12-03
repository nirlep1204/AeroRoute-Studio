import heapq
import time
from typing import Dict, List, Optional, Tuple

from src.graph import GraphContext
from src.schema import ParetoPoint, RouteSolution, SearchTrace


def _edge_weight(
    ctx: GraphContext,
    u: int,
    v: int,
    step_idx: int,
    weights: Tuple[float, float, float],
) -> float:
    edge = ctx.get_edge(u, v)
    if edge.blocked:
        return float("inf")
    w_c, w_t, w_r = weights
    w_sum = max(1e-9, w_c + w_t + w_r)
    nw_c, nw_t, nw_r = w_c / w_sum, w_t / w_sum, w_r / w_sum

    node = ctx.nodes[v]
    node_risk = node.risk * max(1, step_idx) if v != ctx.origin_idx else 0.0
    norm_c = edge.cost / ctx.ref_cost
    norm_t = (edge.travel_time + node.service_time) / ctx.ref_time
    norm_r = (node_risk + edge.edge_risk) / ctx.ref_risk
    return nw_c * norm_c + nw_t * norm_t + nw_r * norm_r


def solve_dijkstra(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    start = ctx.origin_idx
    goal = ctx.dest_idx

    dist: Dict[int, float] = {start: 0.0}
    parent: Dict[int, Optional[int]] = {start: None}
    steps: Dict[int, int] = {start: 0}
    pq: List[Tuple[float, int]] = [(0.0, start)]
    visited_order: List[str] = []
    frontier_history: List[List[str]] = []
    visited_set = set()

    while pq:
        d, u = heapq.heappop(pq)
        if u in visited_set:
            continue
        visited_set.add(u)
        visited_order.append(ctx.nodes[u].id)
        frontier_history.append([ctx.nodes[item[1]].id for item in pq[:12]])

        if u == goal:
            break

        for v in ctx.adj[u]:
            if v in visited_set:
                continue
            w = _edge_weight(ctx, u, v, steps[u] + 1, weights)
            if w == float("inf"):
                continue
            nd = d + w
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                parent[v] = u
                steps[v] = steps[u] + 1
                heapq.heappush(pq, (nd, v))

    path_indices = _reconstruct_path(parent, start, goal)
    ev = ctx.evaluate_path(path_indices, mode="point_to_point", override_weights=weights)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    return RouteSolution(
        algorithm="dijkstra",
        display_name="Dijkstra Shortest Path",
        mode="point_to_point",
        path_ids=[ctx.nodes[i].id for i in path_indices],
        path_names=[ctx.nodes[i].name for i in path_indices],
        total_distance=ev["total_distance"],
        total_time=ev["total_time"],
        total_cost=ev["total_cost"],
        cumulative_risk=ev["cumulative_risk"],
        total_load=ev["total_load"],
        objective_score=ev["objective_score"],
        runtime_ms=round(elapsed_ms, 3),
        is_feasible=ev["is_feasible"] and bool(path_indices) and path_indices[-1] == goal,
        violations=ev["violations"] if path_indices and path_indices[-1] == goal else ["No feasible path to destination"],
        schedule=ev["schedule"],
        search_trace=SearchTrace(visited_order=visited_order, frontier_history=frontier_history),
    )


def solve_astar(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    w_c, w_t, w_r = weights
    w_sum = max(1e-9, w_c + w_t + w_r)
    nw_c, nw_t = w_c / w_sum, w_t / w_sum

    start = ctx.origin_idx
    goal = ctx.dest_idx

    def heuristic(u: int) -> float:
        d = ctx.dist_matrix[u][goal]
        min_cost = (d * ctx.cost_per_dist * 0.75) / ctx.ref_cost
        min_time = (d / max(0.1, ctx.speed)) / ctx.ref_time
        return nw_c * min_cost + nw_t * min_time

    g_score: Dict[int, float] = {start: 0.0}
    parent: Dict[int, Optional[int]] = {start: None}
    steps: Dict[int, int] = {start: 0}
    pq: List[Tuple[float, int]] = [(heuristic(start), start)]
    visited_order: List[str] = []
    frontier_history: List[List[str]] = []
    closed_set = set()

    while pq:
        _, u = heapq.heappop(pq)
        if u in closed_set:
            continue
        closed_set.add(u)
        visited_order.append(ctx.nodes[u].id)
        frontier_history.append([ctx.nodes[item[1]].id for item in pq[:12]])

        if u == goal:
            break

        for v in ctx.adj[u]:
            if v in closed_set:
                continue
            w = _edge_weight(ctx, u, v, steps[u] + 1, weights)
            if w == float("inf"):
                continue
            tentative_g = g_score[u] + w
            if tentative_g < g_score.get(v, float("inf")):
                parent[v] = u
                g_score[v] = tentative_g
                steps[v] = steps[u] + 1
                heapq.heappush(pq, (tentative_g + heuristic(v), v))

    path_indices = _reconstruct_path(parent, start, goal)
    ev = ctx.evaluate_path(path_indices, mode="point_to_point", override_weights=weights)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    return RouteSolution(
        algorithm="astar",
        display_name="A* Informed Search",
        mode="point_to_point",
        path_ids=[ctx.nodes[i].id for i in path_indices],
        path_names=[ctx.nodes[i].name for i in path_indices],
        total_distance=ev["total_distance"],
        total_time=ev["total_time"],
        total_cost=ev["total_cost"],
        cumulative_risk=ev["cumulative_risk"],
        total_load=ev["total_load"],
        objective_score=ev["objective_score"],
        runtime_ms=round(elapsed_ms, 3),
        is_feasible=ev["is_feasible"] and bool(path_indices) and path_indices[-1] == goal,
        violations=ev["violations"] if path_indices and path_indices[-1] == goal else ["No feasible path to destination"],
        schedule=ev["schedule"],
        search_trace=SearchTrace(visited_order=visited_order, frontier_history=frontier_history),
    )


def solve_constrained_pareto(ctx: GraphContext) -> Tuple[RouteSolution, List[ParetoPoint]]:
    t0 = time.perf_counter()
    start = ctx.origin_idx
    goal = ctx.dest_idx
    max_stops = ctx.constraints.max_stops if ctx.constraints.max_stops is not None else min(ctx.n, 8)
    max_budget = ctx.constraints.max_budget if ctx.constraints.max_budget is not None else float("inf")
    max_risk = ctx.constraints.max_risk if ctx.constraints.max_risk is not None else float("inf")

    labels_per_node: Dict[int, List[Tuple[float, float, float, float, List[int]]]] = {
        i: [] for i in range(ctx.n)
    }

    init_node = ctx.nodes[start]
    start_dep = ctx.start_time + init_node.service_time
    pq: List[Tuple[float, float, float, float, int, List[int]]] = [
        (0.0, 0.0, 0.0, start_dep, start, [start])
    ]
    goal_candidates: List[Tuple[float, float, float, List[int]]] = []
    visited_order: List[str] = []

    while pq:
        cost, time_elapsed, risk, curr_t, u, path = heapq.heappop(pq)
        visited_order.append(ctx.nodes[u].id)

        if u == goal:
            goal_candidates.append((cost, time_elapsed, risk, path))
            if len(goal_candidates) >= 24:
                break
            continue

        if len(path) - 1 >= max_stops:
            continue

        for v in ctx.adj[u]:
            if v in path:
                continue
            edge = ctx.get_edge(u, v)
            if edge.blocked:
                continue

            node = ctx.nodes[v]
            new_cost = cost + edge.cost
            if new_cost > max_budget:
                continue

            step_idx = len(path)
            new_risk = risk + node.risk * step_idx + edge.edge_risk
            if new_risk > max_risk:
                continue

            arrival = curr_t + edge.travel_time
            wait = max(0.0, node.tw_start - arrival) if ctx.constraints.enforce_time_windows else 0.0
            svc_start = arrival + wait
            if ctx.constraints.enforce_time_windows and svc_start > node.tw_end + 1e-6:
                continue

            new_dep = svc_start + node.service_time
            new_elapsed = new_dep - ctx.start_time

            dominated = False
            for lc, lt, lr, _, _ in labels_per_node[v]:
                if lc <= new_cost and lt <= new_elapsed and lr <= new_risk:
                    dominated = True
                    break
            if dominated:
                continue

            labels_per_node[v] = [
                lbl
                for lbl in labels_per_node[v]
                if not (new_cost <= lbl[0] and new_elapsed <= lbl[1] and new_risk <= lbl[2])
            ]
            labels_per_node[v].append((new_cost, new_elapsed, new_risk, new_dep, path + [v]))
            heapq.heappush(pq, (new_cost, new_elapsed, new_risk, new_dep, v, path + [v]))

    pareto_paths: List[Tuple[float, float, float, List[int]]] = []
    for c, t, r, p in goal_candidates:
        if not any(
            oc <= c and ot <= t and orisk <= r and (oc < c or ot < t or orisk < r)
            for oc, ot, orisk, _ in goal_candidates
        ):
            pareto_paths.append((c, t, r, p))

    if not pareto_paths:
        fallback = solve_dijkstra(ctx)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        fallback.algorithm = "pareto_constrained"
        fallback.display_name = "Constrained Pareto Label-Setting"
        fallback.runtime_ms = round(elapsed_ms, 3)
        return fallback, []

    best_sol: Optional[RouteSolution] = None
    pareto_points: List[ParetoPoint] = []
    seen_paths = set()

    for idx, (_, _, _, p_idx) in enumerate(pareto_paths):
        ptup = tuple(p_idx)
        if ptup in seen_paths:
            continue
        seen_paths.add(ptup)
        ev = ctx.evaluate_path(p_idx, mode="point_to_point")
        pareto_points.append(
            ParetoPoint(
                label=f"Pareto-{idx + 1}",
                algorithm="pareto_constrained",
                weight_cost=ctx.constraints.weight_cost,
                weight_time=ctx.constraints.weight_time,
                weight_risk=ctx.constraints.weight_risk,
                total_distance=ev["total_distance"],
                total_time=ev["total_time"],
                total_cost=ev["total_cost"],
                cumulative_risk=ev["cumulative_risk"],
                is_feasible=ev["is_feasible"],
                path_ids=[ctx.nodes[i].id for i in p_idx],
                path_names=[ctx.nodes[i].name for i in p_idx],
            )
        )
        if best_sol is None or ev["objective_score"] < best_sol.objective_score:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            best_sol = RouteSolution(
                algorithm="pareto_constrained",
                display_name="Constrained Pareto Label-Setting",
                mode="point_to_point",
                path_ids=[ctx.nodes[i].id for i in p_idx],
                path_names=[ctx.nodes[i].name for i in p_idx],
                total_distance=ev["total_distance"],
                total_time=ev["total_time"],
                total_cost=ev["total_cost"],
                cumulative_risk=ev["cumulative_risk"],
                total_load=ev["total_load"],
                objective_score=ev["objective_score"],
                runtime_ms=round(elapsed_ms, 3),
                is_feasible=ev["is_feasible"],
                violations=ev["violations"],
                schedule=ev["schedule"],
                search_trace=SearchTrace(visited_order=visited_order[:80], frontier_history=[]),
            )

    return best_sol, pareto_points


def _reconstruct_path(parent: Dict[int, Optional[int]], start: int, goal: int) -> List[int]:
    if goal not in parent:
        return [start]
    path: List[int] = []
    curr: Optional[int] = goal
    while curr is not None:
        path.append(curr)
        curr = parent.get(curr)
    path.reverse()
    return path
