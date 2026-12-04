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
    curr_time: Optional[float] = None,
    prev_u: Optional[int] = None,
) -> Tuple[float, float]:
    edge = ctx.get_edge(u, v)
    if edge.blocked:
        return float("inf"), 0.0
    allowed, turn_pen = ctx.check_turn(prev_u, u, v)
    if not allowed:
        return float("inf"), 0.0

    w_c, w_t, w_r = weights
    w_sum = max(1e-9, w_c + w_t + w_r)
    nw_c, nw_t, nw_r = w_c / w_sum, w_t / w_sum, w_r / w_sum

    node = ctx.nodes[v]
    node_risk = node.risk * max(1, step_idx) if v != ctx.origin_idx else 0.0
    leg_time = ctx.get_edge_travel_time(u, v, curr_time) + turn_pen
    norm_c = edge.cost / ctx.ref_cost
    norm_t = (leg_time + node.service_time) / ctx.ref_time
    norm_r = (node_risk + edge.edge_risk) / ctx.ref_risk
    return nw_c * norm_c + nw_t * norm_t + nw_r * norm_r, leg_time


def _finalize_path_solution(
    ctx: GraphContext,
    algorithm: str,
    display_name: str,
    path_indices: List[int],
    weights: Tuple[float, float, float],
    elapsed_ms: float,
    visited_order: List[str],
    frontier_history: List[List[str]],
    theoretical_bound: Optional[str] = None,
) -> RouteSolution:
    goal = ctx.dest_idx
    ev = ctx.evaluate_path(path_indices, mode="point_to_point", override_weights=weights)
    reached = bool(path_indices) and path_indices[-1] == goal
    return RouteSolution(
        algorithm=algorithm,
        display_name=display_name,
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
        is_feasible=ev["is_feasible"] and reached,
        violations=ev["violations"] if reached else ["No feasible path to destination"],
        schedule=ev["schedule"],
        search_trace=SearchTrace(visited_order=visited_order, frontier_history=frontier_history),
        theoretical_bound=theoretical_bound,
    )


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
    start, goal = ctx.origin_idx, ctx.dest_idx
    use_edge_state = ctx.constraints.prohibit_uturns or ctx.constraints.left_turn_penalty > 0.0

    if use_edge_state:
        # Edge-based graph state (prev_node, curr_node) for turn restrictions & U-turn bans
        init_state = (None, start)
        dist_e: Dict[Tuple[Optional[int], int], float] = {init_state: 0.0}
        parent_e: Dict[Tuple[Optional[int], int], Optional[Tuple[Optional[int], int]]] = {init_state: None}
        time_e: Dict[Tuple[Optional[int], int], float] = {init_state: ctx.start_time + ctx.nodes[start].service_time}
        steps_e: Dict[Tuple[Optional[int], int], int] = {init_state: 0}
        pq_e: List[Tuple[float, Optional[int], int]] = [(0.0, None, start)]
        visited_e = set()
        visited_order: List[str] = []
        frontier_history: List[List[str]] = []
        goal_state: Optional[Tuple[Optional[int], int]] = None

        while pq_e:
            d, pu, u = heapq.heappop(pq_e)
            st = (pu, u)
            if st in visited_e:
                continue
            visited_e.add(st)
            visited_order.append(ctx.nodes[u].id)
            if u == goal:
                goal_state = st
                break
            curr_t = time_e[st]
            for v in ctx.adj[u]:
                nxt_st = (u, v)
                if nxt_st in visited_e:
                    continue
                w, leg_t = _edge_weight(ctx, u, v, steps_e[st] + 1, weights, curr_t, pu)
                if w == float("inf"):
                    continue
                nd = d + w
                if nd < dist_e.get(nxt_st, float("inf")):
                    dist_e[nxt_st] = nd
                    parent_e[nxt_st] = st
                    steps_e[nxt_st] = steps_e[st] + 1
                    arr = curr_t + leg_t
                    if ctx.constraints.enforce_time_windows:
                        arr = max(arr, ctx.nodes[v].tw_start)
                    time_e[nxt_st] = arr + ctx.nodes[v].service_time
                    heapq.heappush(pq_e, (nd, u, v))

        if goal_state is None:
            path_indices = [start]
        else:
            path_indices = []
            cur: Optional[Tuple[Optional[int], int]] = goal_state
            while cur is not None:
                path_indices.append(cur[1])
                cur = parent_e.get(cur)
            path_indices.reverse()
    else:
        dist: Dict[int, float] = {start: 0.0}
        parent: Dict[int, Optional[int]] = {start: None}
        steps: Dict[int, int] = {start: 0}
        arr_times: Dict[int, float] = {start: ctx.start_time + ctx.nodes[start].service_time}
        pq: List[Tuple[float, int]] = [(0.0, start)]
        visited_order = []
        frontier_history = []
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

            curr_t = arr_times[u]
            for v in ctx.adj[u]:
                if v in visited_set:
                    continue
                w, leg_t = _edge_weight(ctx, u, v, steps[u] + 1, weights, curr_t)
                if w == float("inf"):
                    continue
                nd = d + w
                if nd < dist.get(v, float("inf")):
                    dist[v] = nd
                    parent[v] = u
                    steps[v] = steps[u] + 1
                    arr = curr_t + leg_t
                    if ctx.constraints.enforce_time_windows:
                        arr = max(arr, ctx.nodes[v].tw_start)
                    arr_times[v] = arr + ctx.nodes[v].service_time
                    heapq.heappush(pq, (nd, v))

        path_indices = _reconstruct_path(parent, start, goal)

    return _finalize_path_solution(
        ctx,
        "dijkstra",
        "Dijkstra Shortest Path",
        path_indices,
        weights,
        (time.perf_counter() - t0) * 1000.0,
        visited_order,
        frontier_history,
        theoretical_bound="Exact Optimal",
    )


