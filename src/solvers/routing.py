import math
import random
import time
from typing import Dict, List, Optional, Tuple

from src.graph import GraphContext
from src.schema import MSTEdge, ParetoPoint, RouteSolution


def _precompute_fast_tables(ctx: GraphContext):
    n = ctx.n
    d_mat = ctx.dist_matrix
    t_mat = [[0.0] * n for _ in range(n)]
    c_mat = [[0.0] * n for _ in range(n)]
    er_mat = [[0.0] * n for _ in range(n)]
    blk_mat = [[False] * n for _ in range(n)]

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            em = ctx.get_tour_edge(i, j)
            t_mat[i][j] = em.travel_time
            c_mat[i][j] = em.cost
            er_mat[i][j] = em.edge_risk
            blk_mat[i][j] = em.blocked

    risks = [node.risk for node in ctx.nodes]
    demands = [node.demand for node in ctx.nodes]
    tw_starts = [node.tw_start for node in ctx.nodes]
    tw_ends = [node.tw_end for node in ctx.nodes]
    svcs = [node.service_time for node in ctx.nodes]

    return d_mat, t_mat, c_mat, er_mat, blk_mat, risks, demands, tw_starts, tw_ends, svcs


def _fast_tour_score(
    perm: List[int],
    origin: int,
    tables: tuple,
    ctx: GraphContext,
    weights: Tuple[float, float, float],
) -> float:
    _, t_mat, c_mat, er_mat, blk_mat, risks, demands, tw_starts, tw_ends, svcs = tables
    w_c, w_t, w_r = weights
    w_sum = max(1e-9, w_c + w_t + w_r)
    nw_c, nw_t, nw_r = w_c / w_sum, w_t / w_sum, w_r / w_sum

    curr_t = ctx.start_time + svcs[origin]
    cum_cost = 0.0
    cum_risk = 0.0
    cum_load = demands[origin]
    blocked_cnt = 0
    win_viol = 0
    enforce_tw = ctx.constraints.enforce_time_windows

    prev = origin
    for step_idx, v in enumerate(perm, start=1):
        if blk_mat[prev][v]:
            blocked_cnt += 1
        cum_cost += c_mat[prev][v]
        cum_risk += risks[v] * step_idx + er_mat[prev][v]
        cum_load += demands[v]

        arr = curr_t + t_mat[prev][v]
        if enforce_tw:
            if arr < tw_starts[v]:
                arr = tw_starts[v]
            if arr > tw_ends[v] + 1e-6:
                win_viol += 1
        curr_t = arr + svcs[v]
        prev = v

    if blk_mat[prev][origin]:
        blocked_cnt += 1
    cum_cost += c_mat[prev][origin]
    cum_risk += er_mat[prev][origin]
    curr_t += t_mat[prev][origin]
    if enforce_tw and curr_t > tw_ends[origin] + 1e-6:
        win_viol += 1

    total_time = curr_t - ctx.start_time
    cap_excess = max(0.0, cum_load - ctx.capacity) if ctx.constraints.enforce_capacity else 0.0
    budget_excess = (
        max(0.0, cum_cost - ctx.constraints.max_budget)
        if ctx.constraints.max_budget is not None
        else 0.0
    )
    risk_excess = (
        max(0.0, cum_risk - ctx.constraints.max_risk)
        if ctx.constraints.max_risk is not None
        else 0.0
    )

    s_cfg = ctx.solver_settings
    penalty = (
        blocked_cnt * s_cfg.penalty_blocked_edge
        + win_viol * s_cfg.penalty_window_violation
        + cap_excess * s_cfg.penalty_capacity_violation
        + (budget_excess + risk_excess) * s_cfg.penalty_budget_violation * 0.01
    )
    score = (
        nw_c * (cum_cost / ctx.ref_cost)
        + nw_t * (total_time / ctx.ref_time)
        + nw_r * (cum_risk / ctx.ref_risk)
        + penalty
    )
    return score


def _build_solution(
    ctx: GraphContext,
    algorithm: str,
    display_name: str,
    path_indices: List[int],
    elapsed_ms: float,
    override_weights: Optional[Tuple[float, float, float]] = None,
    mst_edges: Optional[List[MSTEdge]] = None,
    mst_total_cost: Optional[float] = None,
    theoretical_bound: Optional[str] = None,
) -> RouteSolution:
    expanded_indices, serve_mask = ctx.expand_tour_indices(path_indices)
    ev = ctx.evaluate_path(
        expanded_indices,
        mode="tour",
        override_weights=override_weights,
        serve_mask=serve_mask,
    )
    return RouteSolution(
        algorithm=algorithm,
        display_name=display_name,
        mode="tour",
        path_ids=[ctx.nodes[i].id for i in expanded_indices],
        path_names=[ctx.nodes[i].name for i in expanded_indices],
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
        mst_edges=mst_edges or [],
        mst_total_cost=mst_total_cost,
        theoretical_bound=theoretical_bound,
    )


