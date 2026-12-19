import importlib.util
import math
import random
import time
from typing import Any, Dict, List, Optional, Tuple

from src.graph import GraphContext
from src.schema import RouteSolution, ScheduleStop, VehicleRoute

try:
    import pyvrp
    from pyvrp.stop import MaxRuntime

    HAS_PYVRP = True
except ImportError:
    HAS_PYVRP = False

try:
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    HAS_ORTOOLS = True
except ImportError:
    HAS_ORTOOLS = False


def list_vrp_backends() -> List[Dict[str, object]]:
    """Return available interchangeable VRP solver adapters (vrp-model style)."""
    return [
        {"id": "pyvrp", "name": "PyVRP (HGS-VRPTW)", "available": HAS_PYVRP},
        {"id": "ortools", "name": "OR-Tools (VRPTW)", "available": HAS_ORTOOLS},
        {
            "id": "vroom",
            "name": "VROOM",
            "available": importlib.util.find_spec("vroom") is not None,
        },
        {
            "id": "nextroute",
            "name": "Nextroute",
            "available": importlib.util.find_spec("nextroute") is not None,
        },
    ]


def _resolve_depots(ctx: GraphContext) -> List[int]:
    depots: List[int] = []
    for did in ctx.constraints.depot_ids:
        if did in ctx.id_to_idx and ctx.id_to_idx[did] not in depots:
            depots.append(ctx.id_to_idx[did])
    if not depots:
        depots = [ctx.origin_idx]
    return depots


def _fixed_end(ctx: GraphContext) -> Optional[int]:
    return ctx.dest_idx if ctx.has_fixed_dest else None


def _assemble_fleet_solution(
    ctx: GraphContext,
    algorithm: str,
    display_name: str,
    raw_routes: List[Tuple[int, List[int]]],
    elapsed_ms: float,
    theoretical_bound: Optional[str] = None,
    route_capacities: Optional[List[float]] = None,
    route_speeds: Optional[List[float]] = None,
    route_vehicle_ids: Optional[List[int]] = None,
) -> RouteSolution:
    """Evaluate per-vehicle routes (expanding metric closure legs) into a unified RouteSolution."""
    vehicle_routes: List[VehicleRoute] = []
    merged_schedule: List[ScheduleStop] = []
    combined_path_ids: List[str] = []
    combined_path_names: List[str] = []
    violations: List[str] = []

    tot_dist = 0.0
    tot_cost = 0.0
    tot_risk = 0.0
    tot_load = 0.0
    max_time = 0.0
    loads: List[float] = []

    for idx_r, (depot_idx, seq) in enumerate(raw_routes):
        if len(seq) < 2:
            continue
        v_num = (
            route_vehicle_ids[idx_r]
            if route_vehicle_ids and idx_r < len(route_vehicle_ids)
            else idx_r + 1
        )
        expanded, serve_mask = ctx.expand_tour_indices(seq)
        if idx_r > 0 and ctx.has_fixed_dest and expanded and expanded[-1] == ctx.dest_idx:
            serve_mask[-1] = False
        cap_ovr = (
            route_capacities[idx_r]
            if route_capacities and idx_r < len(route_capacities)
            else None
        )
        spd_ovr = (
            route_speeds[idx_r]
            if route_speeds and idx_r < len(route_speeds)
            else None
        )
        mil_val = ctx.get_vehicle_mileage(v_num)
        cpd_val = ctx.get_vehicle_cost_per_km(v_num)
        ev = ctx.evaluate_path(
            expanded,
            mode="tour",
            serve_mask=serve_mask,
            vehicle_id=v_num,
            capacity_override=cap_ovr,
            speed_override=spd_ovr,
            cost_per_km_override=cpd_val,
        )

        tot_dist += ev["total_distance"]
        tot_cost += ev["total_cost"]
        tot_risk += ev["cumulative_risk"]
        tot_load += ev["total_load"]
        max_time = max(max_time, ev["total_time"])
        loads.append(ev["total_load"])
        violations.extend([f"[V{v_num}] {v}" for v in ev["violations"]])

        p_ids = [ctx.nodes[i].id for i in expanded]
        p_names = [ctx.nodes[i].name for i in expanded]
        vehicle_routes.append(
            VehicleRoute(
                vehicle_id=v_num,
                depot_id=ctx.nodes[depot_idx].id,
                path_ids=p_ids,
                path_names=p_names,
                total_distance=ev["total_distance"],
                total_time=ev["total_time"],
                total_cost=ev["total_cost"],
                total_load=ev["total_load"],
                capacity_limit=cap_ovr if cap_ovr is not None else ctx.get_vehicle_capacity(v_num),
                avg_speed=spd_ovr if spd_ovr is not None else ctx.get_vehicle_speed(v_num),
                mileage_km_per_l=mil_val,
                breaks_taken=ev.get("breaks_taken", 0),
                schedule=ev["schedule"],
            )
        )
        merged_schedule.extend(ev["schedule"])
        if not combined_path_ids:
            combined_path_ids = p_ids
            combined_path_names = p_names

    if len(vehicle_routes) == 1:
        vr = vehicle_routes[0]
        expanded, serve_mask = ctx.expand_tour_indices(raw_routes[0][1])
        ev = ctx.evaluate_path(
            expanded,
            mode="tour",
            serve_mask=serve_mask,
            vehicle_id=vr.vehicle_id,
            capacity_override=vr.capacity_limit,
            speed_override=vr.avg_speed,
            cost_per_km_override=ctx.get_vehicle_cost_per_km(vr.vehicle_id),
        )
        return RouteSolution(
            algorithm=algorithm,
            display_name=display_name,
            mode="tour",
            path_ids=vr.path_ids,
            path_names=vr.path_names,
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
            theoretical_bound=theoretical_bound,
            vehicle_routes=vehicle_routes,
        )

    nw_c, nw_t, nw_r = ctx.normalized_weights()
    load_imbalance = (max(loads) - min(loads)) / max(1.0, ctx.capacity) if len(loads) > 1 else 0.0
    balance_term = ctx.solver_settings.fleet_balance_weight * load_imbalance if ctx.constraints.balance_loads else 0.0
    obj = (
        nw_c * (tot_cost / ctx.ref_cost)
        + nw_t * (max_time / ctx.ref_time)
        + nw_r * (tot_risk / ctx.ref_risk)
        + balance_term
        + len(violations) * 50.0
    )
    return RouteSolution(
        algorithm=algorithm,
        display_name=display_name,
        mode="tour",
        path_ids=combined_path_ids,
        path_names=combined_path_names,
        total_distance=round(tot_dist, 4),
        total_time=round(max_time, 3),
        total_cost=round(tot_cost, 2),
        cumulative_risk=round(tot_risk, 2),
        total_load=round(tot_load, 2),
        objective_score=round(obj, 4),
        runtime_ms=round(elapsed_ms, 3),
        is_feasible=len(violations) == 0 and len(vehicle_routes) > 0,
        violations=violations if vehicle_routes else ["No feasible vehicle routes found"],
        schedule=merged_schedule,
        theoretical_bound=theoretical_bound,
        vehicle_routes=vehicle_routes,
    )