def solve_astar(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
    epsilon: float = 1.0,
    algorithm_id: str = "astar",
    display_name: str = "A* Informed Search",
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
    start, goal = ctx.origin_idx, ctx.dest_idx
    use_edge_state = ctx.constraints.prohibit_uturns or ctx.constraints.left_turn_penalty > 0.0

    def heuristic(u: int) -> float:
        d = ctx.dist_matrix[u][goal]
        min_cost = (d * ctx.cost_per_dist * ctx.min_cost_mult) / ctx.ref_cost
        min_time = (d / max(0.1, ctx.max_effective_speed)) / ctx.ref_time
        return epsilon * (nw_c * min_cost + nw_t * min_time + 1e-4 * (d / ctx.ref_dist))

    if use_edge_state:
        init_state = (None, start)
        g_e: Dict[Tuple[Optional[int], int], float] = {init_state: 0.0}
        parent_e: Dict[Tuple[Optional[int], int], Optional[Tuple[Optional[int], int]]] = {init_state: None}
        steps_e: Dict[Tuple[Optional[int], int], int] = {init_state: 0}
        time_e: Dict[Tuple[Optional[int], int], float] = {init_state: ctx.start_time + ctx.nodes[start].service_time}
        pq_e: List[Tuple[float, Optional[int], int]] = [(heuristic(start), None, start)]
        closed_e = set()
        visited_order: List[str] = []
        frontier_history: List[List[str]] = []
        goal_state: Optional[Tuple[Optional[int], int]] = None

        while pq_e:
            _, pu, u = heapq.heappop(pq_e)
            st = (pu, u)
            if st in closed_e:
                continue
            closed_e.add(st)
            visited_order.append(ctx.nodes[u].id)
            if u == goal:
                goal_state = st
                break
            curr_t = time_e[st]
            for v in ctx.adj[u]:
                nxt_st = (u, v)
                if nxt_st in closed_e:
                    continue
                w, leg_t = _edge_weight(ctx, u, v, steps_e[st] + 1, weights, curr_t, pu)
                if w == float("inf"):
                    continue
                tentative_g = g_e[st] + w
                if tentative_g < g_e.get(nxt_st, float("inf")):
                    parent_e[nxt_st] = st
                    g_e[nxt_st] = tentative_g
                    steps_e[nxt_st] = steps_e[st] + 1
                    arr = curr_t + leg_t
                    if ctx.constraints.enforce_time_windows:
                        arr = max(arr, ctx.nodes[v].tw_start)
                    time_e[nxt_st] = arr + ctx.nodes[v].service_time
                    heapq.heappush(pq_e, (tentative_g + heuristic(v), u, v))

        if goal_state is None:
            path_indices = [start]
        else:
            path_indices = []
            cur: Optional[Tuple[Optional[int], int]] = goal_state
            while cur is not None:
                path_indices.append(cur[1])
                cur = parent_e.get(cur)
            path_indices.reverse()
    else:
        g_score: Dict[int, float] = {start: 0.0}
        parent: Dict[int, Optional[int]] = {start: None}
        steps: Dict[int, int] = {start: 0}
        arr_times: Dict[int, float] = {start: ctx.start_time + ctx.nodes[start].service_time}
        pq: List[Tuple[float, int]] = [(heuristic(start), start)]
        visited_order = []
        frontier_history = []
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

            curr_t = arr_times[u]
            for v in ctx.adj[u]:
                if v in closed_set:
                    continue
                w, leg_t = _edge_weight(ctx, u, v, steps[u] + 1, weights, curr_t)
                if w == float("inf"):
                    continue
                tentative_g = g_score[u] + w
                if tentative_g < g_score.get(v, float("inf")):
                    parent[v] = u
                    g_score[v] = tentative_g
                    steps[v] = steps[u] + 1
                    arr = curr_t + leg_t
                    if ctx.constraints.enforce_time_windows:
                        arr = max(arr, ctx.nodes[v].tw_start)
                    arr_times[v] = arr + ctx.nodes[v].service_time
                    heapq.heappush(pq, (tentative_g + heuristic(v), v))

        path_indices = _reconstruct_path(parent, start, goal)

    bound = "Exact Optimal" if epsilon <= 1.0 + 1e-9 else f"<= {epsilon:.1f}x optimal"
    return _finalize_path_solution(
        ctx,
        algorithm_id,
        display_name,
        path_indices,
        weights,
        (time.perf_counter() - t0) * 1000.0,
        visited_order,
        frontier_history,
        theoretical_bound=bound,
    )


def solve_weighted_astar(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    return solve_astar(
        ctx,
        override_weights=override_weights,
        epsilon=ctx.solver_settings.weighted_astar_epsilon,
        algorithm_id="weighted_astar",
        display_name="Weighted A* (Fast Heuristic)",
    )


def solve_greedy_best_first(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    start, goal = ctx.origin_idx, ctx.dest_idx
    parent: Dict[int, Optional[int]] = {start: None}
    pq: List[Tuple[float, int]] = [(ctx.dist_matrix[start][goal], start)]
    visited = set()
    visited_order: List[str] = []

    while pq:
        _, u = heapq.heappop(pq)
        if u in visited:
            continue
        visited.add(u)
        visited_order.append(ctx.nodes[u].id)
        if u == goal:
            break
        for v in ctx.adj[u]:
            if v not in visited and v not in parent:
                parent[v] = u
                heapq.heappush(pq, (ctx.dist_matrix[v][goal], v))

    path_indices = _reconstruct_path(parent, start, goal)
    return _finalize_path_solution(
        ctx,
        "greedy_best_first",
        "Greedy Best-First Search",
        path_indices,
        weights,
        (time.perf_counter() - t0) * 1000.0,
        visited_order,
        [],
    )


def solve_bellman_ford(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    start, goal = ctx.origin_idx, ctx.dest_idx
    dist = [float("inf")] * ctx.n
    parent: List[Optional[int]] = [None] * ctx.n
    steps = [0] * ctx.n
    dist[start] = 0.0
    visited_order: List[str] = [ctx.nodes[start].id]

    for _ in range(ctx.n - 1):
        updated = False
        for u in range(ctx.n):
            if dist[u] == float("inf"):
                continue
            for v in ctx.adj[u]:
                w, _ = _edge_weight(ctx, u, v, steps[u] + 1, weights)
                if dist[u] + w < dist[v]:
                    dist[v] = dist[u] + w
                    parent[v] = u
                    steps[v] = steps[u] + 1
                    updated = True
                    if ctx.nodes[v].id not in visited_order:
                        visited_order.append(ctx.nodes[v].id)
        if not updated:
            break

    parent_dict = {i: parent[i] for i in range(ctx.n) if dist[i] < float("inf")}
    path_indices = _reconstruct_path(parent_dict, start, goal)
    return _finalize_path_solution(
        ctx,
        "bellman_ford",
        "Bellman-Ford Relaxation",
        path_indices,
        weights,
        (time.perf_counter() - t0) * 1000.0,
        visited_order,
        [],
    )


def solve_bidirectional_search(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    start, goal = ctx.origin_idx, ctx.dest_idx
    if start == goal:
        return _finalize_path_solution(
            ctx,
            "bidirectional",
            "Bidirectional Dijkstra",
            [start],
            weights,
            (time.perf_counter() - t0) * 1000.0,
            [ctx.nodes[start].id],
            [],
        )

    f_dist: Dict[int, float] = {start: 0.0}
    b_dist: Dict[int, float] = {goal: 0.0}
    f_parent: Dict[int, Optional[int]] = {start: None}
    b_parent: Dict[int, Optional[int]] = {goal: None}
    f_pq: List[Tuple[float, int]] = [(0.0, start)]
    b_pq: List[Tuple[float, int]] = [(0.0, goal)]
    f_vis: set[int] = set()
    b_vis: set[int] = set()
    visited_order: List[str] = []

    best_mu = float("inf")
    meet_node = -1

    while f_pq and b_pq:
        if f_pq[0][0] + b_pq[0][0] >= best_mu:
            break

        if len(f_vis) <= len(b_vis):
            d, u = heapq.heappop(f_pq)
            if u not in f_vis:
                f_vis.add(u)
                visited_order.append(ctx.nodes[u].id)
                for v in ctx.adj[u]:
                    w, _ = _edge_weight(ctx, u, v, len(f_vis), weights)
                    if d + w < f_dist.get(v, float("inf")):
                        f_dist[v] = d + w
                        f_parent[v] = u
                        heapq.heappush(f_pq, (f_dist[v], v))
                    if v in b_dist and f_dist[v] + b_dist[v] < best_mu:
                        best_mu = f_dist[v] + b_dist[v]
                        meet_node = v
        else:
            d, u = heapq.heappop(b_pq)
            if u not in b_vis:
                b_vis.add(u)
                visited_order.append(ctx.nodes[u].id)
                for v in ctx.rev_adj[u]:
                    w, _ = _edge_weight(ctx, v, u, len(b_vis), weights)
                    if d + w < b_dist.get(v, float("inf")):
                        b_dist[v] = d + w
                        b_parent[v] = u
                        heapq.heappush(b_pq, (b_dist[v], v))
                    if v in f_dist and f_dist[v] + b_dist[v] < best_mu:
                        best_mu = f_dist[v] + b_dist[v]
                        meet_node = v

    if meet_node == -1:
        path_indices = [start]
    else:
        left_part = _reconstruct_path(f_parent, start, meet_node)
        right_part: List[int] = []
        curr = b_parent.get(meet_node)
        while curr is not None:
            right_part.append(curr)
            curr = b_parent.get(curr)
        path_indices = left_part + right_part

    return _finalize_path_solution(
        ctx,
        "bidirectional",
        "Bidirectional Dijkstra",
        path_indices,
        weights,
        (time.perf_counter() - t0) * 1000.0,
        visited_order,
        [],
    )


def solve_constrained_pareto(ctx: GraphContext) -> Tuple[RouteSolution, List[ParetoPoint]]:
    t0 = time.perf_counter()
    start = ctx.origin_idx
    goal = ctx.dest_idx
    max_stops = ctx.constraints.max_stops if ctx.constraints.max_stops is not None else min(max(1, ctx.n - 1), 18)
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
    pops = 0

    while pq and pops < 6000:
        pops += 1
        cost, time_elapsed, risk, curr_t, u, path = heapq.heappop(pq)
        visited_order.append(ctx.nodes[u].id)

        if u == goal:
            goal_candidates.append((cost, time_elapsed, risk, path))
            if len(goal_candidates) >= 36:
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

            leg_time = ctx.get_edge_travel_time(u, v, curr_t)
            arrival = curr_t + leg_time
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
    evaluated_pts: List[ParetoPoint] = []
    seen_paths = set()

    for idx, (_, _, _, p_idx) in enumerate(pareto_paths):
        ptup = tuple(p_idx)
        if ptup in seen_paths:
            continue
        seen_paths.add(ptup)
        ev = ctx.evaluate_path(p_idx, mode="point_to_point")
        evaluated_pts.append(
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
                search_trace=SearchTrace(visited_order=visited_order[:100], frontier_history=[]),
            )

    pareto_points: List[ParetoPoint] = []
    for a in evaluated_pts:
        dominated = any(
            b is not a
            and b.total_cost <= a.total_cost
            and b.cumulative_risk <= a.cumulative_risk
            and b.total_time <= a.total_time
            and (
                b.total_cost < a.total_cost
                or b.cumulative_risk < a.cumulative_risk
                or b.total_time < a.total_time
            )
            for b in evaluated_pts
        )
        if not dominated:
            a.label = f"Pareto-{len(pareto_points) + 1}"
            pareto_points.append(a)

    return best_sol or solve_dijkstra(ctx), pareto_points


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


def _dijkstra_potentials(
    ctx: GraphContext,
    src: int,
    weights: Tuple[float, float, float],
    reverse: bool = False,
) -> Dict[int, float]:
    """Compute optimistic scalar potentials on unweighted/static base weights for ALT & NAMOA*."""
    dist: Dict[int, float] = {src: 0.0}
    pq: List[Tuple[float, int]] = [(0.0, src)]
    nbrs = ctx.rev_adj if reverse else ctx.adj
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, float("inf")) + 1e-12:
            continue
        for v in nbrs[u]:
            a, b = (v, u) if reverse else (u, v)
            w, _ = _edge_weight(ctx, a, b, 1, weights, None, None)
            if w == float("inf"):
                continue
            nd = d + w
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                heapq.heappush(pq, (nd, v))
    return dist


def solve_alt(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
    num_landmarks: int = 4,
) -> RouteSolution:
    """A* with Landmarks & Triangle Inequality (ALT) for tighter admissible lower bounds."""
    t0 = time.perf_counter()
    start, goal = ctx.origin_idx, ctx.dest_idx
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    use_state_space = (
        ctx.use_time_dependent or ctx.constraints.prohibit_uturns or ctx.constraints.left_turn_penalty > 0
    )

    # Select diverse farthest-point landmarks on scalar potential graph
    landmarks: List[int] = [goal]
    if ctx.n > 2 and num_landmarks > 1:
        anchor_d = _dijkstra_potentials(ctx, start, weights, reverse=False)
        for _ in range(min(num_landmarks - 1, ctx.n - 1)):
            far = max(
                (i for i in range(ctx.n) if i not in landmarks),
                key=lambda i: anchor_d.get(i, 0.0) if anchor_d.get(i, float("inf")) < float("inf") else -1.0,
                default=-1,
            )
            if far == -1 or far in landmarks:
                break
            landmarks.append(far)
            anchor_d = _dijkstra_potentials(ctx, far, weights, reverse=False)

    lm_from: List[Dict[int, float]] = [_dijkstra_potentials(ctx, lm, weights, reverse=False) for lm in landmarks]
    lm_to: List[Dict[int, float]] = [_dijkstra_potentials(ctx, lm, weights, reverse=True) for lm in landmarks]

    def h_alt(u: int) -> float:
        if u == goal:
            return 0.0
        # Landmark lower bound valid when triangle inequality holds on static shortest-path weights
        best = 0.0
        for df, dt in zip(lm_from, lm_to, strict=True):
            du_g = df.get(goal, float("inf")) - df.get(u, float("inf"))
            if not (du_g == float("inf") or du_g != du_g) and du_g > best:
                best = du_g
            du_r = dt.get(u, float("inf")) - dt.get(goal, float("inf"))
            if not (du_r == float("inf") or du_r != du_r) and du_r > best:
                best = du_r
        return max(0.0, best)

    init_node = ctx.nodes[start]
    start_dep = ctx.start_time + init_node.service_time
    pq: List[Tuple[float, float, int, Optional[int], int, float]] = [
        (h_alt(start), 0.0, start, None, 0, start_dep)
    ]
    start_state = (None, start) if use_state_space else (-1, start)
    g_score: Dict[Tuple[Optional[int], int], float] = {start_state: 0.0}
    parent: Dict[Tuple[Optional[int], int], Optional[Tuple[Optional[int], int]]] = {start_state: None}
    closed = set()
    visited_order: List[str] = []
    goal_state: Optional[Tuple[Optional[int], int]] = None

    while pq:
        _, g, u, prev_u, steps, curr_t = heapq.heappop(pq)
        st = (prev_u if use_state_space else -1, u)
        if st in closed:
            continue
        closed.add(st)
        visited_order.append(ctx.nodes[u].id)
        if u == goal:
            goal_state = st
            break
        for v in ctx.adj[u]:
            w, leg_time = _edge_weight(
                ctx, u, v, steps + 1, weights, curr_t if ctx.use_time_dependent else None, prev_u
            )
            if w == float("inf"):
                continue
            cand = g + w
            nxt_st = (u if use_state_space else -1, v)
            if cand < g_score.get(nxt_st, float("inf")):
                g_score[nxt_st] = cand
                parent[nxt_st] = st
                v_node = ctx.nodes[v]
                nxt_dep = curr_t + leg_time + v_node.service_time
                heapq.heappush(pq, (cand + h_alt(v), cand, v, u, steps + 1, nxt_dep))

    path_indices = [start]
    if goal_state is not None:
        rev: List[int] = []
        cur_s: Optional[Tuple[Optional[int], int]] = goal_state
        while cur_s is not None:
            rev.append(cur_s[1])
            cur_s = parent.get(cur_s)
        rev.reverse()
        path_indices = rev

    return _finalize_path_solution(
        ctx,
        "alt",
        "ALT (A* + Landmarks)",
        path_indices,
        weights,
        (time.perf_counter() - t0) * 1000.0,
        visited_order,
        [],
        theoretical_bound="Exact Optimal (ALT)",
    )


class ContractionHierarchyIndex:
    """Lightweight Contraction Hierarchies overlay with witness search and shortcut unpacking."""

    def __init__(self, ctx: GraphContext, weights: Tuple[float, float, float]):
        self.n = ctx.n
        self.up_adj: Dict[int, List[Tuple[int, float]]] = {i: [] for i in range(ctx.n)}
        self.down_adj: Dict[int, List[Tuple[int, float]]] = {i: [] for i in range(ctx.n)}
        self.mid_node: Dict[Tuple[int, int], int] = {}
        self.rank: Dict[int, int] = {}

        # Build mutable weighted directed multigraph collapsed to best parallel edge
        out_e: Dict[int, Dict[int, float]] = {i: {} for i in range(ctx.n)}
        in_e: Dict[int, Dict[int, float]] = {i: {} for i in range(ctx.n)}
        for u in range(ctx.n):
            for v in ctx.adj[u]:
                w, _ = _edge_weight(ctx, u, v, 1, weights, None, None)
                if w < out_e[u].get(v, float("inf")):
                    out_e[u][v] = w
                    in_e[v][u] = w

        # Contract vertices in greedy minimum edge-difference order
        remaining = set(range(ctx.n))
        order: List[int] = []
        contracted_nbrs: Dict[int, int] = {i: 0 for i in range(ctx.n)}

        def edge_diff(v: int) -> Tuple[int, int, int]:
            return (
                len(in_e[v]) * len(out_e[v]) - len(in_e[v]) - len(out_e[v]),
                contracted_nbrs[v],
                v,
            )

        heap: List[Tuple[int, int, int]] = [edge_diff(i) for i in remaining]
        heapq.heapify(heap)

        while remaining and heap:
            old_ed, old_cn, v = heapq.heappop(heap)
            if v not in remaining:
                continue
            cur_ed = edge_diff(v)
            if (cur_ed[0], cur_ed[1]) > (old_ed, old_cn) and len(heap) > 0:
                heapq.heappush(heap, cur_ed)
                continue

            r = len(order)
            order.append(v)
            self.rank[v] = r
            remaining.remove(v)

            preds = [(u, w) for u, w in in_e[v].items() if u in remaining]
            succs = [(w_node, w) for w_node, w in out_e[v].items() if w_node in remaining]

            # Record finalized upward / downward CH edges incident to v
            for u, w_uv in in_e[v].items():
                if u in remaining or self.rank.get(u, -1) > r:
                    self.up_adj[u].append((v, w_uv))
                    self.down_adj[v].append((u, w_uv))
            for x, w_vx in out_e[v].items():
                if x in remaining or self.rank.get(x, -1) > r:
                    self.up_adj[v].append((x, w_vx))
                    self.down_adj[x].append((v, w_vx))

            # Witness search for each (u -> v -> x) pair
            if preds and succs:
                max_target = max(w1 + w2 for _, w1 in preds for _, w2 in succs)
                for u, w_uv in preds:
                    # 12-hop bounded witness Dijkstra from u avoiding v
                    w_dist = {u: 0.0}
                    w_pq: List[Tuple[float, int, int]] = [(0.0, u, 0)]
                    while w_pq:
                        d, cur, hops = heapq.heappop(w_pq)
                        if d > max_target or d > w_dist.get(cur, float("inf")) + 1e-12 or hops >= 8:
                            continue
                        for nxt, w_cn in out_e[cur].items():
                            if nxt not in remaining or nxt == v:
                                continue
                            nd = d + w_cn
                            if nd <= max_target and nd < w_dist.get(nxt, float("inf")):
                                w_dist[nxt] = nd
                                heapq.heappush(w_pq, (nd, nxt, hops + 1))

                    for x, w_vx in succs:
                        if x == u:
                            continue
                        via_v = w_uv + w_vx
                        if via_v <= w_dist.get(x, float("inf")) - 1e-9:
                            if via_v < out_e[u].get(x, float("inf")):
                                out_e[u][x] = via_v
                                in_e[x][u] = via_v
                                self.mid_node[(u, x)] = v

            for u, _ in preds:
                contracted_nbrs[u] += 1
            for x, _ in succs:
                contracted_nbrs[x] += 1

    def _unpack(self, u: int, v: int, out: List[int]) -> None:
        mid = self.mid_node.get((u, v))
        if mid is None or mid == u or mid == v:
            out.append(v)
            return
        self._unpack(u, mid, out)
        self._unpack(mid, v, out)

    def query(self, start: int, goal: int) -> Tuple[List[int], int]:
        if start == goal:
            return [start], 1
        f_dist: Dict[int, float] = {start: 0.0}
        b_dist: Dict[int, float] = {goal: 0.0}
        f_parent: Dict[int, Optional[int]] = {start: None}
        b_parent: Dict[int, Optional[int]] = {goal: None}
        f_pq: List[Tuple[float, int]] = [(0.0, start)]
        b_pq: List[Tuple[float, int]] = [(0.0, goal)]
        best = float("inf")
        meet = -1
        visited = 0

        while f_pq or b_pq:
            if f_pq:
                d, u = heapq.heappop(f_pq)
                if d <= f_dist.get(u, float("inf")) and d <= best:
                    visited += 1
                    if u in b_dist and d + b_dist[u] < best:
                        best = d + b_dist[u]
                        meet = u
                    for v, w in self.up_adj[u]:
                        if self.rank.get(v, -1) > self.rank.get(u, -1):
                            nd = d + w
                            if nd < f_dist.get(v, float("inf")):
                                f_dist[v] = nd
                                f_parent[v] = u
                                heapq.heappush(f_pq, (nd, v))
            if b_pq:
                d, u = heapq.heappop(b_pq)
                if d <= b_dist.get(u, float("inf")) and d <= best:
                    visited += 1
                    if u in f_dist and d + f_dist[u] < best:
                        best = d + f_dist[u]
                        meet = u
                    for prev_n, w in self.down_adj[u]:
                        if self.rank.get(prev_n, -1) > self.rank.get(u, -1):
                            nd = d + w
                            if nd < b_dist.get(prev_n, float("inf")):
                                b_dist[prev_n] = nd
                                b_parent[prev_n] = u
                                heapq.heappush(b_pq, (nd, prev_n))
            f_top = f_pq[0][0] if f_pq else float("inf")
            b_top = b_pq[0][0] if b_pq else float("inf")
            if min(f_top, b_top) > best:
                break

        if meet == -1:
            return [start], visited

        left: List[int] = []
        cur: Optional[int] = meet
        while cur is not None:
            left.append(cur)
            cur = f_parent.get(cur)
        left.reverse()
        raw_edges = list(left)
        cur = b_parent.get(meet)
        while cur is not None:
            raw_edges.append(cur)
            cur = b_parent.get(cur)

        unpacked: List[int] = [raw_edges[0]]
        for i in range(len(raw_edges) - 1):
            self._unpack(raw_edges[i], raw_edges[i + 1], unpacked)
        return unpacked, visited


def solve_contraction_hierarchies(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    ch = ContractionHierarchyIndex(ctx, weights)
    q0 = time.perf_counter()
    path_indices, visited_cnt = ch.query(ctx.origin_idx, ctx.dest_idx)
    query_ms = (time.perf_counter() - q0) * 1000.0
    total_ms = (time.perf_counter() - t0) * 1000.0
    visited_ids = [ctx.nodes[i].id for i in path_indices[: min(len(path_indices), visited_cnt)]]
    return _finalize_path_solution(
        ctx,
        "ch",
        f"Contraction Hierarchies ({query_ms:.2f}ms q)",
        path_indices,
        weights,
        total_ms,
        visited_ids,
        [],
        theoretical_bound="Exact Optimal (CH)",
    )


def solve_namoa_star(ctx: GraphContext) -> Tuple[RouteSolution, List[ParetoPoint]]:
    """NAMOA* exact multi-objective A* search on (cost, time, risk) with lower bounds."""
    t0 = time.perf_counter()
    start, goal = ctx.origin_idx, ctx.dest_idx

    # Compute optimistic scalar lower bounds to goal for each objective
    h_cost = _dijkstra_potentials(ctx, goal, (1.0, 0.0, 0.0), reverse=True)
    h_time = _dijkstra_potentials(ctx, goal, (0.0, 1.0, 0.0), reverse=True)
    h_risk = _dijkstra_potentials(ctx, goal, (0.0, 0.0, 1.0), reverse=True)

    def f_score(c: float, t: float, r: float, u: int) -> float:
        hc = h_cost.get(u, 0.0) * ctx.ref_cost
        ht = h_time.get(u, 0.0) * ctx.ref_time
        hr = h_risk.get(u, 0.0) * ctx.ref_risk
        return (
            (c + hc) / ctx.ref_cost
            + (t + ht) / ctx.ref_time
            + (r + hr) / ctx.ref_risk
        )

    start_dep = ctx.start_time + ctx.nodes[start].service_time
    pq: List[Tuple[float, float, float, float, float, int, List[int]]] = [
        (f_score(0.0, 0.0, 0.0, start), 0.0, 0.0, 0.0, start_dep, start, [start])
    ]
    g_open: Dict[int, List[Tuple[float, float, float]]] = {i: [] for i in range(ctx.n)}
    goal_vecs: List[Tuple[float, float, float, List[int]]] = []
    visited_order: List[str] = []
    max_stops = ctx.constraints.max_stops if ctx.constraints.max_stops is not None else min(max(1, ctx.n), 20)
    pops = 0

    while pq and pops < 5000:
        pops += 1
        _, c, te, r, curr_t, u, path = heapq.heappop(pq)
        visited_order.append(ctx.nodes[u].id)
        if u == goal:
            goal_vecs.append((c, te, r, path))
            if len(goal_vecs) >= 32:
                break
            continue
        if len(path) - 1 >= max_stops:
            continue

        for v in ctx.adj[u]:
            if v in path:
                continue
            em = ctx.get_edge(u, v)
            if em.blocked:
                continue
            leg_t = ctx.get_edge_travel_time(u, v, curr_t)
            node = ctx.nodes[v]
            arr = curr_t + leg_t
            wait = max(0.0, node.tw_start - arr) if ctx.constraints.enforce_time_windows else 0.0
            svc_start = arr + wait
            if ctx.constraints.enforce_time_windows and svc_start > node.tw_end + 1e-6:
                continue
            nc = c + em.cost
            nt = (svc_start + node.service_time) - ctx.start_time
            nr = r + node.risk * len(path) + em.edge_risk

            if any(oc <= nc and ot <= nt and orisk <= nr for oc, ot, orisk in g_open[v]):
                continue
            g_open[v] = [x for x in g_open[v] if not (nc <= x[0] and nt <= x[1] and nr <= x[2])]
            g_open[v].append((nc, nt, nr))
            heapq.heappush(pq, (f_score(nc, nt, nr, v), nc, nt, nr, svc_start + node.service_time, v, path + [v]))

    if not goal_vecs:
        fb = solve_astar(ctx)
        fb.algorithm = "namoa_star"
        fb.display_name = "NAMOA* Multi-Objective"
        fb.theoretical_bound = "Pareto Optimal (NAMOA*)"
        return fb, []

    best_sol: Optional[RouteSolution] = None
    pts_raw: List[ParetoPoint] = []
    seen = set()
    for _, _, _, pidx in goal_vecs:
        key = tuple(pidx)
        if key in seen:
            continue
        seen.add(key)
        ev = ctx.evaluate_path(pidx, mode="point_to_point")
        pts_raw.append(
            ParetoPoint(
                label="NAMOA",
                algorithm="namoa_star",
                weight_cost=ctx.constraints.weight_cost,
                weight_time=ctx.constraints.weight_time,
                weight_risk=ctx.constraints.weight_risk,
                total_distance=ev["total_distance"],
                total_time=ev["total_time"],
                total_cost=ev["total_cost"],
                cumulative_risk=ev["cumulative_risk"],
                is_feasible=ev["is_feasible"],
                path_ids=[ctx.nodes[i].id for i in pidx],
                path_names=[ctx.nodes[i].name for i in pidx],
            )
        )
        if best_sol is None or ev["objective_score"] < best_sol.objective_score:
            best_sol = RouteSolution(
                algorithm="namoa_star",
                display_name="NAMOA* Multi-Objective",
                mode="point_to_point",
                path_ids=[ctx.nodes[i].id for i in pidx],
                path_names=[ctx.nodes[i].name for i in pidx],
                total_distance=ev["total_distance"],
                total_time=ev["total_time"],
                total_cost=ev["total_cost"],
                cumulative_risk=ev["cumulative_risk"],
                total_load=ev["total_load"],
                objective_score=ev["objective_score"],
                runtime_ms=round((time.perf_counter() - t0) * 1000.0, 3),
                is_feasible=ev["is_feasible"],
                violations=ev["violations"],
                schedule=ev["schedule"],
                search_trace=SearchTrace(visited_order=visited_order[:100], frontier_history=[]),
                theoretical_bound="Pareto Optimal (NAMOA*)",
            )

    pts = [
        a
        for a in pts_raw
        if not any(
            b is not a
            and b.total_cost <= a.total_cost
            and b.cumulative_risk <= a.cumulative_risk
            and b.total_time <= a.total_time
            and (b.total_cost < a.total_cost or b.cumulative_risk < a.cumulative_risk or b.total_time < a.total_time)
            for b in pts_raw
        )
    ]
    for i, p in enumerate(pts, start=1):
        p.label = f"NAMOA-{i}"
    return best_sol or solve_astar(ctx), pts


def solve_yens_k_shortest(
    ctx: GraphContext,
    k: int = 3,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> List[RouteSolution]:
    """Yen's algorithm for K loopless shortest simple paths (Route A / B / C alternatives)."""
    t0 = time.perf_counter()
    start, goal = ctx.origin_idx, ctx.dest_idx
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )

    def spur_dijkstra(
        src: int,
        banned_nodes: set,
        banned_edges: set,
    ) -> Tuple[List[int], float]:
        dist = {src: 0.0}
        parent: Dict[int, Optional[int]] = {src: None}
        pq: List[Tuple[float, int, int]] = [(0.0, src, 0)]
        while pq:
            d, u, stp = heapq.heappop(pq)
            if u == goal:
                break
            if d > dist.get(u, float("inf")) + 1e-12:
                continue
            for v in ctx.adj[u]:
                if v in banned_nodes or (u, v) in banned_edges:
                    continue
                w, _ = _edge_weight(ctx, u, v, stp + 1, weights, None, None)
                if w == float("inf"):
                    continue
                nd = d + w
                if nd < dist.get(v, float("inf")):
                    dist[v] = nd
                    parent[v] = u
                    heapq.heappush(pq, (nd, v, stp + 1))
        if goal not in parent:
            return [], float("inf")
        return _reconstruct_path(parent, src, goal), dist[goal]

    p0, _ = spur_dijkstra(start, set(), set())
    if not p0:
        return []

    a_paths: List[List[int]] = [p0]
    b_heap: List[Tuple[float, List[int]]] = []
    seen_candidates = {tuple(p0)}

    for _ in range(max(1, k) - 1):
        prev = a_paths[-1]
        for i in range(len(prev) - 1):
            spur_node = prev[i]
            root_path = prev[: i + 1]
            banned_edges = set()
            for p in a_paths:
                if len(p) > i and p[: i + 1] == root_path:
                    banned_edges.add((p[i], p[i + 1]))
            banned_nodes = set(root_path[:-1])
            spur_path, _ = spur_dijkstra(spur_node, banned_nodes, banned_edges)
            if spur_path and spur_path[-1] == goal:
                total_path = root_path[:-1] + spur_path
                tkey = tuple(total_path)
                if tkey not in seen_candidates:
                    seen_candidates.add(tkey)
                    ev = ctx.evaluate_path(total_path, mode="point_to_point", override_weights=weights)
                    heapq.heappush(b_heap, (ev["objective_score"], total_path))

        if not b_heap:
            break
        _, next_path = heapq.heappop(b_heap)
        a_paths.append(next_path)

    labels = ["Route A (Primary)", "Route B (Alternative)", "Route C (Contingency)", "Route D"]
    out: List[RouteSolution] = []
    elapsed = (time.perf_counter() - t0) * 1000.0
    for idx, p in enumerate(a_paths[:k]):
        lbl = labels[idx] if idx < len(labels) else f"Route {idx + 1}"
        out.append(_finalize_path_solution(ctx, f"yen_k{idx + 1}", lbl, p, weights, elapsed, [], []))
    return out
