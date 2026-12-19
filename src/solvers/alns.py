import math
import random
import time
from typing import Dict, List, Optional, Set, Tuple

from src.graph import GraphContext
from src.schema import RouteSolution
from src.solvers.vrp_adapters import _finalize_fleet_assignments, _fixed_end, _resolve_depots


def solve_alns(
    ctx: GraphContext,
    max_iters: Optional[int] = None,
    seed: Optional[int] = None,
) -> RouteSolution:
    """Adaptive Large Neighborhood Search (ALNS) for single & heterogeneous multi-vehicle VRPTW.

    Destroy operators:
      - random_removal
      - worst_cost_removal
      - related_removal (Shaw geographic + demand + time-window similarity)
    Repair operators:
      - greedy_insertion
      - regret_2_insertion
    """
    t0 = time.perf_counter()
    s_cfg = ctx.solver_settings
    depots = _resolve_depots(ctx)
    fixed_end = _fixed_end(ctx)
    excluded = set(depots) | ({fixed_end} if fixed_end is not None else set())
    clients = [i for i in ctx.service_indices if i not in excluded]
    num_veh = max(1, ctx.constraints.num_vehicles)

    if not clients:
        return _finalize_fleet_assignments(
            ctx,
            "alns",
            "Adaptive Large Neighborhood Search (ALNS)",
            depots,
            [[] for _ in range(num_veh)],
            (time.perf_counter() - t0) * 1000.0,
            "Metaheuristic ALNS",
        )

    rng_seed = seed if seed is not None else (ctx.constraints.seed if ctx.constraints.seed is not None else s_cfg.sa_seed)
    rng = random.Random(rng_seed)

    # Precompute fast lookup tables once
    n = ctx.n
    d_mat = ctx.dist_matrix
    c_mat = [[0.0] * n for _ in range(n)]
    t_mat = [[0.0] * n for _ in range(n)]
    er_mat = [[0.0] * n for _ in range(n)]
    blk_mat = [[False] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                em = ctx.get_tour_edge(i, j)
                c_mat[i][j] = em.cost
                t_mat[i][j] = em.travel_time
                er_mat[i][j] = em.edge_risk
                blk_mat[i][j] = em.blocked

    demands = [node.demand for node in ctx.nodes]
    risks = [node.risk for node in ctx.nodes]
    tw_starts = [node.tw_start for node in ctx.nodes]
    tw_ends = [node.tw_end for node in ctx.nodes]
    svcs = [node.service_time for node in ctx.nodes]
    xs = [node.x for node in ctx.nodes]
    ys = [node.y for node in ctx.nodes]

    caps = [ctx.get_vehicle_capacity(k + 1) for k in range(num_veh)]
    spds = [ctx.get_vehicle_speed(k + 1) or ctx.speed for k in range(num_veh)]
    spd_ratios = [max(0.1, ctx.speed) / max(0.1, sp) for sp in spds]
    cost_ratios = [ctx.get_vehicle_cost_per_km(k + 1) / max(1e-9, ctx.cost_per_dist) for k in range(num_veh)]
    nw_c, nw_t, nw_r = ctx.normalized_weights()
    inv_c = nw_c / ctx.ref_cost
    inv_t = nw_t / ctx.ref_time
    inv_r = nw_r / ctx.ref_risk
    enforce_cap = ctx.constraints.enforce_capacity
    enforce_tw = ctx.constraints.enforce_time_windows
    tw_eps = s_cfg.time_window_eps
    shift_lim = ctx.constraints.vehicle_shift_hours

    # Pickup & delivery grouping so paired stops stay coupled atomically
    pd_partner: Dict[int, Tuple[int, bool]] = {}  # node -> (partner, is_pickup)
    for pair in ctx.constraints.pickup_delivery_pairs:
        if len(pair) == 2 and pair[0] in ctx.id_to_idx and pair[1] in ctx.id_to_idx:
            p_i, d_i = ctx.id_to_idx[pair[0]], ctx.id_to_idx[pair[1]]
            if p_i in clients and d_i in clients and p_i != d_i:
                pd_partner[p_i] = (d_i, True)
                pd_partner[d_i] = (p_i, False)

    def route_eval(k: int, rt: List[int]) -> Tuple[float, float, float, float, float]:
        """Return (cost, total_time, risk, load, penalty) for a single vehicle route."""
        dep = depots[k % len(depots)]
        end_n = fixed_end if fixed_end is not None else dep
        if not rt and fixed_end is None:
            return 0.0, 0.0, 0.0, 0.0, 0.0

        load_k = demands[dep] + sum(demands[u] for u in rt)
        if end_n != dep and k == 0:
            load_k += demands[end_n]
        pen = 0.0
        if enforce_cap and load_k > caps[k] + tw_eps:
            pen += (load_k - caps[k]) * s_cfg.penalty_capacity_violation

        curr_t = ctx.start_time + svcs[dep]
        cost_k = 0.0
        risk_k = 0.0
        prev = dep
        ratio = spd_ratios[k]
        c_ratio = cost_ratios[k]

        for step_i, v in enumerate(rt, start=1):
            if blk_mat[prev][v]:
                pen += s_cfg.penalty_blocked_edge
            cost_k += c_mat[prev][v] * c_ratio
            risk_k += risks[v] * step_i + er_mat[prev][v]
            arr = curr_t + t_mat[prev][v] * ratio
            if enforce_tw:
                arr = max(arr, tw_starts[v])
                if arr > tw_ends[v] + tw_eps:
                    pen += s_cfg.penalty_window_violation
            curr_t = arr + svcs[v]
            prev = v

        if blk_mat[prev][end_n]:
            pen += s_cfg.penalty_blocked_edge
        cost_k += c_mat[prev][end_n] * c_ratio
        risk_k += er_mat[prev][end_n] + (risks[end_n] * (len(rt) + 1) if end_n != dep else 0.0)
        arr = curr_t + t_mat[prev][end_n] * ratio
        if enforce_tw:
            if end_n != dep:
                arr = max(arr, tw_starts[end_n])
                if arr > tw_ends[end_n] + tw_eps:
                    pen += s_cfg.penalty_window_violation
            elif arr > tw_ends[end_n] + tw_eps:
                pen += s_cfg.penalty_window_violation
        curr_t = arr + (svcs[end_n] if end_n != dep else 0.0)

        t_k = curr_t - ctx.start_time
        if shift_lim is not None and t_k > shift_lim + tw_eps:
            pen += (t_k - shift_lim) * s_cfg.penalty_window_violation
        return cost_k, t_k, risk_k, load_k, pen

    def eval_fleet(state: List[List[int]]) -> float:
        tot_c = 0.0
        tot_r = 0.0
        max_t = 0.0
        pen = 0.0
        loads: List[float] = []
        for k, rt in enumerate(state):
            ck, tk, rk, lk, pk = route_eval(k, rt)
            tot_c += ck
            tot_r += rk
            max_t = max(max_t, tk)
            pen += pk
            loads.append(lk)
        if ctx.constraints.max_budget is not None and tot_c > ctx.constraints.max_budget + tw_eps:
            pen += (tot_c - ctx.constraints.max_budget) * s_cfg.penalty_budget_violation * s_cfg.budget_penalty_scale
        if ctx.constraints.max_risk is not None and tot_r > ctx.constraints.max_risk + tw_eps:
            pen += (tot_r - ctx.constraints.max_risk) * s_cfg.penalty_budget_violation * s_cfg.budget_penalty_scale
        bal = (
            ((max(loads) - min(loads)) / max(1.0, max(caps))) * s_cfg.fleet_balance_weight
            if (ctx.constraints.balance_loads and num_veh > 1)
            else 0.0
        )
        return inv_c * tot_c + inv_t * max_t + inv_r * tot_r + bal + pen

    def best_single_insertion(state: List[List[int]], node: int) -> List[Tuple[float, int, int]]:
        """Return candidate (delta_fleet_obj, veh_idx, insert_pos) sorted ascending."""
        base_obj = eval_fleet(state)
        options: List[Tuple[float, int, int]] = []
        for k in range(num_veh):
            rt = state[k]
            for pos in range(len(rt) + 1):
                rt.insert(pos, node)
                cand = eval_fleet(state) - base_obj
                rt.pop(pos)
                options.append((cand, k, pos))
        options.sort(key=lambda x: x[0])
        return options

    def best_pair_insertion(state: List[List[int]], pickup: int, delivery: int) -> Tuple[float, int, int, int]:
        """Insert paired pickup & delivery on the same vehicle with pickup before delivery."""
        base_obj = eval_fleet(state)
        best: Optional[Tuple[float, int, int, int]] = None
        for k in range(num_veh):
            rt = state[k]
            for p_pos in range(len(rt) + 1):
                rt.insert(p_pos, pickup)
                for d_pos in range(p_pos + 1, len(rt) + 1):
                    rt.insert(d_pos, delivery)
                    delta = eval_fleet(state) - base_obj
                    if best is None or delta < best[0]:
                        best = (delta, k, p_pos, d_pos)
                    rt.pop(d_pos)
                rt.pop(p_pos)
        return best if best is not None else (0.0, 0, 0, 1)

    def repair_greedy(state: List[List[int]], pool: List[int]) -> None:
        rem = list(pool)
        rng.shuffle(rem)
        done: Set[int] = set()
        for node in rem:
            if node in done:
                continue
            if node in pd_partner:
                partner, is_pick = pd_partner[node]
                p_n, d_n = (node, partner) if is_pick else (partner, node)
                done.add(p_n)
                done.add(d_n)
                _, k, pp, dp = best_pair_insertion(state, p_n, d_n)
                state[k].insert(pp, p_n)
                state[k].insert(dp, d_n)
            else:
                done.add(node)
                opts = best_single_insertion(state, node)
                _, k, pos = opts[0]
                state[k].insert(pos, node)

    def repair_regret2(state: List[List[int]], pool: List[int]) -> None:
        unplaced: Set[int] = set(pool)
        while unplaced:
            # Paired P&D items first if any exist in unplaced
            pair_cands: List[Tuple[int, int]] = []
            singles: List[int] = []
            seen_pairs: Set[int] = set()
            for node in unplaced:
                if node in pd_partner:
                    partner, is_pick = pd_partner[node]
                    p_n, d_n = (node, partner) if is_pick else (partner, node)
                    if p_n not in seen_pairs:
                        seen_pairs.add(p_n)
                        pair_cands.append((p_n, d_n))
                else:
                    singles.append(node)

            if not singles and pair_cands:
                p_n, d_n = pair_cands[0]
                _, k, pp, dp = best_pair_insertion(state, p_n, d_n)
                state[k].insert(pp, p_n)
                state[k].insert(dp, d_n)
                unplaced.discard(p_n)
                unplaced.discard(d_n)
                continue

            best_node = singles[0]
            best_regret = -1.0
            best_k, best_pos = 0, 0
            for node in singles:
                opts = best_single_insertion(state, node)
                regret = (opts[1][0] - opts[0][0]) if len(opts) >= 2 else 0.0
                if regret > best_regret:
                    best_regret = regret
                    best_node = node
                    best_k, best_pos = opts[0][1], opts[0][2]
            state[best_k].insert(best_pos, best_node)
            unplaced.discard(best_node)

    def destroy_nodes(state: List[List[int]], op: int, q: int) -> List[int]:
        flat = [(k, idx, u) for k, rt in enumerate(state) for idx, u in enumerate(rt)]
        if not flat:
            return []
        chosen: Set[int] = set()
        if op == 0:
            # Random removal
            for _, _, u in rng.sample(flat, min(q, len(flat))):
                chosen.add(u)
        elif op == 1:
            # Worst cost removal (highest savings when removed)
            savings_list: List[Tuple[float, int]] = []
            for k, idx, u in flat:
                rt = state[k]
                dep = depots[k % len(depots)]
                end_n = fixed_end if fixed_end is not None else dep
                prev_n = dep if idx == 0 else rt[idx - 1]
                next_n = end_n if idx == len(rt) - 1 else rt[idx + 1]
                sav = d_mat[prev_n][u] + d_mat[u][next_n] - d_mat[prev_n][next_n]
                savings_list.append((sav, u))
            savings_list.sort(reverse=True)
            for _sav_i in range(min(q, len(savings_list))):
                pick_idx = min(len(savings_list) - 1, int((rng.random() ** 2) * len(savings_list)))
                chosen.add(savings_list.pop(pick_idx)[1])
        else:
            # Related (Shaw) removal: geographic + TW start proximity
            seed_u = rng.choice(flat)[2]
            chosen.add(seed_u)
            rest = [u for _, _, u in flat if u != seed_u]
            rest.sort(
                key=lambda u: math.hypot(xs[u] - xs[seed_u], ys[u] - ys[seed_u])
                + 0.5 * abs(tw_starts[u] - tw_starts[seed_u])
            )
            for u in rest[: max(0, q - 1)]:
                chosen.add(u)

        # Include coupled P&D partners cleanly so pairs stay intact
        for u in list(chosen):
            if u in pd_partner:
                chosen.add(pd_partner[u][0])

        removed = list(chosen)
        for k in range(num_veh):
            state[k] = [u for u in state[k] if u not in chosen]
        return removed

    # Initial feasible construction via regret-2 insertion
    curr: List[List[int]] = [[] for _ in range(num_veh)]
    repair_regret2(curr, clients)
    curr_obj = eval_fleet(curr)
    best = [list(rt) for rt in curr]
    best_obj = curr_obj

    n_clients = len(clients)
    iters = max_iters if max_iters is not None else min(160, max(40, 2600 // max(1, n_clients)))
    d_weights = [1.0, 1.0, 1.0]
    r_weights = [1.0, 1.0]
    temp = max(0.05, curr_obj * 0.12)
    cooling = 0.97

    def pick_weighted(weights_list: List[float]) -> int:
        tot = sum(weights_list)
        r_val = rng.random() * tot
        acc = 0.0
        for idx, w in enumerate(weights_list):
            acc += w
            if r_val <= acc:
                return idx
        return len(weights_list) - 1

    for _ in range(iters):
        d_op = pick_weighted(d_weights)
        r_op = pick_weighted(r_weights)
        q_cnt = max(1, min(n_clients, rng.randint(max(1, n_clients // 6), max(2, n_clients // 2))))

        cand = [list(rt) for rt in curr]
        removed = destroy_nodes(cand, d_op, q_cnt)
        if r_op == 0:
            repair_greedy(cand, removed)
        else:
            repair_regret2(cand, removed)

        cand_obj = eval_fleet(cand)
        delta = cand_obj - curr_obj
        reward = 0.0

        if cand_obj < best_obj - 1e-9:
            best = [list(rt) for rt in cand]
            best_obj = cand_obj
            curr = cand
            curr_obj = cand_obj
            reward = 6.0
        elif delta < 0:
            curr = cand
            curr_obj = cand_obj
            reward = 3.0
        elif temp > 1e-6 and math.exp(-min(50.0, delta / temp)) > rng.random():
            curr = cand
            curr_obj = cand_obj
            reward = 1.0

        rho = 0.25
        d_weights[d_op] = (1.0 - rho) * d_weights[d_op] + rho * max(0.1, reward)
        r_weights[r_op] = (1.0 - rho) * r_weights[r_op] + rho * max(0.1, reward)
        temp *= cooling

    return _finalize_fleet_assignments(
        ctx,
        "alns",
        "Adaptive Large Neighborhood Search (ALNS)",
        depots,
        best,
        (time.perf_counter() - t0) * 1000.0,
        "Metaheuristic ALNS",
    )
