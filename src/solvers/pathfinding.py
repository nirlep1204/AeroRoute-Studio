import heapq
import math
import time
from typing import Callable, Dict, List, Optional, Set, Tuple

from src.graph import GraphContext
from src.schema import ParetoPoint, RouteSolution, SearchTrace

Weights = Tuple[float, float, float]
State = Tuple[Optional[int], int]


def _edge_weight(
    ctx: GraphContext,
    u: int,
    v: int,
    step_idx: int,
    weights: Weights,
    curr_time: Optional[float] = None,
    prev_u: Optional[int] = None,
    use_lower_bound_time: bool = False,
) -> Tuple[float, float]:
    """Compute scalarized normalized edge weight and travel time for u -> v."""
    edge = ctx.get_edge(u, v)
    if edge.blocked:
        return float("inf"), 0.0
    allowed, turn_pen = ctx.check_turn(prev_u, u, v)
    if not allowed:
        return float("inf"), 0.0

    nw_c, nw_t, nw_r = ctx.normalized_weights(weights)
    node = ctx.nodes[v]
    node_risk = node.risk * max(1, step_idx) if v != ctx.origin_idx else 0.0
    if use_lower_bound_time and ctx.use_time_dependent:
        # Global lower-bound travel time across all 24h speed profiles (max multiplier = 1.05)
        max_spd = max(0.1, edge.base_speed * 1.05 / max(0.1, edge.traffic_factor))
        leg_time = (edge.distance / max_spd) + turn_pen
    else:
        leg_time = ctx.get_edge_travel_time(u, v, curr_time) + turn_pen

    score = (
        nw_c * (edge.cost / ctx.ref_cost)
        + nw_t * ((leg_time + node.service_time) / ctx.ref_time)
        + nw_r * ((node_risk + edge.edge_risk) / ctx.ref_risk)
    )
    return score, leg_time