def solve_pyvrp(ctx: GraphContext, runtime_sec: float = 0.45) -> RouteSolution:
    t0 = time.perf_counter()
    if not HAS_PYVRP:
        fb = solve_fleet_dispatch(ctx, algorithm_id="pyvrp", display_name="PyVRP (Unavailable Fallback)")
        fb.capability_warnings.append("PyVRP is not installed; explicitly fell back to Built-in Fleet Dispatch.")
        return fb

    depots = _resolve_depots(ctx)
    fixed_end = _fixed_end(ctx)
    excluded = set(depots) | ({fixed_end} if fixed_end is not None else set())
    clients = [i for i in ctx.service_indices if i not in excluded]

    if not clients:
        end_n = fixed_end if fixed_end is not None else depots[0]
        return _assemble_fleet_solution(
            ctx, "pyvrp", "PyVRP (HGS-VRPTW)", [(depots[0], [depots[0], end_n])], (time.perf_counter() - t0) * 1000.0
        )

    scale = ctx.solver_settings.vrp_cost_scale
    m = pyvrp.Model()
    loc_by_idx: Dict[int, Any] = {}
    depot_objs: List[Tuple[int, Any]] = []

    enforce_tw = ctx.constraints.enforce_time_windows
    enforce_cap = ctx.constraints.enforce_capacity
    start_t_scaled = int(round(ctx.start_time * scale))
    max_tw_default = 2400 * scale

    for d_idx in depots:
        n = ctx.nodes[d_idx]
        loc = m.add_location(x=int(round(n.x * scale)), y=int(round(n.y * scale)))
        tw_e = max(start_t_scaled, int(round(n.tw_start * scale))) if enforce_tw else 0
        tw_l = int(round(n.tw_end * scale)) if enforce_tw else max_tw_default
        dep = m.add_depot(loc, tw_early=tw_e, tw_late=max(tw_e, tw_l), service_duration=int(round(n.service_time * scale)), name=n.id)
        loc_by_idx[d_idx] = loc
        depot_objs.append((d_idx, dep))

    end_dep_obj = None
    if fixed_end is not None and fixed_end not in loc_by_idx:
        n = ctx.nodes[fixed_end]
        loc = m.add_location(x=int(round(n.x * scale)), y=int(round(n.y * scale)))
        tw_e = max(start_t_scaled, int(round(n.tw_start * scale))) if enforce_tw else 0
        tw_l = int(round(n.tw_end * scale)) if enforce_tw else max_tw_default
        end_dep_obj = m.add_depot(loc, tw_early=tw_e, tw_late=max(tw_e, tw_l), service_duration=int(round(n.service_time * scale)), name=n.id)
        loc_by_idx[fixed_end] = loc

    for c_idx in clients:
        n = ctx.nodes[c_idx]
        loc = m.add_location(x=int(round(n.x * scale)), y=int(round(n.y * scale)))
        dem = max(0, int(round(n.demand * 10))) if enforce_cap else 0
        tw_e = int(round(n.tw_start * scale)) if enforce_tw else 0
        tw_l = int(round(n.tw_end * scale)) if enforce_tw else max_tw_default
        m.add_client(
            loc,
            delivery=[dem],
            service_duration=int(round(n.service_time * scale)),
            tw_early=tw_e,
            tw_late=max(tw_e, tw_l),
            name=n.id,
        )
        loc_by_idx[c_idx] = loc

    num_veh = max(1, ctx.constraints.num_vehicles)
    shift_scaled = (
        int(round(ctx.constraints.vehicle_shift_hours * scale))
        if ctx.constraints.vehicle_shift_hours is not None
        else max_tw_default
    )
    nw_c, nw_t, nw_r = ctx.normalized_weights()
    unit_dc = max(1, int(round(nw_c * scale)))
    unit_tc = max(1, int(round((nw_t + 0.5 * nw_r) * scale)))

    # Group vehicles by (depot_pos, capacity, speed) so heterogeneous fleets are modeled cleanly
    grouped: Dict[Tuple[int, float, float], int] = {}
    for v_idx in range(num_veh):
        depot_pos = v_idx % len(depot_objs)
        cap_val = ctx.get_vehicle_capacity(v_idx + 1)
        spd_val = ctx.get_vehicle_speed(v_idx + 1)
        eff_spd = spd_val if spd_val is not None else ctx.speed
        grouped[(depot_pos, cap_val, eff_spd)] = grouped.get((depot_pos, cap_val, eff_spd), 0) + 1

    type_caps: List[float] = []
    type_spds: List[float] = []
    for (depot_pos, cap_val, spd_val), v_count in grouped.items():
        d_idx, dep_obj = depot_objs[depot_pos]
        cap_scaled = max(1, int(round(cap_val * 10))) if enforce_cap else 10**7
        type_caps.append(cap_val)
        type_spds.append(spd_val)
        m.add_vehicle_type(
            num_available=v_count,
            capacity=[cap_scaled],
            start_depot=dep_obj,
            end_depot=end_dep_obj if end_dep_obj is not None else dep_obj,
            tw_early=start_t_scaled,
            tw_late=max_tw_default,
            shift_duration=shift_scaled,
            unit_distance_cost=unit_dc,
            unit_duration_cost=unit_tc,
            name=f"veh_{d_idx}_{len(type_caps)}",
        )

    all_nodes = list(dict.fromkeys(depots + ([fixed_end] if fixed_end is not None else []) + clients))
    for u in all_nodes:
        for v in all_nodes:
            if u == v:
                continue
            em = ctx.get_tour_edge(u, v)
            if em.blocked:
                continue
            dist_i = max(1, int(round((em.cost / max(0.1, ctx.cost_per_dist)) * scale)))
            dur_i = max(1, int(round(em.travel_time * scale)))
            m.add_edge(loc_by_idx[u], loc_by_idx[v], distance=dist_i, duration=dur_i)

    res = m.solve(stop=MaxRuntime(runtime_sec), seed=ctx.solver_settings.sa_seed, display=False)
    raw_routes: List[Tuple[int, List[int]]] = []
    route_caps: List[float] = []
    route_spds: List[float] = []
    for rt in res.best.routes():
        dep_graph_idx = depots[rt.start_depot()]
        end_graph_idx = fixed_end if fixed_end is not None else dep_graph_idx
        visits = [clients[act.idx] for act in rt if act.is_client()]
        if visits:
            raw_routes.append((dep_graph_idx, [dep_graph_idx, *visits, end_graph_idx]))
            route_caps.append(type_caps[rt.vehicle_type()])
            route_spds.append(type_spds[rt.vehicle_type()])

    if not raw_routes:
        fb = solve_fleet_dispatch(ctx, algorithm_id="pyvrp", display_name="PyVRP (No Solution Fallback)")
        fb.capability_warnings.append("PyVRP produced no valid routes; explicitly fell back to Built-in Fleet Dispatch.")
        return fb

    elapsed = (time.perf_counter() - t0) * 1000.0
    return _assemble_fleet_solution(
        ctx,
        "pyvrp",
        "PyVRP (HGS-VRPTW)",
        raw_routes,
        elapsed,
        theoretical_bound="SOTA HGS",
        route_capacities=route_caps,
        route_speeds=route_spds,
    )