def solve_brute_force(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    max_n = ctx.solver_settings.brute_force_max_nodes
    origin = ctx.origin_idx

    service_stops = ctx.service_indices
    if len(service_stops) > max_n:
        sol = solve_simulated_annealing(ctx, override_weights=override_weights)
        sol.algorithm = "brute_force"
        sol.display_name = f"Brute Force (Delegated to SA for N>{max_n})"
        return sol

    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    w_c, w_t, w_r = weights
    w_sum = max(1e-9, w_c + w_t + w_r)
    nw_c = (w_c / w_sum) / ctx.ref_cost
    nw_t = (w_t / w_sum) / ctx.ref_time
    nw_r = (w_r / w_sum) / ctx.ref_risk

    tables = _precompute_fast_tables(ctx)
    _, t_mat, c_mat, er_mat, blk_mat, risks, demands, tw_starts, tw_ends, svcs = tables
    s_cfg = ctx.solver_settings
    enforce_tw = ctx.constraints.enforce_time_windows
    cap_excess = (
        max(0.0, sum(demands[i] for i in service_stops) - ctx.capacity)
        if ctx.constraints.enforce_capacity
        else 0.0
    )
    cap_penalty = cap_excess * s_cfg.penalty_capacity_violation
    max_budget = ctx.constraints.max_budget
    max_risk = ctx.constraints.max_risk

    other_stops = [i for i in service_stops if i != origin]
    m = len(service_stops)
    visited = {i: False for i in service_stops}
    visited[origin] = True
    curr_path = [0] * (m + 1)
    curr_path[0] = origin
    curr_path[m] = origin

    seed_sol = solve_greedy(ctx, override_weights=weights)
    seen_seed = set()
    seed_perm = []
    other_set = set(other_stops)
    for nid in seed_sol.path_ids:
        idx = ctx.id_to_idx[nid]
        if idx in other_set and idx not in seen_seed:
            seen_seed.add(idx)
            seed_perm.append(idx)
    for idx in other_stops:
        if idx not in seen_seed:
            seed_perm.append(idx)
    best_score = _fast_tour_score(seed_perm, origin, tables, ctx, weights)
    best_path = [origin, *seed_perm, origin]

    def dfs(
        step: int,
        prev: int,
        curr_t: float,
        cum_cost: float,
        cum_risk: float,
        win_viol: int,
        blk_cnt: int,
    ):
        nonlocal best_score, best_path

        if step == m:
            if blk_mat[prev][origin]:
                blk_cnt += 1
            f_cost = cum_cost + c_mat[prev][origin]
            f_risk = cum_risk + er_mat[prev][origin]
            f_time = (curr_t + t_mat[prev][origin]) - ctx.start_time
            if enforce_tw and (curr_t + t_mat[prev][origin]) > tw_ends[origin] + 1e-6:
                win_viol += 1

            b_exc = max(0.0, f_cost - max_budget) if max_budget is not None else 0.0
            r_exc = max(0.0, f_risk - max_risk) if max_risk is not None else 0.0
            pen = (
                blk_cnt * s_cfg.penalty_blocked_edge
                + win_viol * s_cfg.penalty_window_violation
                + cap_penalty
                + (b_exc + r_exc) * s_cfg.penalty_budget_violation * 0.01
            )
            score = nw_c * f_cost + nw_t * f_time + nw_r * f_risk + pen
            if score < best_score:
                best_score = score
                best_path = curr_path.copy()
            return

        lb_pen = (
            blk_cnt * s_cfg.penalty_blocked_edge
            + win_viol * s_cfg.penalty_window_violation
            + cap_penalty
        )
        lb = nw_c * cum_cost + nw_t * (curr_t - ctx.start_time) + nw_r * cum_risk + lb_pen
        if lb >= best_score:
            return

        for v in other_stops:
            if visited[v]:
                continue
            visited[v] = True
            curr_path[step] = v

            nb = blk_cnt + (1 if blk_mat[prev][v] else 0)
            nc = cum_cost + c_mat[prev][v]
            nr = cum_risk + risks[v] * step + er_mat[prev][v]
            arr = curr_t + t_mat[prev][v]
            nw = win_viol
            if enforce_tw:
                if arr < tw_starts[v]:
                    arr = tw_starts[v]
                if arr > tw_ends[v] + 1e-6:
                    nw += 1

            dfs(step + 1, v, arr + svcs[v], nc, nr, nw, nb)
            visited[v] = False

    dfs(1, origin, ctx.start_time + svcs[origin], 0.0, 0.0, 0, 0)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _build_solution(
        ctx,
        "brute_force",
        "Brute Force (Exact Optimal)",
        best_path,
        elapsed_ms,
        override_weights=weights,
        theoretical_bound="Exact Optimal",
    )


def solve_nearest_neighbor(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    origin = ctx.origin_idx
    stops = ctx.service_indices
    visited = {i: False for i in stops}
    visited[origin] = True
    path = [origin]
    curr = origin

    for _ in range(len(stops) - 1):
        best_dist = float("inf")
        nxt = -1
        for j in stops:
            if not visited[j]:
                edge = ctx.get_tour_edge(curr, j)
                eff_dist = edge.distance if not edge.blocked else edge.distance + 1e6
                if eff_dist < best_dist:
                    best_dist = eff_dist
                    nxt = j
        if nxt == -1:
            break
        visited[nxt] = True
        path.append(nxt)
        curr = nxt

    path.append(origin)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _build_solution(
        ctx,
        "nearest_neighbor",
        "TSP Nearest Neighbor",
        path,
        elapsed_ms,
        override_weights=override_weights,
    )


def solve_prims_mst(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    stops = ctx.service_indices
    origin = ctx.origin_idx
    in_mst = {i: False for i in stops}
    key = {i: float("inf") for i in stops}
    parent = {i: -1 for i in stops}
    key[origin] = 0.0

    for _ in range(len(stops)):
        u = -1
        for j in stops:
            if not in_mst[j] and (u == -1 or key[j] < key[u]):
                u = j
        if u == -1:
            break
        in_mst[u] = True
        for v in stops:
            if not in_mst[v]:
                edge = ctx.get_tour_edge(u, v)
                w_dist = edge.distance if not edge.blocked else edge.distance + 1e6
                if w_dist < key[v]:
                    key[v] = w_dist
                    parent[v] = u

    mst_edges: List[MSTEdge] = []
    tree_adj: Dict[int, List[int]] = {i: [] for i in stops}
    total_mst_cost = 0.0

    for i in stops:
        if i != origin and parent[i] != -1:
            p = parent[i]
            d = ctx.get_tour_edge(p, i).distance
            total_mst_cost += d
            tree_adj[p].append(i)
            tree_adj[i].append(p)
            mst_edges.append(
                MSTEdge(
                    source_id=ctx.nodes[p].id,
                    source_name=ctx.nodes[p].name,
                    target_id=ctx.nodes[i].id,
                    target_name=ctx.nodes[i].name,
                    distance=round(d, 4),
                )
            )

    for k in tree_adj:
        tree_adj[k].sort(key=lambda x: ctx.get_tour_edge(k, x).distance)

    preorder: List[int] = []
    seen = set()

    def dfs(u: int):
        seen.add(u)
        preorder.append(u)
        for nxt in tree_adj[u]:
            if nxt not in seen:
                dfs(nxt)

    dfs(origin)
    preorder.append(origin)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    return _build_solution(
        ctx,
        "prims_mst",
        "Prim's MST + Preorder Tour",
        preorder,
        elapsed_ms,
        override_weights=override_weights,
        mst_edges=mst_edges,
        mst_total_cost=round(total_mst_cost, 4),
    )


def solve_greedy(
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

    if abs(w_r - 1.0) < 1e-6 and w_c == 0.0 and w_t == 0.0:
        rw = ctx.solver_settings.greedy_risk_weight
        dw = ctx.solver_settings.greedy_distance_weight
    else:
        rw = max(0.05, w_r / w_sum)
        dw = max(0.05, (w_c + w_t) / w_sum)
        norm = rw + dw
        rw /= norm
        dw /= norm

    origin = ctx.origin_idx
    stops = ctx.service_indices
    visited = {i: False for i in stops}
    visited[origin] = True
    path = [origin]
    curr = origin

    for _ in range(len(stops) - 1):
        max_local_dist = 0.0
        for j in stops:
            if not visited[j]:
                max_local_dist = max(max_local_dist, ctx.get_tour_edge(curr, j).distance)
        max_local_dist = max(1e-6, max_local_dist)

        best_score = -1e18
        nxt = -1
        for j in stops:
            if not visited[j]:
                edge = ctx.get_tour_edge(curr, j)
                if edge.blocked:
                    score = -1e9
                else:
                    risk_term = ctx.nodes[j].risk / ctx.max_risk
                    dist_term = edge.distance / max_local_dist
                    score = rw * risk_term - dw * dist_term
                if score > best_score:
                    best_score = score
                    nxt = j
        if nxt == -1:
            break
        visited[nxt] = True
        path.append(nxt)
        curr = nxt

    path.append(origin)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _build_solution(
        ctx,
        "greedy",
        "Weighted Multi-Objective Greedy",
        path,
        elapsed_ms,
        override_weights=weights,
    )


def solve_simulated_annealing(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
    fast_mode: bool = False,
    progress_callback=None,
    timeout_sec: Optional[float] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    s_cfg = ctx.solver_settings
    origin = ctx.origin_idx
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    tables = _precompute_fast_tables(ctx)

    seed = ctx.constraints.seed if ctx.constraints.seed is not None else s_cfg.sa_seed
    rng = random.Random(seed)
    curr_perm = [i for i in ctx.service_indices if i != origin]
    m = len(curr_perm)

    # Warm-start with Cheapest Insertion when enabled and not inside fast Pareto sweep
    if not fast_mode and ctx.constraints.warm_start and 3 <= m <= 35:
        ci = solve_cheapest_insertion(ctx, override_weights=weights)
        seen_w = set()
        warm_perm = []
        allowed_w = set(curr_perm)
        for nid in ci.path_ids:
            idx = ctx.id_to_idx[nid]
            if idx in allowed_w and idx not in seen_w:
                seen_w.add(idx)
                warm_perm.append(idx)
        for idx in curr_perm:
            if idx not in seen_w:
                warm_perm.append(idx)
        curr_perm = warm_perm

    if m >= 2:
        curr_score = _fast_tour_score(curr_perm, origin, tables, ctx, weights)
        best_perm = curr_perm.copy()
        best_score = curr_score

        temp = s_cfg.sa_initial_temp
        cooling = s_cfg.sa_cooling_rate
        iters = s_cfg.pareto_sa_iterations if fast_mode else s_cfg.sa_iterations
        max_2opt = s_cfg.pareto_two_opt_passes if fast_mode else (12 if m > 25 else s_cfg.two_opt_max_passes)

        for step_idx in range(iters):
            if timeout_sec is not None and (time.perf_counter() - t0) > timeout_sec:
                break
            i = rng.randrange(m)
            j = rng.randrange(m)
            if i == j:
                temp *= cooling
                continue

            use_two_opt = rng.random() < 0.35
            if use_two_opt:
                a, b = (i, j) if i < j else (j, i)
                curr_perm[a : b + 1] = reversed(curr_perm[a : b + 1])
            else:
                curr_perm[i], curr_perm[j] = curr_perm[j], curr_perm[i]

            new_score = _fast_tour_score(curr_perm, origin, tables, ctx, weights)
            delta = new_score - curr_score

            if delta < 0 or (temp > 1e-9 and math.exp(-min(50.0, delta / max(1e-6, temp * 0.001))) > rng.random()):
                curr_score = new_score
                if curr_score < best_score:
                    best_score = curr_score
                    best_perm = curr_perm.copy()
                    if progress_callback is not None:
                        progress_callback(step_idx, best_score, [origin, *best_perm, origin])
            else:
                if use_two_opt:
                    curr_perm[a : b + 1] = reversed(curr_perm[a : b + 1])
                else:
                    curr_perm[i], curr_perm[j] = curr_perm[j], curr_perm[i]

            temp *= cooling

        for _ in range(max_2opt):
            improved = False
            for a in range(m - 1):
                for b in range(a + 1, m):
                    best_perm[a], best_perm[b] = best_perm[b], best_perm[a]
                    cand_score = _fast_tour_score(best_perm, origin, tables, ctx, weights)
                    if cand_score < best_score - 1e-9:
                        best_score = cand_score
                        improved = True
                    else:
                        best_perm[a], best_perm[b] = best_perm[b], best_perm[a]
            if not improved:
                break
    else:
        best_perm = curr_perm

    best_path = [origin, *best_perm, origin]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _build_solution(
        ctx,
        "simulated_annealing",
        "Simulated Annealing + 2-Opt",
        best_path,
        elapsed_ms,
        override_weights=weights,
    )


def solve_cheapest_insertion(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    origin = ctx.origin_idx
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    tables = _precompute_fast_tables(ctx)

    unvisited = [i for i in ctx.service_indices if i != origin]
    if not unvisited:
        return _build_solution(ctx, "cheapest_insertion", "Cheapest Insertion TSP", [origin], 0.0)

    furthest = max(unvisited, key=lambda idx: ctx.get_tour_edge(origin, idx).distance)
    tour = [furthest]
    unvisited.remove(furthest)

    while unvisited:
        best_score = float("inf")
        best_node = unvisited[0]
        best_pos = 0
        if len(unvisited) <= 18:
            for cand in unvisited:
                for pos in range(len(tour) + 1):
                    trial = tour[:pos] + [cand] + tour[pos:]
                    score = _fast_tour_score(trial, origin, tables, ctx, weights)
                    if score < best_score:
                        best_score = score
                        best_node = cand
                        best_pos = pos
        else:
            w_c, w_t, w_r = weights
            w_sum = max(1e-9, w_c + w_t + w_r)
            nw_c, nw_t, nw_r = w_c / w_sum, w_t / w_sum, w_r / w_sum
            _, t_mat, c_mat, er_mat, blk_mat, risks, _, _, tw_ends, _ = tables
            for cand in unvisited:
                for pos in range(len(tour) + 1):
                    prev_n = origin if pos == 0 else tour[pos - 1]
                    next_n = origin if pos == len(tour) else tour[pos]
                    if blk_mat[prev_n][cand] or blk_mat[cand][next_n]:
                        delta = 1e6
                    else:
                        dc = (c_mat[prev_n][cand] + c_mat[cand][next_n] - c_mat[prev_n][next_n]) / ctx.ref_cost
                        dt = (t_mat[prev_n][cand] + t_mat[cand][next_n] - t_mat[prev_n][next_n]) / ctx.ref_time
                        dr = (risks[cand] * (pos + 1) + er_mat[prev_n][cand] + er_mat[cand][next_n]) / ctx.ref_risk
                        urgency = 0.05 * (tw_ends[cand] / 24.0)
                        delta = nw_c * dc + nw_t * dt + nw_r * dr + nw_t * urgency
                    if delta < best_score:
                        best_score = delta
                        best_node = cand
                        best_pos = pos
        tour.insert(best_pos, best_node)
        unvisited.remove(best_node)

    full_path = [origin, *tour, origin]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _build_solution(
        ctx,
        "cheapest_insertion",
        "Cheapest Insertion TSP",
        full_path,
        elapsed_ms,
        override_weights=weights,
    )


def solve_edf_scheduler(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    origin = ctx.origin_idx
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    others = [i for i in ctx.service_indices if i != origin]
    others.sort(
        key=lambda idx: (
            ctx.nodes[idx].tw_end,
            ctx.nodes[idx].tw_start,
            ctx.get_tour_edge(origin, idx).distance,
        )
    )
    full_path = [origin, *others, origin]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _build_solution(
        ctx,
        "edf_scheduler",
        "Earliest Deadline First (EDF)",
        full_path,
        elapsed_ms,
        override_weights=weights,
    )


def solve_genetic(
    ctx: GraphContext,
    override_weights: Optional[Tuple[float, float, float]] = None,
) -> RouteSolution:
    t0 = time.perf_counter()
    s_cfg = ctx.solver_settings
    origin = ctx.origin_idx
    weights = override_weights or (
        ctx.constraints.weight_cost,
        ctx.constraints.weight_time,
        ctx.constraints.weight_risk,
    )
    tables = _precompute_fast_tables(ctx)
    base_perm = [i for i in ctx.service_indices if i != origin]
    base_set = set(base_perm)
    m = len(base_perm)

    if m < 3:
        best_path = [origin, *base_perm, origin]
        return _build_solution(
            ctx,
            "genetic",
            "Genetic Algorithm (OX1)",
            best_path,
            (time.perf_counter() - t0) * 1000.0,
            override_weights=weights,
        )

    def _extract_service_perm(sol: RouteSolution) -> List[int]:
        seen = set()
        perm = []
        for nid in sol.path_ids:
            idx = ctx.id_to_idx[nid]
            if idx in base_set and idx not in seen:
                seen.add(idx)
                perm.append(idx)
        for idx in base_perm:
            if idx not in seen:
                perm.append(idx)
        return perm

    seed = ctx.constraints.seed if ctx.constraints.seed is not None else s_cfg.ga_seed
    rng = random.Random(seed)
    pop_size = max(12, s_cfg.ga_population)
    population: List[List[int]] = []

    nn_sol = solve_nearest_neighbor(ctx, override_weights=weights)
    population.append(_extract_service_perm(nn_sol))

    edf_sol = solve_edf_scheduler(ctx, override_weights=weights)
    population.append(_extract_service_perm(edf_sol))

    if ctx.constraints.warm_start and m <= 35:
        ci_sol = solve_cheapest_insertion(ctx, override_weights=weights)
        population.append(_extract_service_perm(ci_sol))

    while len(population) < pop_size:
        cand = base_perm.copy()
        rng.shuffle(cand)
        population.append(cand)

    def ox_crossover(p1: List[int], p2: List[int]) -> List[int]:
        a, b = sorted(rng.sample(range(m), 2))
        child = [-1] * m
        child[a : b + 1] = p1[a : b + 1]
        used = set(child[a : b + 1])
        fill = [gene for gene in p2 if gene not in used]
        f_idx = 0
        for i in range(m):
            if child[i] == -1:
                child[i] = fill[f_idx]
                f_idx += 1
        return child

    best_perm = population[0]
    best_score = _fast_tour_score(best_perm, origin, tables, ctx, weights)

    for _ in range(s_cfg.ga_generations):
        scored = [(_fast_tour_score(ind, origin, tables, ctx, weights), ind) for ind in population]
        scored.sort(key=lambda x: x[0])
        if scored[0][0] < best_score:
            best_score = scored[0][0]
            best_perm = scored[0][1].copy()

        elite_cnt = max(2, pop_size // 6)
        next_pop = [ind.copy() for _, ind in scored[:elite_cnt]]
        pool_limit = max(4, pop_size // 2)

        while len(next_pop) < pop_size:
            p1 = rng.choice(scored[:pool_limit])[1]
            p2 = rng.choice(scored[:pool_limit])[1]
            child = ox_crossover(p1, p2)
            if rng.random() < s_cfg.ga_mutation_rate:
                i, j = rng.sample(range(m), 2)
                child[i], child[j] = child[j], child[i]
            next_pop.append(child)
        population = next_pop

    best_path = [origin, *best_perm, origin]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _build_solution(
        ctx,
        "genetic",
        "Genetic Algorithm (OX1)",
        best_path,
        elapsed_ms,
        override_weights=weights,
    )


def compute_tour_pareto_frontier(ctx: GraphContext) -> List[ParetoPoint]:
    steps = max(3, ctx.solver_settings.pareto_weight_steps)
    candidates: List[ParetoPoint] = []
    seen_routes = set()

    weight_configs: List[Tuple[float, float, float, str]] = [
        (1.0, 0.0, 0.0, "Min Cost"),
        (0.0, 1.0, 0.0, "Min Time"),
        (0.0, 0.0, 1.0, "Min Risk"),
    ]
    for s in range(steps):
        alpha = s / max(1, steps - 1)
        weight_configs.append((alpha * 0.5, alpha * 0.5, 1.0 - alpha, f"Sweep-{s + 1}"))

    for w_c, w_t, w_r, label in weight_configs:
        sol = solve_simulated_annealing(ctx, override_weights=(w_c, w_t, w_r), fast_mode=True)
        rt_key = tuple(sol.path_ids)
        if rt_key in seen_routes:
            continue
        seen_routes.add(rt_key)
        candidates.append(
            ParetoPoint(
                label=label,
                algorithm=sol.algorithm,
                weight_cost=round(w_c, 2),
                weight_time=round(w_t, 2),
                weight_risk=round(w_r, 2),
                total_distance=sol.total_distance,
                total_time=sol.total_time,
                total_cost=sol.total_cost,
                cumulative_risk=sol.cumulative_risk,
                is_feasible=sol.is_feasible,
                path_ids=sol.path_ids,
                path_names=sol.path_names,
            )
        )

    non_dominated: List[ParetoPoint] = []
    for p in candidates:
        dominated = any(
            (
                other.total_cost <= p.total_cost
                and other.total_time <= p.total_time
                and other.cumulative_risk <= p.cumulative_risk
                and (
                    other.total_cost < p.total_cost
                    or other.total_time < p.total_time
                    or other.cumulative_risk < p.cumulative_risk
                )
            )
            for other in candidates
        )
        if not dominated:
            non_dominated.append(p)

    return sorted(non_dominated, key=lambda x: x.total_cost)