def _finalize_path_solution(
    ctx: GraphContext,
    algorithm: str,
    display_name: str,
    path_indices: List[int],
    weights: Weights,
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


def _reconstruct_states(parent: Dict[State, Optional[State]], goal_state: Optional[State], start: int) -> List[int]:
    if goal_state is None:
        return [start]
    path: List[int] = []
    curr: Optional[State] = goal_state
    while curr is not None:
        path.append(curr[1])
        curr = parent.get(curr)
    path.reverse()
    return path


def _best_first_search(
    ctx: GraphContext,
    weights: Weights,
    heuristic: Callable[[int], float],
    *,
    use_edge_state: bool = False,
    ignore_g: bool = False,
    track_time_dep: bool = False,
    record_frontier: bool = True,
) -> Tuple[List[int], List[str], List[List[str]]]:
    """Unified graph search powering Dijkstra (h=0), A*, Weighted A*, Greedy Best-First, and ALT."""
    start, goal = ctx.origin_idx, ctx.dest_idx
    init_state: State = (None, start)
    g_score: Dict[State, float] = {init_state: 0.0}
    parent: Dict[State, Optional[State]] = {init_state: None}
    steps: Dict[State, int] = {init_state: 0}
    dep_time: Dict[State, float] = {init_state: ctx.start_time + ctx.nodes[start].service_time}

    pq: List[Tuple[float, float, State]] = [(heuristic(start), 0.0, init_state)]
    closed: Set[State] = set()
    visited_order: List[str] = []
    frontier_history: List[List[str]] = []
    goal_state: Optional[State] = None
    frontier_limit = ctx.solver_settings.frontier_trace_limit

    while pq:
        _, g, st = heapq.heappop(pq)
        if st in closed:
            continue
        closed.add(st)
        prev_u, u = st
        visited_order.append(ctx.nodes[u].id)
        if record_frontier and not use_edge_state:
            frontier_history.append([ctx.nodes[item[2][1]].id for item in pq[:frontier_limit]])
        if u == goal:
            goal_state = st
            break

        curr_t = dep_time[st]
        edge_t_arg = curr_t if (track_time_dep and ctx.use_time_dependent) else None
        for v in ctx.adj[u]:
            nxt_st: State = (u if use_edge_state else None, v)
            if nxt_st in closed:
                continue
            w, leg_t = _edge_weight(
                ctx,
                u,
                v,
                steps[st] + 1,
                weights,
                edge_t_arg,
                prev_u,
            )
            if w == float("inf"):
                continue

            tentative_g = g + w
            if ignore_g:
                if nxt_st in parent:
                    continue
                priority = heuristic(v)
            else:
                if tentative_g >= g_score.get(nxt_st, float("inf")):
                    continue
                priority = tentative_g + heuristic(v)

            g_score[nxt_st] = tentative_g
            parent[nxt_st] = st
            steps[nxt_st] = steps[st] + 1
            arr = curr_t + leg_t
            if ctx.constraints.enforce_time_windows:
                arr = max(arr, ctx.nodes[v].tw_start)
            dep_time[nxt_st] = arr + ctx.nodes[v].service_time
            heapq.heappush(pq, (priority, tentative_g, nxt_st))

    return _reconstruct_states(parent, goal_state, start), visited_order, frontier_history


def _admissible_heuristic(ctx: GraphContext, weights: Weights, epsilon: float = 1.0) -> Callable[[int], float]:
    nw_c, nw_t, _ = ctx.normalized_weights(weights)
    goal = ctx.dest_idx
    if ctx.has_custom_short_edges or (nw_c <= 0.0 and nw_t <= 0.0):
        return lambda _: 0.0

    def heuristic(u: int) -> float:
        d = ctx.geom_dist_matrix[u][goal] if u < ctx.n and goal < ctx.n else 0.0
        min_cost = (d * ctx.cost_per_dist * ctx.min_cost_mult) / ctx.ref_cost
        min_time = (d / max(0.1, ctx.max_effective_speed)) / ctx.ref_time
        return epsilon * (nw_c * min_cost + nw_t * min_time)

    return heuristic


def solve_dijkstra(ctx: GraphContext, override_weights: Optional[Weights] = None) -> RouteSolution:
    t0 = time.perf_counter()
    weights = ctx.resolve_weights(override_weights)
    use_edge_state = ctx.constraints.prohibit_uturns or ctx.constraints.left_turn_penalty > 0.0
    path_idx, visited, frontier = _best_first_search(
        ctx,
        weights,
        lambda _: 0.0,
        use_edge_state=use_edge_state,
        track_time_dep=True,
    )
    return _finalize_path_solution(
        ctx,
        "dijkstra",
        "Dijkstra Shortest Path",
        path_idx,
        weights,
        (time.perf_counter() - t0) * 1000.0,
        visited,
        frontier,
        theoretical_bound="Exact Optimal",
    )


def solve_astar(
    ctx: GraphContext,
    override_weights: Optional[Weights] = None,
    epsilon: float = 1.0,
    algorithm_id: str = "astar",
    display_name: str = "A* Informed Search",
) -> RouteSolution:
    t0 = time.perf_counter()
    weights = ctx.resolve_weights(override_weights)
    use_edge_state = ctx.constraints.prohibit_uturns or ctx.constraints.left_turn_penalty > 0.0
    path_idx, visited, frontier = _best_first_search(
        ctx,
        weights,
        _admissible_heuristic(ctx, weights, epsilon=epsilon),
        use_edge_state=use_edge_state,
        track_time_dep=True,
    )
    bound = "Exact Optimal" if epsilon <= 1.0 + ctx.solver_settings.eps else f"<= {epsilon:.1f}x optimal"
    return _finalize_path_solution(
        ctx,
        algorithm_id,
        display_name,
        path_idx,
        weights,
        (time.perf_counter() - t0) * 1000.0,
        visited,
        frontier,
        theoretical_bound=bound,
    )


def solve_weighted_astar(ctx: GraphContext, override_weights: Optional[Weights] = None) -> RouteSolution:
    return solve_astar(
        ctx,
        override_weights=override_weights,
        epsilon=ctx.solver_settings.weighted_astar_epsilon,
        algorithm_id="weighted_astar",
        display_name="Weighted A* (Fast Heuristic)",
    )


def solve_greedy_best_first(ctx: GraphContext, override_weights: Optional[Weights] = None) -> RouteSolution:
    t0 = time.perf_counter()
    weights = ctx.resolve_weights(override_weights)
    goal = ctx.dest_idx
    path_idx, visited, _ = _best_first_search(
        ctx,
        weights,
        lambda u: ctx.dist_matrix[u][goal],
        ignore_g=True,
        record_frontier=False,
    )
    return _finalize_path_solution(
        ctx,
        "greedy_best_first",
        "Greedy Best-First Search",
        path_idx,
        weights,
        (time.perf_counter() - t0) * 1000.0,
        visited,
        [],
    )


def solve_bellman_ford(ctx: GraphContext, override_weights: Optional[Weights] = None) -> RouteSolution:
    t0 = time.perf_counter()
    weights = ctx.resolve_weights(override_weights)
    start, goal = ctx.origin_idx, ctx.dest_idx
    if ctx.n == 0:
        return _finalize_path_solution(ctx, "bellman_ford", "Bellman-Ford Relaxation", [], weights, 0.0, [], [])

    dist = [float("inf")] * ctx.n
    parent: List[Optional[int]] = [None] * ctx.n
    steps = [0] * ctx.n
    dist[start] = 0.0
    visited_order: List[str] = [ctx.nodes[start].id]
    visited_set: Set[str] = {ctx.nodes[start].id}

    for _ in range(max(0, ctx.n - 1)):
        updated = False
        for u in range(ctx.n):
            if dist[u] == float("inf"):
                continue
            for v in ctx.adj[u]:
                w, _ = _edge_weight(ctx, u, v, steps[u] + 1, weights)
                if dist[u] + w < dist[v] - ctx.solver_settings.eps:
                    dist[v] = dist[u] + w
                    parent[v] = u
                    steps[v] = steps[u] + 1
                    updated = True
                    vid = ctx.nodes[v].id
                    if vid not in visited_set:
                        visited_set.add(vid)
                        visited_order.append(vid)
        if not updated:
            break

    # Detect negative-weight cycle reachable from start
    neg_cycle = False
    for u in range(ctx.n):
        if dist[u] == float("inf"):
            continue
        for v in ctx.adj[u]:
            w, _ = _edge_weight(ctx, u, v, steps[u] + 1, weights)
            if dist[u] + w < dist[v] - ctx.solver_settings.eps:
                neg_cycle = True
                break
        if neg_cycle:
            break

    if neg_cycle:
        sol = _finalize_path_solution(
            ctx,
            "bellman_ford",
            "Bellman-Ford Relaxation",
            [start],
            weights,
            (time.perf_counter() - t0) * 1000.0,
            visited_order,
            [],
            theoretical_bound="Exact Optimal (Negative Cycle Guarded)",
        )
        sol.is_feasible = False
        sol.violations = ["Negative-weight cycle detected reachable from origin"]
        return sol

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
        theoretical_bound="Exact Optimal (Static)",
    )