def solve_ortools(ctx: GraphContext, runtime_sec: float = 0.6) -> RouteSolution:
    t0 = time.perf_counter()
    if not HAS_ORTOOLS:
        fb = solve_fleet_dispatch(ctx, algorithm_id="ortools", display_name="OR-Tools (Unavailable Fallback)")
        fb.capability_warnings.append("OR-Tools is not installed; explicitly fell back to Built-in Fleet Dispatch.")
        return fb

    depots = _resolve_depots(ctx)
    fixed_end = _fixed_end(ctx)
    depot_set = set(depots) | ({fixed_end} if fixed_end is not None else set())
    clients = [i for i in ctx.service_indices if i not in depot_set]
    end_list = [fixed_end] if (fixed_end is not None and fixed_end not in depots) else []
    ordered = depots + end_list + clients
    if not clients:
        end_n = fixed_end if fixed_end is not None else depots[0]
        return _assemble_fleet_solution(
            ctx, "ortools", "OR-Tools (VRPTW)", [(depots[0], [depots[0], end_n])], (time.perf_counter() - t0) * 1000.0
        )

    graph_to_pos = {g_idx: pos for pos, g_idx in enumerate(ordered)}
    num_veh = max(1, ctx.constraints.num_vehicles)
    starts = [graph_to_pos[depots[k % len(depots)]] for k in range(num_veh)]
    ends = [graph_to_pos[fixed_end]] * num_veh if fixed_end is not None else list(starts)

    manager = pywrapcp.RoutingIndexManager(len(ordered), num_veh, starts, ends)
    routing = pywrapcp.RoutingModel(manager)

    scale = ctx.solver_settings.vrp_cost_scale
    obj_scale = ctx.solver_settings.vrp_obj_scale
    nw_c, nw_t, nw_r = ctx.normalized_weights()

    def cost_cb(from_index: int, to_index: int) -> int:
        u = ordered[manager.IndexToNode(from_index)]
        v = ordered[manager.IndexToNode(to_index)]
        if u == v:
            return 0
        em = ctx.get_tour_edge(u, v)
        if em.blocked:
            return 10**8
        obj_val = (
            nw_c * (em.cost / ctx.ref_cost)
            + nw_t * (em.travel_time / ctx.ref_time)
            + nw_r * ((ctx.nodes[v].risk + em.edge_risk) / ctx.ref_risk)
        )
        return max(1, int(round(obj_val * obj_scale)))

    transit_cb_idx = routing.RegisterTransitCallback(cost_cb)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_cb_idx)

    # Time Dimension
    def time_cb(from_index: int, to_index: int) -> int:
        u = ordered[manager.IndexToNode(from_index)]
        v = ordered[manager.IndexToNode(to_index)]
        svc = int(round(ctx.nodes[u].service_time * scale))
        if u == v:
            return svc
        em = ctx.get_tour_edge(u, v)
        travel = int(round(em.travel_time * scale)) if not em.blocked else 10**6
        return svc + travel

    time_cb_idx = routing.RegisterTransitCallback(time_cb)
    horizon = 48 * scale
    routing.AddDimension(time_cb_idx, horizon, horizon, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")

    start_scaled = int(round(ctx.start_time * scale))
    enforce_tw = ctx.constraints.enforce_time_windows
    for pos, g_idx in enumerate(ordered):
        node = ctx.nodes[g_idx]
        if g_idx in depot_set:
            continue
        idx = manager.NodeToIndex(pos)
        if enforce_tw:
            time_dim.CumulVar(idx).SetRange(
                max(start_scaled, int(round(node.tw_start * scale))),
                max(start_scaled, int(round(node.tw_end * scale))),
            )

    for v_id in range(num_veh):
        time_dim.CumulVar(routing.Start(v_id)).SetRange(start_scaled, start_scaled)
        if ctx.constraints.vehicle_shift_hours is not None:
            shift_end = start_scaled + int(round(ctx.constraints.vehicle_shift_hours * scale))
            time_dim.CumulVar(routing.End(v_id)).SetMax(shift_end)

    # Capacity Dimension + optional load balancing
    def demand_cb(from_index: int) -> int:
        u = ordered[manager.IndexToNode(from_index)]
        return 0 if u in depot_set else max(0, int(round(ctx.nodes[u].demand * 10)))

    demand_cb_idx = routing.RegisterUnaryTransitCallback(demand_cb)
    cap_vec = [
        max(1, int(round(ctx.get_vehicle_capacity(v_id + 1) * 10))) if ctx.constraints.enforce_capacity else 10**7
        for v_id in range(num_veh)
    ]
    routing.AddDimensionWithVehicleCapacity(demand_cb_idx, 0, cap_vec, True, "Capacity")
    cap_dim = routing.GetDimensionOrDie("Capacity")
    if ctx.constraints.balance_loads and num_veh > 1:
        cap_dim.SetGlobalSpanCostCoefficient(50)

    # Pickup & Delivery pairs
    for pair in ctx.constraints.pickup_delivery_pairs:
        if len(pair) == 2 and pair[0] in ctx.id_to_idx and pair[1] in ctx.id_to_idx:
            p_g, d_g = ctx.id_to_idx[pair[0]], ctx.id_to_idx[pair[1]]
            if p_g in graph_to_pos and d_g in graph_to_pos:
                p_idx = manager.NodeToIndex(graph_to_pos[p_g])
                d_idx = manager.NodeToIndex(graph_to_pos[d_g])
                routing.AddPickupAndDelivery(p_idx, d_idx)
                routing.solver().Add(routing.VehicleVar(p_idx) == routing.VehicleVar(d_idx))
                routing.solver().Add(time_dim.CumulVar(p_idx) <= time_dim.CumulVar(d_idx))

    search_params = pywrapcp.DefaultRoutingSearchParameters()
    search_params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    search_params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    search_params.time_limit.FromMilliseconds(max(150, int(runtime_sec * 1000)))

    solution = routing.SolveWithParameters(search_params)
    if solution is None:
        fb = solve_fleet_dispatch(ctx, algorithm_id="ortools", display_name="OR-Tools (VRPTW Fallback)")
        fb.capability_warnings.append("OR-Tools solver returned None; explicitly fell back to Built-in Fleet Dispatch.")
        return fb

    raw_routes: List[Tuple[int, List[int]]] = []
    route_caps: List[float] = []
    route_spds: List[float] = []
    for v_id in range(num_veh):
        idx = routing.Start(v_id)
        seq: List[int] = []
        while not routing.IsEnd(idx):
            seq.append(ordered[manager.IndexToNode(idx)])
            idx = solution.Value(routing.NextVar(idx))
        seq.append(ordered[manager.IndexToNode(idx)])
        if len(seq) > 2:
            raw_routes.append((seq[0], seq))
            route_caps.append(ctx.get_vehicle_capacity(v_id + 1))
            v_spd = ctx.get_vehicle_speed(v_id + 1)
            route_spds.append(v_spd if v_spd is not None else ctx.speed)

    elapsed = (time.perf_counter() - t0) * 1000.0
    return _assemble_fleet_solution(
        ctx,
        "ortools",
        "OR-Tools (VRPTW)",
        raw_routes,
        elapsed,
        theoretical_bound="SOTA VRPTW",
        route_capacities=route_caps,
        route_speeds=route_spds,
    )


def solve_fleet_dispatch(
    ctx: GraphContext,
    algorithm_id: str = "fleet_dispatch",
    display_name: str = "Multi-Vehicle Fleet Dispatch",
) -> RouteSolution:
    """Built-in multi-vehicle, multi-depot dispatcher supporting load balancing, shifts & breaks."""
    t0 = time.perf_counter()
    depots = _resolve_depots(ctx)
    fixed_end = _fixed_end(ctx)
    depot_set = set(depots) | ({fixed_end} if fixed_end is not None else set())
    clients = [i for i in ctx.service_indices if i not in depot_set]
    num_veh = max(1, ctx.constraints.num_vehicles)

    if not clients:
        end_n = fixed_end if fixed_end is not None else depots[0]
        return _assemble_fleet_solution(
            ctx, algorithm_id, display_name, [(depots[0], [depots[0], end_n])], (time.perf_counter() - t0) * 1000.0
        )

    # Pair pickup-delivery nodes so both go to the same vehicle in order
    pd_delivery_for_pickup: Dict[int, int] = {}
    pd_pickups_of_delivery: set[int] = set()
    for pair in ctx.constraints.pickup_delivery_pairs:
        if len(pair) == 2 and pair[0] in ctx.id_to_idx and pair[1] in ctx.id_to_idx:
            p_i, d_i = ctx.id_to_idx[pair[0]], ctx.id_to_idx[pair[1]]
            if p_i in clients and d_i in clients and p_i != d_i:
                pd_delivery_for_pickup[p_i] = d_i
                pd_pickups_of_delivery.add(d_i)

    veh_routes: List[List[int]] = [[depots[k % len(depots)]] for k in range(num_veh)]
    veh_loads: List[float] = [ctx.nodes[depots[k % len(depots)]].demand for k in range(num_veh)]
    remaining = [c for c in clients if c not in pd_pickups_of_delivery]
    remaining.sort(key=lambda idx: (ctx.nodes[idx].tw_end, ctx.nodes[idx].tw_start))

    for c_idx in remaining:
        best_v = 0
        best_cost = float("inf")
        pair_del = pd_delivery_for_pickup.get(c_idx)
        add_load = ctx.nodes[c_idx].demand + (ctx.nodes[pair_del].demand if pair_del is not None else 0.0)

        for v_id in range(num_veh):
            last = veh_routes[v_id][-1]
            em = ctx.get_tour_edge(last, c_idx)
            v_cap = ctx.get_vehicle_capacity(v_id + 1)
            cap_pen = max(0.0, (veh_loads[v_id] + add_load) - v_cap) * 200.0 if ctx.constraints.enforce_capacity else 0.0
            bal_pen = veh_loads[v_id] * 1.5 if ctx.constraints.balance_loads else 0.0
            cand = em.distance + cap_pen + bal_pen + (1e5 if em.blocked else 0.0)
            if cand < best_cost:
                best_cost = cand
                best_v = v_id

        veh_routes[best_v].append(c_idx)
        veh_loads[best_v] += ctx.nodes[c_idx].demand
        if pair_del is not None:
            veh_routes[best_v].append(pair_del)
            veh_loads[best_v] += ctx.nodes[pair_del].demand

    raw_routes: List[Tuple[int, List[int]]] = []
    route_caps: List[float] = []
    route_spds: List[float] = []
    route_vids: List[int] = []
    for k, rt in enumerate(veh_routes):
        if len(rt) > 1:
            dep = rt[0]
            end_n = fixed_end if fixed_end is not None else dep
            raw_routes.append((dep, [*rt, end_n]))
            route_caps.append(ctx.get_vehicle_capacity(k + 1))
            v_spd = ctx.get_vehicle_speed(k + 1)
            route_spds.append(v_spd if v_spd is not None else ctx.speed)
            route_vids.append(k + 1)

    elapsed = (time.perf_counter() - t0) * 1000.0
    return _assemble_fleet_solution(
        ctx,
        algorithm_id,
        display_name,
        raw_routes,
        elapsed,
        route_capacities=route_caps,
        route_speeds=route_spds,
        route_vehicle_ids=route_vids,
    )


def _finalize_fleet_assignments(
    ctx: GraphContext,
    algorithm_id: str,
    display_name: str,
    depots: List[int],
    veh_routes: List[List[int]],
    elapsed_ms: float,
    theoretical_bound: Optional[str] = None,
) -> RouteSolution:
    raw_routes: List[Tuple[int, List[int]]] = []
    route_caps: List[float] = []
    route_spds: List[float] = []
    route_vids: List[int] = []
    fixed_end = _fixed_end(ctx)
    has_any = any(veh_routes)
    for k, stops in enumerate(veh_routes):
        if stops or (not has_any and k == 0 and fixed_end is not None):
            dep = depots[k % len(depots)]
            end_n = fixed_end if fixed_end is not None else dep
            raw_routes.append((dep, [dep, *stops, end_n]))
            route_caps.append(ctx.get_vehicle_capacity(k + 1))
            v_spd = ctx.get_vehicle_speed(k + 1)
            route_spds.append(v_spd if v_spd is not None else ctx.speed)
            route_vids.append(k + 1)
    return _assemble_fleet_solution(
        ctx,
        algorithm_id,
        display_name,
        raw_routes,
        elapsed_ms,
        theoretical_bound=theoretical_bound,
        route_capacities=route_caps,
        route_speeds=route_spds,
        route_vehicle_ids=route_vids,
    )


def solve_clarke_wright(ctx: GraphContext) -> RouteSolution:
    """Clarke-Wright parallel savings VRP respecting per-vehicle capacities and speeds."""
    t0 = time.perf_counter()
    depots = _resolve_depots(ctx)
    fixed_end = _fixed_end(ctx)
    depot_set = set(depots) | ({fixed_end} if fixed_end is not None else set())
    clients = [i for i in ctx.service_indices if i not in depot_set]
    num_veh = max(1, ctx.constraints.num_vehicles)
    origin = depots[0]
    end_node = fixed_end if fixed_end is not None else origin

    if not clients:
        return _finalize_fleet_assignments(
            ctx, "clarke_wright", "Clarke-Wright Savings VRP", depots, [[]], 0.0, "Constructive Savings"
        )

    routes: Dict[int, List[int]] = {i: [c] for i, c in enumerate(clients)}
    node_to_route: Dict[int, int] = {c: i for i, c in enumerate(clients)}
    route_loads: Dict[int, float] = {i: ctx.nodes[c].demand for i, c in enumerate(clients)}
    max_cap = max(ctx.get_vehicle_capacity(v + 1) for v in range(num_veh)) if ctx.constraints.enforce_capacity else float("inf")

    def leg_cost(u: int, v: int) -> float:
        em = ctx.get_tour_edge(u, v)
        return em.distance + (ctx.solver_settings.blocked_hop_penalty if em.blocked else 0.0)

    savings = [
        (leg_cost(origin, u) + leg_cost(v, end_node) - leg_cost(u, v), u, v)
        for u in clients
        for v in clients
        if u != v
    ]
    savings.sort(key=lambda x: x[0], reverse=True)

    for sav, u, v in savings:
        if sav <= 0 and len(routes) <= num_veh:
            break
        ru, rv = node_to_route[u], node_to_route[v]
        if ru == rv:
            continue
        seq_u, seq_v = routes[ru], routes[rv]
        if seq_u[-1] != u or seq_v[0] != v:
            continue
        merged_load = route_loads[ru] + route_loads[rv]
        if merged_load > max_cap + ctx.solver_settings.time_window_eps:
            continue
        routes[ru] = seq_u + seq_v
        route_loads[ru] = merged_load
        for node in seq_v:
            node_to_route[node] = ru
        del routes[rv]
        del route_loads[rv]

    # Pack merged chains onto fleet slots (largest chains first into highest-capacity vehicles)
    sorted_chains = sorted(routes.values(), key=lambda seq: sum(ctx.nodes[c].demand for c in seq), reverse=True)
    veh_slots = sorted(range(num_veh), key=lambda k: ctx.get_vehicle_capacity(k + 1), reverse=True)
    veh_routes: List[List[int]] = [[] for _ in range(num_veh)]
    for idx, chain in enumerate(sorted_chains):
        if idx < num_veh:
            veh_routes[veh_slots[idx]].extend(chain)
        else:
            best_v = min(range(num_veh), key=lambda k: sum(ctx.nodes[c].demand for c in veh_routes[k]))
            veh_routes[best_v].extend(chain)

    return _finalize_fleet_assignments(
        ctx,
        "clarke_wright",
        "Clarke-Wright Savings VRP",
        depots,
        veh_routes,
        (time.perf_counter() - t0) * 1000.0,
        "Constructive Savings",
    )


def solve_sweep_vrp(ctx: GraphContext) -> RouteSolution:
    """Polar angle Sweep clustering + nearest-neighbor intra-route ordering."""
    t0 = time.perf_counter()
    depots = _resolve_depots(ctx)
    fixed_end = _fixed_end(ctx)
    depot_set = set(depots) | ({fixed_end} if fixed_end is not None else set())
    clients = [i for i in ctx.service_indices if i not in depot_set]
    num_veh = max(1, ctx.constraints.num_vehicles)
    origin_node = ctx.nodes[depots[0]]

    clients_sorted = sorted(
        clients,
        key=lambda i: (
            math.atan2(ctx.nodes[i].y - origin_node.y, ctx.nodes[i].x - origin_node.x),
            ctx.get_tour_edge(depots[0], i).distance,
        ),
    )

    veh_routes: List[List[int]] = [[] for _ in range(num_veh)]
    veh_loads: List[float] = [0.0 for _ in range(num_veh)]
    caps = [ctx.get_vehicle_capacity(k + 1) for k in range(num_veh)]

    v_idx = 0
    for c in clients_sorted:
        dem = ctx.nodes[c].demand
        while (
            v_idx < num_veh - 1
            and ctx.constraints.enforce_capacity
            and veh_loads[v_idx] + dem > caps[v_idx] + ctx.solver_settings.time_window_eps
        ):
            v_idx += 1
        veh_routes[v_idx].append(c)
        veh_loads[v_idx] += dem

    # Order each vehicle's assigned stops by nearest neighbor from depot
    ordered_routes: List[List[int]] = []
    for k, stops in enumerate(veh_routes):
        cur = depots[k % len(depots)]
        rem = list(stops)
        seq: List[int] = []
        while rem:
            nxt = min(rem, key=lambda j: ctx.get_tour_edge(cur, j).distance)
            rem.remove(nxt)
            seq.append(nxt)
            cur = nxt
        ordered_routes.append(seq)

    return _finalize_fleet_assignments(
        ctx,
        "sweep_vrp",
        "Polar Sweep VRP",
        depots,
        ordered_routes,
        (time.perf_counter() - t0) * 1000.0,
        "Geometric Clustering",
    )


def solve_fleet_sa(ctx: GraphContext) -> RouteSolution:
    """Multi-vehicle Simulated Annealing optimizing heterogeneous fleet routes & balance."""
    t0 = time.perf_counter()
    s_cfg = ctx.solver_settings
    depots = _resolve_depots(ctx)
    fixed_end = _fixed_end(ctx)
    depot_set = set(depots) | ({fixed_end} if fixed_end is not None else set())
    clients = [i for i in ctx.service_indices if i not in depot_set]
    num_veh = max(1, ctx.constraints.num_vehicles)

    # Warm-start from Polar Sweep or Greedy Dispatch assignments
    seed_sol = solve_sweep_vrp(ctx)
    veh_routes: List[List[int]] = [[] for _ in range(num_veh)]
    for idx, vr in enumerate(seed_sol.vehicle_routes):
        if idx < num_veh:
            veh_routes[idx] = [ctx.id_to_idx[nid] for nid in vr.path_ids if ctx.id_to_idx[nid] not in depot_set]

    covered = {c for rt in veh_routes for c in rt}
    for c in clients:
        if c not in covered:
            veh_routes[0].append(c)

    nw_c, nw_t, nw_r = ctx.normalized_weights()
    caps = [ctx.get_vehicle_capacity(k + 1) for k in range(num_veh)]
    spds = [ctx.get_vehicle_speed(k + 1) or ctx.speed for k in range(num_veh)]
    cost_ratios = [ctx.get_vehicle_cost_per_km(k + 1) / max(1e-9, ctx.cost_per_dist) for k in range(num_veh)]

    def fast_score(state: List[List[int]]) -> float:
        tot_c, tot_r, max_t, penalty = 0.0, 0.0, 0.0, 0.0
        loads: List[float] = []
        for k, rt in enumerate(state):
            dep = depots[k % len(depots)]
            end_n = fixed_end if fixed_end is not None else dep
            if not rt:
                loads.append(0.0)
                continue
            seq = [dep, *rt, end_n]
            load_k = ctx.nodes[dep].demand + sum(ctx.nodes[n].demand for n in rt) + (ctx.nodes[end_n].demand if (end_n != dep and k == 0) else 0.0)
            loads.append(load_k)
            if ctx.constraints.enforce_capacity and load_k > caps[k]:
                penalty += (load_k - caps[k]) * s_cfg.penalty_capacity_violation
            t_k = 0.0
            prev = seq[0]
            c_ratio = cost_ratios[k]
            for step_i, nxt in enumerate(seq[1:], start=1):
                em = ctx.get_tour_edge(prev, nxt)
                if em.blocked:
                    penalty += s_cfg.penalty_blocked_edge
                tot_c += em.cost * c_ratio
                eff_spd = min(spds[k], em.base_speed)
                t_k += (em.distance / max(0.1, eff_spd)) * em.traffic_factor + ctx.nodes[nxt].service_time
                tot_r += em.edge_risk + (ctx.nodes[nxt].risk * step_i if nxt != dep else 0.0)
                prev = nxt
            max_t = max(max_t, t_k)
        bal = ((max(loads) - min(loads)) / max(1.0, max(caps))) * s_cfg.fleet_balance_weight if ctx.constraints.balance_loads else 0.0
        return nw_c * (tot_c / ctx.ref_cost) + nw_t * (max_t / ctx.ref_time) + nw_r * (tot_r / ctx.ref_risk) + bal + penalty

    rng = random.Random(ctx.constraints.seed if ctx.constraints.seed is not None else s_cfg.sa_seed)
    curr = [list(rt) for rt in veh_routes]
    curr_sc = fast_score(curr)
    best = [list(rt) for rt in curr]
    best_sc = curr_sc
    temp = s_cfg.sa_initial_temp

    for _ in range(s_cfg.pareto_sa_iterations):
        cand = [list(rt) for rt in curr]
        non_empty = [k for k, rt in enumerate(cand) if rt]
        if not non_empty:
            break
        move = rng.random()
        if move < 0.4 or num_veh == 1:
            k = rng.choice(non_empty)
            if len(cand[k]) >= 2:
                i, j = sorted(rng.sample(range(len(cand[k])), 2))
                cand[k][i : j + 1] = reversed(cand[k][i : j + 1])
        elif move < 0.75:
            k1 = rng.choice(non_empty)
            k2 = rng.randrange(num_veh)
            idx1 = rng.randrange(len(cand[k1]))
            node = cand[k1].pop(idx1)
            pos = rng.randrange(len(cand[k2]) + 1)
            cand[k2].insert(pos, node)
        else:
            if len(non_empty) >= 2:
                k1, k2 = rng.sample(non_empty, 2)
                i1, i2 = rng.randrange(len(cand[k1])), rng.randrange(len(cand[k2]))
                cand[k1][i1], cand[k2][i2] = cand[k2][i2], cand[k1][i1]

        new_sc = fast_score(cand)
        delta = new_sc - curr_sc
        denom = max(s_cfg.time_window_eps, temp * s_cfg.sa_temp_scale)
        if delta < 0 or (temp > s_cfg.eps and math.exp(-min(50.0, delta / denom)) > rng.random()):
            curr, curr_sc = cand, new_sc
            if curr_sc < best_sc:
                best, best_sc = [list(rt) for rt in curr], curr_sc
        temp *= s_cfg.sa_cooling_rate

    return _finalize_fleet_assignments(
        ctx,
        "fleet_sa",
        "Multi-Vehicle Simulated Annealing",
        depots,
        best,
        (time.perf_counter() - t0) * 1000.0,
        "Metaheuristic VRP",
    )