def solve_bidirectional_search(ctx: GraphContext, override_weights: Optional[Weights] = None) -> RouteSolution:
    t0 = time.perf_counter()
    weights = ctx.resolve_weights(override_weights)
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
    f_vis: Set[int] = set()
    b_vis: Set[int] = set()
    visited_order: List[str] = []

    best_mu = float("inf")
    meet_node = -1

    while f_pq and b_pq and f_pq[0][0] + b_pq[0][0] < best_mu - ctx.solver_settings.eps:
        expand_forward = len(f_vis) <= len(b_vis)
        pq = f_pq if expand_forward else b_pq
        vis = f_vis if expand_forward else b_vis
        own_d = f_dist if expand_forward else b_dist
        other_d = b_dist if expand_forward else f_dist
        own_p = f_parent if expand_forward else b_parent
        nbrs = ctx.adj if expand_forward else ctx.rev_adj

        d, u = heapq.heappop(pq)
        if u in vis:
            continue
        vis.add(u)
        visited_order.append(ctx.nodes[u].id)
        for v in nbrs[u]:
            src_u, dst_v = (u, v) if expand_forward else (v, u)
            w, _ = _edge_weight(ctx, src_u, dst_v, 1, weights)
            if d + w < own_d.get(v, float("inf")):
                own_d[v] = d + w
                own_p[v] = u
                heapq.heappush(pq, (own_d[v], v))
            if v in other_d and own_d[v] + other_d[v] < best_mu:
                best_mu = own_d[v] + other_d[v]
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


def _filter_non_dominated(points: List[ParetoPoint], prefix: str) -> List[ParetoPoint]:
    kept: List[ParetoPoint] = []
    for a in points:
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
            for b in points
        )
        if not dominated:
            a.label = f"{prefix}-{len(kept) + 1}"
            kept.append(a)
    return kept


def _run_pareto_label_search(
    ctx: GraphContext,
    *,
    algorithm: str,
    display_name: str,
    label_prefix: str,
    max_pops: int,
    max_goals: int,
    max_stops: int,
    max_budget: float,
    max_risk: float,
    priority_fn: Callable[[float, float, float, int], float],
    fallback_fn: Callable[[GraphContext], RouteSolution],
    theoretical_bound: Optional[str] = None,
) -> Tuple[RouteSolution, List[ParetoPoint]]:
    t0 = time.perf_counter()
    start, goal = ctx.origin_idx, ctx.dest_idx
    tw_eps = ctx.solver_settings.time_window_eps
    start_dep = ctx.start_time + ctx.nodes[start].service_time

    pq: List[Tuple[float, float, float, float, float, int, List[int]]] = [
        (priority_fn(0.0, 0.0, 0.0, start), 0.0, 0.0, 0.0, start_dep, start, [start])
    ]
    labels: Dict[int, List[Tuple[float, float, float]]] = {i: [] for i in range(ctx.n)}
    goal_paths: List[List[int]] = []
    visited_order: List[str] = []
    pops = 0

    while pq and pops < max_pops:
        pops += 1
        _, cost, te, risk, curr_t, u, path = heapq.heappop(pq)
        visited_order.append(ctx.nodes[u].id)
        if u == goal:
            goal_paths.append(path)
            if len(goal_paths) >= max_goals:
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
            new_cost = cost + em.cost
            if new_cost > max_budget:
                continue

            node = ctx.nodes[v]
            new_risk = risk + node.risk * len(path) + em.edge_risk
            if new_risk > max_risk:
                continue

            arr = curr_t + ctx.get_edge_travel_time(u, v, curr_t)
            wait = max(0.0, node.tw_start - arr) if ctx.constraints.enforce_time_windows else 0.0
            svc_start = arr + wait
            if ctx.constraints.enforce_time_windows and svc_start > node.tw_end + tw_eps:
                continue

            new_dep = svc_start + node.service_time
            new_elapsed = new_dep - ctx.start_time
            if any(oc <= new_cost and ot <= new_elapsed and orisk <= new_risk for oc, ot, orisk in labels[v]):
                continue
            labels[v] = [x for x in labels[v] if not (new_cost <= x[0] and new_elapsed <= x[1] and new_risk <= x[2])]
            labels[v].append((new_cost, new_elapsed, new_risk))
            heapq.heappush(
                pq,
                (priority_fn(new_cost, new_elapsed, new_risk, v), new_cost, new_elapsed, new_risk, new_dep, v, path + [v]),
            )

    if not goal_paths:
        fb = fallback_fn(ctx)
        fb.algorithm = algorithm
        fb.display_name = display_name
        fb.theoretical_bound = theoretical_bound
        fb.runtime_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return fb, []

    best_sol: Optional[RouteSolution] = None
    pts_raw: List[ParetoPoint] = []
    seen: Set[Tuple[int, ...]] = set()
    trace_limit = ctx.solver_settings.visited_trace_limit

    for pidx in goal_paths:
        key = tuple(pidx)
        if key in seen:
            continue
        seen.add(key)
        ev = ctx.evaluate_path(pidx, mode="point_to_point")
        pts_raw.append(
            ParetoPoint(
                label=label_prefix,
                algorithm=algorithm,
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
                algorithm=algorithm,
                display_name=display_name,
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
                search_trace=SearchTrace(visited_order=visited_order[:trace_limit], frontier_history=[]),
                theoretical_bound=theoretical_bound,
            )

    return best_sol or fallback_fn(ctx), _filter_non_dominated(pts_raw, label_prefix)


def solve_constrained_pareto(ctx: GraphContext) -> Tuple[RouteSolution, List[ParetoPoint]]:
    s_cfg = ctx.solver_settings
    max_stops = ctx.constraints.max_stops if ctx.constraints.max_stops is not None else min(max(1, ctx.n - 1), 18)
    return _run_pareto_label_search(
        ctx,
        algorithm="pareto_constrained",
        display_name="Constrained Pareto Label-Setting",
        label_prefix="Pareto",
        max_pops=s_cfg.pareto_max_pops,
        max_goals=s_cfg.pareto_max_goals,
        max_stops=max_stops,
        max_budget=ctx.constraints.max_budget if ctx.constraints.max_budget is not None else float("inf"),
        max_risk=ctx.constraints.max_risk if ctx.constraints.max_risk is not None else float("inf"),
        priority_fn=lambda c, t, r, _: (c / ctx.ref_cost) + (t / ctx.ref_time) + (r / ctx.ref_risk),
        fallback_fn=solve_dijkstra,
    )


def _dijkstra_potentials(
    ctx: GraphContext,
    src: int,
    weights: Weights,
    reverse: bool = False,
    use_lower_bound_time: bool = True,
) -> Dict[int, float]:
    """Compute scalar shortest-path lower-bound potentials from/to src for ALT & NAMOA*."""
    dist: Dict[int, float] = {src: 0.0}
    pq: List[Tuple[float, int]] = [(0.0, src)]
    nbrs = ctx.rev_adj if reverse else ctx.adj
    eps = ctx.solver_settings.eps
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, float("inf")) + eps:
            continue
        for v in nbrs[u]:
            a, b = (v, u) if reverse else (u, v)
            w, _ = _edge_weight(ctx, a, b, 1, weights, use_lower_bound_time=use_lower_bound_time)
            if w == float("inf"):
                continue
            nd = d + w
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                heapq.heappush(pq, (nd, v))
    return dist


def solve_alt(
    ctx: GraphContext,
    override_weights: Optional[Weights] = None,
    num_landmarks: Optional[int] = None,
) -> RouteSolution:
    """A* with Landmarks & Triangle Inequality (ALT)."""
    t0 = time.perf_counter()
    start, goal = ctx.origin_idx, ctx.dest_idx
    weights = ctx.resolve_weights(override_weights)
    lm_count = num_landmarks if num_landmarks is not None else ctx.solver_settings.alt_num_landmarks

    landmarks: List[int] = [goal]
    if ctx.n > 2 and lm_count > 1:
        anchor_d = _dijkstra_potentials(ctx, start, weights, reverse=False)
        for _ in range(min(lm_count - 1, ctx.n - 1)):
            far = max(
                (i for i in range(ctx.n) if i not in landmarks),
                key=lambda i: anchor_d.get(i, 0.0) if anchor_d.get(i, float("inf")) < float("inf") else -1.0,
                default=-1,
            )
            if far == -1 or far in landmarks:
                break
            landmarks.append(far)
            anchor_d = _dijkstra_potentials(ctx, far, weights, reverse=False)

    lm_from = [_dijkstra_potentials(ctx, lm, weights, reverse=False) for lm in landmarks]
    lm_to = [_dijkstra_potentials(ctx, lm, weights, reverse=True) for lm in landmarks]

    def h_alt(u: int) -> float:
        if u == goal:
            return 0.0
        best = 0.0
        for df, dt in zip(lm_from, lm_to, strict=True):
            for candidate in (
                df.get(goal, float("inf")) - df.get(u, float("inf")),
                dt.get(u, float("inf")) - dt.get(goal, float("inf")),
            ):
                if not (math.isinf(candidate) or math.isnan(candidate)) and candidate > best:
                    best = candidate
        return max(0.0, best)

    use_state = (
        ctx.use_time_dependent
        or ctx.constraints.prohibit_uturns
        or ctx.constraints.left_turn_penalty > 0.0
    )
    path_indices, visited_order, _ = _best_first_search(
        ctx,
        weights,
        h_alt,
        use_edge_state=use_state,
        track_time_dep=ctx.use_time_dependent,
        record_frontier=False,
    )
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
    """Contraction Hierarchies index with witness search and recursive shortcut unpacking."""

    def __init__(self, ctx: GraphContext, weights: Weights):
        self.n = ctx.n
        self.up_adj: Dict[int, List[Tuple[int, float]]] = {i: [] for i in range(ctx.n)}
        self.down_adj: Dict[int, List[Tuple[int, float]]] = {i: [] for i in range(ctx.n)}
        self.mid_node: Dict[Tuple[int, int], int] = {}
        self.rank: Dict[int, int] = {}

        out_e: Dict[int, Dict[int, float]] = {i: {} for i in range(ctx.n)}
        in_e: Dict[int, Dict[int, float]] = {i: {} for i in range(ctx.n)}
        for u in range(ctx.n):
            for v in ctx.adj[u]:
                w, _ = _edge_weight(ctx, u, v, 1, weights)
                if w < out_e[u].get(v, float("inf")):
                    out_e[u][v] = w
                    in_e[v][u] = w

        remaining = set(range(ctx.n))
        order: List[int] = []
        contracted_nbrs: Dict[int, int] = {i: 0 for i in range(ctx.n)}
        max_hops = ctx.solver_settings.ch_witness_max_hops
        eps = ctx.solver_settings.eps

        def edge_diff(v: int) -> Tuple[int, int, int]:
            return len(in_e[v]) * len(out_e[v]) - len(in_e[v]) - len(out_e[v]), contracted_nbrs[v], v

        heap = [edge_diff(i) for i in remaining]
        heapq.heapify(heap)

        while remaining and heap:
            old_ed, old_cn, v = heapq.heappop(heap)
            if v not in remaining:
                continue
            cur_ed = edge_diff(v)
            if (cur_ed[0], cur_ed[1]) > (old_ed, old_cn) and heap:
                heapq.heappush(heap, cur_ed)
                continue

            r = len(order)
            order.append(v)
            self.rank[v] = r
            remaining.remove(v)

            preds = [(u, w) for u, w in in_e[v].items() if u in remaining]
            succs = [(w_node, w) for w_node, w in out_e[v].items() if w_node in remaining]

            for u, w_uv in in_e[v].items():
                if u in remaining or self.rank.get(u, -1) > r:
                    self.up_adj[u].append((v, w_uv))
                    self.down_adj[v].append((u, w_uv))
            for x, w_vx in out_e[v].items():
                if x in remaining or self.rank.get(x, -1) > r:
                    self.up_adj[v].append((x, w_vx))
                    self.down_adj[x].append((v, w_vx))

            if preds and succs:
                max_target = max(w1 + w2 for _, w1 in preds for _, w2 in succs)
                for u, w_uv in preds:
                    w_dist = {u: 0.0}
                    w_pq: List[Tuple[float, int, int]] = [(0.0, u, 0)]
                    while w_pq:
                        d, cur, hops = heapq.heappop(w_pq)
                        if d > max_target or d > w_dist.get(cur, float("inf")) + eps or hops >= max_hops:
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
                        if via_v <= w_dist.get(x, float("inf")) - eps and via_v < out_e[u].get(x, float("inf")):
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
            for pq, own_d, other_d, own_p, adj in (
                (f_pq, f_dist, b_dist, f_parent, self.up_adj),
                (b_pq, b_dist, f_dist, b_parent, self.down_adj),
            ):
                if not pq:
                    continue
                d, u = heapq.heappop(pq)
                if d <= own_d.get(u, float("inf")) and d <= best:
                    visited += 1
                    if u in other_d and d + other_d[u] < best:
                        best = d + other_d[u]
                        meet = u
                    for nxt, w in adj[u]:
                        if self.rank.get(nxt, -1) > self.rank.get(u, -1):
                            nd = d + w
                            if nd < own_d.get(nxt, float("inf")):
                                own_d[nxt] = nd
                                own_p[nxt] = u
                                heapq.heappush(pq, (nd, nxt))

            f_top = f_pq[0][0] if f_pq else float("inf")
            b_top = b_pq[0][0] if b_pq else float("inf")
            if min(f_top, b_top) > best:
                break

        if meet == -1:
            return [start], visited

        raw_edges = _reconstruct_path(f_parent, start, meet)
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
    override_weights: Optional[Weights] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    weights = ctx.resolve_weights(override_weights)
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
    s_cfg = ctx.solver_settings
    goal = ctx.dest_idx
    h_cost = _dijkstra_potentials(ctx, goal, (1.0, 0.0, 0.0), reverse=True)
    h_time = _dijkstra_potentials(ctx, goal, (0.0, 1.0, 0.0), reverse=True)
    h_risk = _dijkstra_potentials(ctx, goal, (0.0, 0.0, 1.0), reverse=True)

    def f_score(c: float, t: float, r: float, u: int) -> float:
        return (
            (c + h_cost.get(u, 0.0) * ctx.ref_cost) / ctx.ref_cost
            + (t + h_time.get(u, 0.0) * ctx.ref_time) / ctx.ref_time
            + (r + h_risk.get(u, 0.0) * ctx.ref_risk) / ctx.ref_risk
        )

    max_stops = ctx.constraints.max_stops if ctx.constraints.max_stops is not None else min(max(1, ctx.n), 20)
    return _run_pareto_label_search(
        ctx,
        algorithm="namoa_star",
        display_name="NAMOA* Multi-Objective",
        label_prefix="NAMOA",
        max_pops=s_cfg.namoa_max_pops,
        max_goals=s_cfg.namoa_max_goals,
        max_stops=max_stops,
        max_budget=float("inf"),
        max_risk=float("inf"),
        priority_fn=f_score,
        fallback_fn=solve_astar,
        theoretical_bound="Pareto Optimal (NAMOA*)",
    )


def solve_yens_k_shortest(
    ctx: GraphContext,
    k: int = 3,
    override_weights: Optional[Weights] = None,
) -> List[RouteSolution]:
    """Yen's algorithm for K loopless shortest simple paths (Route A / B / C alternatives)."""
    t0 = time.perf_counter()
    start, goal = ctx.origin_idx, ctx.dest_idx
    weights = ctx.resolve_weights(override_weights)
    eps = ctx.solver_settings.eps

    def spur_dijkstra(
        src: int,
        init_prev: Optional[int],
        base_steps: int,
        banned_nodes: Set[int],
        banned_edges: Set[Tuple[int, int]],
    ) -> List[int]:
        init_st: State = (init_prev if (ctx.constraints.prohibit_uturns or ctx.constraints.left_turn_penalty > 0) else None, src)
        dist: Dict[State, float] = {init_st: 0.0}
        parent: Dict[State, Optional[State]] = {init_st: None}
        pq: List[Tuple[float, State, int]] = [(0.0, init_st, base_steps)]
        goal_st: Optional[State] = None
        while pq:
            d, st, stp = heapq.heappop(pq)
            prev_u, u = st
            if u == goal:
                goal_st = st
                break
            if d > dist.get(st, float("inf")) + eps:
                continue
            for v in ctx.adj[u]:
                if v in banned_nodes or (u, v) in banned_edges:
                    continue
                w, _ = _edge_weight(ctx, u, v, stp + 1, weights, prev_u=prev_u)
                if w == float("inf"):
                    continue
                nxt_st: State = (u if (ctx.constraints.prohibit_uturns or ctx.constraints.left_turn_penalty > 0) else None, v)
                nd = d + w
                if nd < dist.get(nxt_st, float("inf")):
                    dist[nxt_st] = nd
                    parent[nxt_st] = st
                    heapq.heappush(pq, (nd, nxt_st, stp + 1))
        return _reconstruct_states(parent, goal_st, src) if goal_st is not None else []

    p0 = spur_dijkstra(start, None, 0, set(), set())
    if not p0 or p0[-1] != goal:
        return []

    a_paths: List[List[int]] = [p0]
    b_heap: List[Tuple[int, float, List[int]]] = []
    seen_candidates: Set[Tuple[int, ...]] = {tuple(p0)}

    for _ in range(max(1, k) - 1):
        prev = a_paths[-1]
        for i in range(len(prev) - 1):
            spur_node = prev[i]
            root_path = prev[: i + 1]
            init_prev = root_path[-2] if len(root_path) >= 2 else None
            banned_edges = {(p[i], p[i + 1]) for p in a_paths if len(p) > i and p[: i + 1] == root_path}
            spur_path = spur_dijkstra(spur_node, init_prev, i, set(root_path[:-1]), banned_edges)
            if spur_path and spur_path[-1] == goal:
                total_path = root_path[:-1] + spur_path
                tkey = tuple(total_path)
                if tkey not in seen_candidates:
                    seen_candidates.add(tkey)
                    ev = ctx.evaluate_path(total_path, mode="point_to_point", override_weights=weights)
                    infeas_flag = 0 if ev["is_feasible"] else 1
                    heapq.heappush(b_heap, (infeas_flag, ev["objective_score"], total_path))

        if not b_heap:
            break
        _, _, next_path = heapq.heappop(b_heap)
        a_paths.append(next_path)

    labels = ["Route A (Primary)", "Route B (Alternative)", "Route C (Contingency)", "Route D"]
    elapsed = (time.perf_counter() - t0) * 1000.0
    return [
        _finalize_path_solution(
            ctx,
            f"yen_k{idx + 1}",
            labels[idx] if idx < len(labels) else f"Route {idx + 1}",
            p,
            weights,
            elapsed,
            [],
            [],
        )
        for idx, p in enumerate(a_paths[:k])
    ]
