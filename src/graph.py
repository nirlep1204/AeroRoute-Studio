import heapq
import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

from src.config import SolverSettings
from src.schema import Edge, Node, PlanningConstraints, Scenario, ScheduleStop

# Piecewise-constant speed multipliers by time-of-day (strictly > 0 -> guaranteed FIFO)
_TIME_BREAKPOINTS = [0.0, 7.0, 7.5, 9.5, 11.5, 16.5, 19.0, 21.0, 24.0]
_ROAD_SPEED_PROFILES: Dict[str, List[float]] = {
    "highway": [1.05, 0.92, 0.78, 0.98, 1.00, 0.80, 0.96, 1.05],
    "bridge": [1.00, 0.85, 0.62, 0.92, 0.96, 0.64, 0.90, 1.00],
    "tunnel": [1.00, 0.85, 0.64, 0.92, 0.96, 0.66, 0.92, 1.00],
    "arterial": [1.00, 0.82, 0.58, 0.90, 0.94, 0.60, 0.88, 1.00],
    "local": [1.00, 0.85, 0.62, 0.92, 0.95, 0.65, 0.90, 1.00],
    "corridor": [1.00, 1.00, 1.00, 1.00, 1.00, 1.00, 1.00, 1.00],
}


def compute_fifo_travel_time(
    distance: float,
    base_speed: float,
    depart_hour: float,
    road_type: str = "corridor",
    traffic_factor: float = 1.0,
) -> float:
    """Integrate piecewise-constant positive speed across 24h intervals (strictly FIFO)."""
    if distance <= 0.0:
        return 0.0
    profile = _ROAD_SPEED_PROFILES.get(road_type, _ROAD_SPEED_PROFILES["corridor"])
    eff_base = max(0.1, base_speed) / max(0.1, traffic_factor)

    rem_dist = distance
    elapsed = 0.0
    curr_t = depart_hour

    # Guard against degenerate loop; max 96 intervals covers 12 full days
    for _ in range(96):
        tod = curr_t % 24.0
        seg_idx = 0
        for idx in range(len(_TIME_BREAKPOINTS) - 1):
            if _TIME_BREAKPOINTS[idx] <= tod < _TIME_BREAKPOINTS[idx + 1]:
                seg_idx = idx
                break
        seg_end = _TIME_BREAKPOINTS[seg_idx + 1]
        dt_avail = max(1e-6, seg_end - tod)
        speed = max(0.1, eff_base * profile[seg_idx])
        max_cover = speed * dt_avail
        if rem_dist <= max_cover + 1e-12:
            elapsed += rem_dist / speed
            return elapsed
        rem_dist -= max_cover
        elapsed += dt_avail
        curr_t += dt_avail
    return elapsed + rem_dist / max(0.1, eff_base)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_km = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_km * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


@dataclass(slots=True)
class EdgeMetrics:
    distance: float
    travel_time: float
    cost: float
    edge_risk: float
    blocked: bool
    base_speed: float = 4.0
    traffic_factor: float = 1.0
    road_type: str = "corridor"
    road_capacity: float = 25.0
    travel_time_std: float = 0.0


class GraphContext:
    def __init__(
        self,
        scenario: Scenario,
        constraints: PlanningConstraints,
        solver_settings: SolverSettings,
    ):
        self.scenario = scenario
        self.constraints = constraints
        self.solver_settings = solver_settings

        self.nodes: List[Node] = scenario.nodes
        self.n: int = len(self.nodes)
        self.id_to_idx: Dict[str, int] = {node.id: i for i, node in enumerate(self.nodes)}

        self.speed = constraints.vehicle_speed or scenario.vehicle_speed
        base_cpd = constraints.cost_per_distance or scenario.cost_per_distance
        if constraints.num_vehicles <= 1 and constraints.vehicle_mileages and constraints.vehicle_mileages[0] > 0:
            fuel_p = (
                constraints.fuel_price_per_liter
                if (constraints.fuel_price_per_liter is not None and constraints.fuel_price_per_liter > 0)
                else base_cpd * 10.0
            )
            self.cost_per_dist = fuel_p / constraints.vehicle_mileages[0]
        else:
            self.cost_per_dist = base_cpd
        self.base_cost_per_dist = base_cpd
        self.capacity = constraints.vehicle_capacity or scenario.vehicle_capacity
        self.start_time = (
            constraints.start_time if constraints.start_time is not None else scenario.start_time
        )
        self.use_time_dependent = (
            constraints.use_time_dependent
            if constraints.use_time_dependent is not None
            else scenario.use_time_dependent
        )

        self.origin_id = constraints.origin_id or scenario.origin_id
        if self.origin_id not in self.id_to_idx and self.nodes:
            self.origin_id = self.nodes[0].id

        if constraints.destination_id is not None:
            if constraints.destination_id == "" or constraints.destination_id == self.origin_id:
                self.destination_id = self.origin_id
            elif constraints.destination_id in self.id_to_idx:
                self.destination_id = constraints.destination_id
            else:
                self.destination_id = self.origin_id
        else:
            if scenario.destination_id and scenario.destination_id in self.id_to_idx:
                self.destination_id = scenario.destination_id
            else:
                self.destination_id = self.origin_id

        self.origin_idx = self.id_to_idx.get(self.origin_id, 0)
        self.dest_idx = self.id_to_idx.get(self.destination_id, self.origin_idx)
        self.has_fixed_dest = (self.dest_idx != self.origin_idx)

        self.blocked_pairs: Set[Tuple[int, int]] = set()
        for pair in constraints.blocked_edges:
            if len(pair) == 2 and pair[0] in self.id_to_idx and pair[1] in self.id_to_idx:
                u, v = self.id_to_idx[pair[0]], self.id_to_idx[pair[1]]
                self.blocked_pairs.add((u, v))
                self.blocked_pairs.add((v, u))

        self.explicit_edges: Dict[Tuple[int, int], Edge] = {}
        self.is_sparse_graph = (not scenario.allow_implicit_edges) or (
            len(scenario.edges) > 0 and constraints.mode == "point_to_point"
        )
        for edge in scenario.edges:
            if edge.source in self.id_to_idx and edge.target in self.id_to_idx:
                u, v = self.id_to_idx[edge.source], self.id_to_idx[edge.target]
                self.explicit_edges[(u, v)] = edge
                if not edge.one_way:
                    self.explicit_edges[(v, u)] = edge
                if edge.blocked:
                    self.blocked_pairs.add((u, v))
                    if not edge.one_way:
                        self.blocked_pairs.add((v, u))

        self.dist_matrix: List[List[float]] = [[0.0] * self.n for _ in range(self.n)]
        self.geom_dist_matrix: List[List[float]] = [[0.0] * self.n for _ in range(self.n)]
        self.has_custom_short_edges: bool = False
        self.adj: Dict[int, List[int]] = {i: [] for i in range(self.n)}
        self.rev_adj: Dict[int, List[int]] = {i: [] for i in range(self.n)}
        self.edge_metrics: Dict[Tuple[int, int], EdgeMetrics] = {}

        speed_scale = self.speed / max(0.1, scenario.vehicle_speed)

        for i in range(self.n):
            for j in range(self.n):
                if i == j:
                    continue
                lat1, lon1 = self.nodes[i].lat, self.nodes[i].lon
                lat2, lon2 = self.nodes[j].lat, self.nodes[j].lon
                if (
                    scenario.coord_system == "geo"
                    and lat1 is not None
                    and lon1 is not None
                    and lat2 is not None
                    and lon2 is not None
                ):
                    geom_dist = _haversine_km(lat1, lon1, lat2, lon2)
                else:
                    dx = self.nodes[i].x - self.nodes[j].x
                    dy = self.nodes[i].y - self.nodes[j].y
                    geom_dist = math.hypot(dx, dy)
                dist = geom_dist
                self.geom_dist_matrix[i][j] = geom_dist
                self.dist_matrix[i][j] = dist

                if self.is_sparse_graph and (i, j) not in self.explicit_edges:
                    continue

                edge_obj = self.explicit_edges.get((i, j))
                if edge_obj and edge_obj.distance is not None:
                    dist = max(0.0, float(edge_obj.distance))
                    self.dist_matrix[i][j] = dist
                    if dist < geom_dist - 1e-6:
                        self.has_custom_short_edges = True
                elif edge_obj and edge_obj.waypoints:
                    pts = [[self.nodes[i].x, self.nodes[i].y]]
                    pts.extend(
                        edge_obj.waypoints
                        if edge_obj.source == self.nodes[i].id
                        else reversed(edge_obj.waypoints)
                    )
                    pts.append([self.nodes[j].x, self.nodes[j].y])
                    dist = sum(
                        math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])
                        for k in range(len(pts) - 1)
                    )
                    self.dist_matrix[i][j] = dist

                cost_mult = edge_obj.cost_multiplier if edge_obj else 1.0
                edge_risk = edge_obj.risk_score if edge_obj else 0.0
                is_blocked = (i, j) in self.blocked_pairs

                raw_speed = (
                    edge_obj.speed_limit * speed_scale
                    if (edge_obj and edge_obj.speed_limit is not None)
                    else self.speed
                )
                if constraints.max_road_speed is not None:
                    effective_speed = (
                        constraints.max_road_speed
                        if constraints.uniform_road_speed
                        else min(raw_speed, constraints.max_road_speed)
                    )
                else:
                    effective_speed = raw_speed
                traffic_mult = edge_obj.traffic_factor if edge_obj else 1.0
                r_type = edge_obj.road_type if edge_obj else "corridor"
                r_cap = edge_obj.road_capacity if edge_obj else 25.0
                r_std = (
                    edge_obj.travel_time_std
                    if (edge_obj and edge_obj.travel_time_std > 0)
                    else 0.0
                )

                if self.use_time_dependent:
                    t_time = compute_fifo_travel_time(
                        dist, effective_speed, self.start_time, r_type, traffic_mult
                    )
                else:
                    t_time = (dist / max(0.1, effective_speed)) * max(0.1, traffic_mult)

                cost = dist * self.cost_per_dist * cost_mult
                self.edge_metrics[(i, j)] = EdgeMetrics(
                    distance=dist,
                    travel_time=t_time,
                    cost=cost,
                    edge_risk=edge_risk,
                    blocked=is_blocked,
                    base_speed=effective_speed,
                    traffic_factor=traffic_mult,
                    road_type=r_type,
                    road_capacity=r_cap,
                    travel_time_std=r_std,
                )
                if not is_blocked:
                    self.adj[i].append(j)
                    self.rev_adj[j].append(i)

        self.max_risk = max((node.risk for node in self.nodes), default=1.0) or 1.0
        peak_speed_mult = 1.05 if self.use_time_dependent else 1.0
        self.max_effective_speed = (
            max(
                [self.speed, *(constraints.max_road_speed for _ in [0] if constraints.max_road_speed is not None)]
                + [
                    (edge.speed_limit * speed_scale) / max(0.1, edge.traffic_factor)
                    for edge in scenario.edges
                    if edge.speed_limit is not None
                ]
                + [self.speed / max(0.1, edge.traffic_factor) for edge in scenario.edges]
            )
            * peak_speed_mult
        )
        self.min_cost_mult = min([0.6] + [edge.cost_multiplier for edge in scenario.edges])

        self.max_dist = (
            max((self.dist_matrix[i][j] for i in range(self.n) for j in range(self.n)), default=1.0)
            or 1.0
        )
        self.ref_dist = max(1.0, self.max_dist * max(1, self.n - 1) * 0.6)
        self.ref_cost = max(1.0, self.ref_dist * self.cost_per_dist)
        self.ref_time = max(1.0, self.ref_dist / max(0.1, self.speed))
        self.ref_risk = max(1.0, sum(node.risk for node in self.nodes) * max(1, self.n) * 0.4)

        # Metric Closure for Tour mode on sparse / city road networks
        self.use_metric_closure = self.is_sparse_graph and constraints.mode == "tour"
        self.service_indices: List[int] = [
            i
            for i in range(self.n)
            if i == self.origin_idx
            or (self.has_fixed_dest and i == self.dest_idx)
            or not self.nodes[i].transit_only
        ]
        if self.origin_idx in self.service_indices and self.service_indices[0] != self.origin_idx:
            self.service_indices.remove(self.origin_idx)
            self.service_indices.insert(0, self.origin_idx)
        self.closure_paths: Dict[Tuple[int, int], List[int]] = {}
        self.closure_metrics: Dict[Tuple[int, int], EdgeMetrics] = {}
        if self.use_metric_closure:
            self._build_metric_closure()

    def get_vehicle_capacity(self, vehicle_id: int) -> float:
        """Return capacity configured for vehicle_id (1-indexed), falling back to self.capacity."""
        caps = self.constraints.vehicle_capacities
        if caps and 1 <= vehicle_id <= len(caps):
            return caps[vehicle_id - 1]
        return self.capacity

    def resolve_weights(
        self,
        override: Optional[Tuple[float, float, float]] = None,
    ) -> Tuple[float, float, float]:
        """Return active (cost, time, risk) weights using override or constraint defaults."""
        if override is not None:
            return override
        return (
            self.constraints.weight_cost,
            self.constraints.weight_time,
            self.constraints.weight_risk,
        )

    def normalized_weights(
        self,
        override: Optional[Tuple[float, float, float]] = None,
    ) -> Tuple[float, float, float]:
        """Return (cost, time, risk) weights normalized to sum to 1."""
        w_c, w_t, w_r = self.resolve_weights(override)
        w_sum = max(self.solver_settings.eps, w_c + w_t + w_r)
        return w_c / w_sum, w_t / w_sum, w_r / w_sum

    def get_edge(self, u: int, v: int) -> EdgeMetrics:
        if (u, v) in self.edge_metrics:
            return self.edge_metrics[(u, v)]
        dist = self.dist_matrix[u][v]
        is_blocked = (u, v) in self.blocked_pairs or self.is_sparse_graph
        return EdgeMetrics(
            distance=dist,
            travel_time=dist / max(0.1, self.speed),
            cost=dist * self.cost_per_dist,
            edge_risk=0.0,
            blocked=is_blocked,
            base_speed=self.speed,
        )

    def get_vehicle_speed(self, vehicle_id: int) -> Optional[float]:
        """Return configured average speed for vehicle_id (1-indexed), or None if using default."""
        spds = self.constraints.vehicle_speeds
        if spds and 1 <= vehicle_id <= len(spds):
            return spds[vehicle_id - 1]
        return None

    def get_vehicle_mileage(self, vehicle_id: int) -> Optional[float]:
        """Return configured mileage (km/L) for vehicle_id (1-indexed), or None if unset."""
        mils = self.constraints.vehicle_mileages
        if mils and 1 <= vehicle_id <= len(mils) and mils[vehicle_id - 1] > 0:
            return mils[vehicle_id - 1]
        return None

    def get_vehicle_cost_per_km(self, vehicle_id: int = 1) -> float:
        """Return effective monetary cost per km for vehicle_id using mileage + fuel price if configured."""
        mileage = self.get_vehicle_mileage(vehicle_id)
        if mileage is not None and mileage > 0:
            fuel_p = (
                self.constraints.fuel_price_per_liter
                if (self.constraints.fuel_price_per_liter is not None and self.constraints.fuel_price_per_liter > 0)
                else self.base_cost_per_dist * 10.0
            )
            return fuel_p / mileage
        return self.cost_per_dist

    def get_edge_cost(
        self,
        u: int,
        v: int,
        vehicle_id: int = 1,
        cost_per_km_override: Optional[float] = None,
    ) -> float:
        edge = self.get_edge(u, v)
        eff_cpd = cost_per_km_override if cost_per_km_override is not None else self.get_vehicle_cost_per_km(vehicle_id)
        return edge.cost * (eff_cpd / max(1e-9, self.cost_per_dist))

    def get_edge_travel_time(
        self,
        u: int,
        v: int,
        depart_hour: Optional[float] = None,
        vehicle_id: int = 1,
        speed_override: Optional[float] = None,
    ) -> float:
        edge = self.get_edge(u, v)
        veh_spd = speed_override if speed_override is not None else self.get_vehicle_speed(vehicle_id)
        if veh_spd is not None:
            eff_spd = min(veh_spd, edge.base_speed)
            if self.use_time_dependent and depart_hour is not None:
                return compute_fifo_travel_time(
                    edge.distance, eff_spd, depart_hour, edge.road_type, edge.traffic_factor
                )
            return (edge.distance / max(0.1, eff_spd)) * max(0.1, edge.traffic_factor)
        if not self.use_time_dependent or depart_hour is None:
            return edge.travel_time
        return compute_fifo_travel_time(
            edge.distance,
            edge.base_speed,
            depart_hour,
            edge.road_type,
            edge.traffic_factor,
        )

    def check_turn(self, prev_idx: Optional[int], curr_idx: int, next_idx: int) -> Tuple[bool, float]:
        """Return (allowed, extra_time_penalty_hours) for transition prev -> curr -> next."""
        if prev_idx is None:
            return True, 0.0
        if next_idx == prev_idx:
            return (not self.constraints.prohibit_uturns), 0.0

        p_node, c_node, n_node = self.nodes[prev_idx], self.nodes[curr_idx], self.nodes[next_idx]
        v1x, v1y = c_node.x - p_node.x, c_node.y - p_node.y
        v2x, v2y = n_node.x - c_node.x, n_node.y - c_node.y
        m1, m2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
        if m1 < 1e-9 or m2 < 1e-9:
            return True, 0.0

        cos_t = (v1x * v2x + v1y * v2y) / (m1 * m2)
        sin_t = (v1x * v2y - v1y * v2x) / (m1 * m2)
        if self.constraints.prohibit_uturns and cos_t < -0.92:
            return False, 0.0

        # Left turn: counter-clockwise positive cross product between ~45 and ~157 degrees
        if self.constraints.left_turn_penalty > 0.0 and sin_t > 0.35 and cos_t < 0.70:
            return True, self.constraints.left_turn_penalty
        return True, 0.0

    def _build_metric_closure(self) -> None:
        w_c, w_t, w_r = (
            self.constraints.weight_cost,
            self.constraints.weight_time,
            self.constraints.weight_risk,
        )
        w_sum = max(1e-9, w_c + w_t + w_r)
        nw_c, nw_t, nw_r = w_c / w_sum, w_t / w_sum, w_r / w_sum

        need_turn = self.constraints.prohibit_uturns or self.constraints.left_turn_penalty > 0.0
        for src in self.service_indices:
            dist_w: Dict[int, float] = {src: 0.0}
            parent: Dict[int, Optional[int]] = {src: None}
            pq: List[Tuple[float, int]] = [(0.0, src)]
            visited = set()

            while pq:
                d, u = heapq.heappop(pq)
                if u in visited:
                    continue
                visited.add(u)
                for v in self.adj[u]:
                    em = self.get_edge(u, v)
                    if em.blocked:
                        continue
                    if need_turn:
                        allowed, turn_pen = self.check_turn(parent.get(u), u, v)
                        if not allowed:
                            continue
                    else:
                        turn_pen = 0.0
                    step_w = (
                        nw_c * (em.cost / self.ref_cost)
                        + nw_t * ((em.travel_time + turn_pen) / self.ref_time)
                        + nw_r * ((self.nodes[v].risk + em.edge_risk) / self.ref_risk)
                    )
                    nd = d + max(1e-9, step_w)
                    if nd < dist_w.get(v, float("inf")):
                        dist_w[v] = nd
                        parent[v] = u
                        heapq.heappush(pq, (nd, v))

            for dst in self.service_indices:
                if src == dst:
                    continue
                if dst not in parent:
                    raw_d = self.dist_matrix[src][dst]
                    self.closure_paths[(src, dst)] = [src, dst]
                    self.closure_metrics[(src, dst)] = EdgeMetrics(
                        distance=raw_d,
                        travel_time=raw_d / max(0.1, self.speed),
                        cost=raw_d * self.cost_per_dist,
                        edge_risk=0.0,
                        blocked=True,
                        base_speed=self.speed,
                    )
                    continue

                path: List[int] = []
                cur: Optional[int] = dst
                while cur is not None:
                    path.append(cur)
                    cur = parent.get(cur)
                path.reverse()
                self.closure_paths[(src, dst)] = path

                tot_d = 0.0
                tot_t = 0.0
                tot_c = 0.0
                tot_r = 0.0
                for k in range(len(path) - 1):
                    em = self.get_edge(path[k], path[k + 1])
                    tot_d += em.distance
                    tot_t += em.travel_time
                    tot_c += em.cost
                    tot_r += em.edge_risk
                    if k > 0:
                        _, t_pen = self.check_turn(path[k - 1], path[k], path[k + 1])
                        tot_t += t_pen
                self.closure_metrics[(src, dst)] = EdgeMetrics(
                    distance=tot_d,
                    travel_time=tot_t,
                    cost=tot_c,
                    edge_risk=tot_r,
                    blocked=False,
                    base_speed=self.speed,
                )

    def get_tour_edge(self, u: int, v: int) -> EdgeMetrics:
        if self.use_metric_closure and (u, v) in self.closure_metrics:
            return self.closure_metrics[(u, v)]
        return self.get_edge(u, v)

    def expand_tour_indices(self, service_tour: List[int]) -> Tuple[List[int], List[bool]]:
        """Expand a metric-closure tour [s0, s1, ..., s0] into street segments + serve mask."""
        if not self.use_metric_closure or len(service_tour) < 2:
            mask = [True] * len(service_tour)
            if len(service_tour) > 1 and service_tour[-1] == service_tour[0]:
                mask[-1] = False
            return service_tour, mask

        expanded: List[int] = [service_tour[0]]
        serve_mask: List[bool] = [True]
        served_set: Set[int] = {service_tour[0]}

        for i in range(len(service_tour) - 1):
            u, v = service_tour[i], service_tour[i + 1]
            sub = self.closure_paths.get((u, v), [u, v])
            for k in range(1, len(sub)):
                node_idx = sub[k]
                is_target_stop = k == len(sub) - 1
                is_final_return = is_target_stop and i == len(service_tour) - 2 and node_idx == service_tour[0]
                should_serve = (
                    is_target_stop
                    and not is_final_return
                    and node_idx not in served_set
                    and not self.nodes[node_idx].transit_only
                )
                if should_serve:
                    served_set.add(node_idx)
                expanded.append(node_idx)
                serve_mask.append(should_serve)
        return expanded, serve_mask

    def evaluate_path(
        self,
        path_indices: List[int],
        mode: str = "tour",
        override_weights: Optional[Tuple[float, float, float]] = None,
        serve_mask: Optional[List[bool]] = None,
        vehicle_id: int = 1,
        capacity_override: Optional[float] = None,
        speed_override: Optional[float] = None,
        cost_per_km_override: Optional[float] = None,
    ) -> dict:
        if not path_indices:
            return {
                "total_distance": 0.0,
                "total_time": 0.0,
                "total_cost": 0.0,
                "cumulative_risk": 0.0,
                "total_load": 0.0,
                "objective_score": 1e9,
                "is_feasible": False,
                "violations": ["Empty path"],
                "schedule": [],
            }

        curr_time = self.start_time
        cum_dist = 0.0
        cum_cost = 0.0
        cum_risk = 0.0
        cum_load = 0.0
        violations: List[str] = []
        blocked_count = 0
        window_violations = 0
        schedule: List[ScheduleStop] = []
        driving_since_break = 0.0
        breaks_taken = 0

        start_node = self.nodes[path_indices[0]]
        cum_load += start_node.demand
        schedule.append(
            ScheduleStop(
                step=0,
                node_id=start_node.id,
                node_name=start_node.name,
                x=start_node.x,
                y=start_node.y,
                arrival_time=round(curr_time, 3),
                wait_time=0.0,
                service_time=round(start_node.service_time, 3),
                departure_time=round(curr_time + start_node.service_time, 3),
                tw_start=start_node.tw_start,
                tw_end=start_node.tw_end,
                window_violated=False,
                cumulative_distance=0.0,
                cumulative_cost=0.0,
                cumulative_risk=0.0,
                cumulative_load=round(cum_load, 2),
                leg_distance=0.0,
                leg_time=0.0,
                leg_cost=0.0,
                stop_role="serve",
                vehicle_id=vehicle_id,
            )
        )
        curr_time += start_node.service_time

        serve_step_counter = 0
        for step_idx in range(1, len(path_indices)):
            u = path_indices[step_idx - 1]
            v = path_indices[step_idx]
            prev_u = path_indices[step_idx - 2] if step_idx >= 2 else None
            node = self.nodes[v]
            edge = self.get_edge(u, v)

            if edge.blocked:
                blocked_count += 1
                violations.append(f"Blocked corridor used: {self.nodes[u].name} -> {node.name}")

            turn_allowed, turn_pen = self.check_turn(prev_u, u, v)
            if not turn_allowed:
                blocked_count += 1
                violations.append(f"Prohibited U-turn at {self.nodes[u].name}")

            leg_time = self.get_edge_travel_time(
                u, v, curr_time, vehicle_id=vehicle_id, speed_override=speed_override
            ) + turn_pen
            leg_cost = self.get_edge_cost(
                u, v, vehicle_id=vehicle_id, cost_per_km_override=cost_per_km_override
            )
            cum_dist += edge.distance
            cum_cost += leg_cost

            is_final_return = (
                mode == "tour"
                and step_idx == len(path_indices) - 1
                and v == path_indices[0]
            )
            should_serve = (
                serve_mask[step_idx]
                if serve_mask is not None
                else (not is_final_return and not node.transit_only)
            )
            if mode == "point_to_point" and step_idx == len(path_indices) - 1 and serve_mask is None:
                should_serve = True
            if mode == "tour" and self.has_fixed_dest and step_idx == len(path_indices) - 1 and v == self.dest_idx and serve_mask is None:
                should_serve = vehicle_id == 1

            if should_serve:
                serve_step_counter += 1
                cum_risk += node.risk * serve_step_counter + edge.edge_risk
                cum_load += node.demand
            else:
                cum_risk += edge.edge_risk

            arrival = curr_time + leg_time
            driving_since_break += leg_time
            break_wait = 0.0
            if (
                self.constraints.driver_break_after_hours is not None
                and driving_since_break >= self.constraints.driver_break_after_hours
                and not is_final_return
            ):
                break_wait = self.constraints.driver_break_duration
                driving_since_break = 0.0
                breaks_taken += 1

            arrival_after_break = arrival + break_wait
            wait = (
                max(0.0, node.tw_start - arrival_after_break)
                if (self.constraints.enforce_time_windows and should_serve)
                else 0.0
            )
            service_start = arrival_after_break + wait
            win_violated = (
                self.constraints.enforce_time_windows
                and should_serve
                and (service_start > node.tw_end + 1e-6)
            )
            if win_violated:
                window_violations += 1
                violations.append(
                    f"Time window missed at {node.name} (arrived {service_start:.2f}h > {node.tw_end:.2f}h)"
                )

            service_dur = node.service_time if should_serve else 0.0
            departure = service_start + service_dur

            schedule.append(
                ScheduleStop(
                    step=step_idx,
                    node_id=node.id,
                    node_name=node.name,
                    x=node.x,
                    y=node.y,
                    arrival_time=round(arrival, 3),
                    wait_time=round(wait + break_wait, 3),
                    service_time=round(service_dur, 3),
                    departure_time=round(departure, 3),
                    tw_start=node.tw_start,
                    tw_end=node.tw_end,
                    window_violated=win_violated,
                    cumulative_distance=round(cum_dist, 4),
                    cumulative_cost=round(cum_cost, 2),
                    cumulative_risk=round(cum_risk, 2),
                    cumulative_load=round(cum_load, 2),
                    leg_distance=round(edge.distance, 4),
                    leg_time=round(leg_time, 3),
                    leg_cost=round(leg_cost, 2),
                    stop_role="serve" if should_serve else "transit",
                    vehicle_id=vehicle_id,
                )
            )
            curr_time = departure

        total_time = curr_time - self.start_time

        if self.constraints.vehicle_shift_hours is not None and total_time > self.constraints.vehicle_shift_hours + 1e-6:
            violations.append(
                f"Shift exceeded: {total_time:.2f}h > {self.constraints.vehicle_shift_hours:.2f}h"
            )

        capacity_limit = capacity_override if capacity_override is not None else self.get_vehicle_capacity(vehicle_id)
        capacity_excess = 0.0
        if self.constraints.enforce_capacity and cum_load > capacity_limit + 1e-6:
            capacity_excess = cum_load - capacity_limit
            violations.append(f"Capacity exceeded: {cum_load:.1f} > {capacity_limit:.1f}")

        budget_excess = 0.0
        if self.constraints.max_budget is not None and cum_cost > self.constraints.max_budget + 1e-6:
            budget_excess = cum_cost - self.constraints.max_budget
            violations.append(f"Budget exceeded: {cum_cost:.1f} > {self.constraints.max_budget:.1f}")

        risk_excess = 0.0
        if self.constraints.max_risk is not None and cum_risk > self.constraints.max_risk + 1e-6:
            risk_excess = cum_risk - self.constraints.max_risk
            violations.append(f"Risk threshold exceeded: {cum_risk:.1f} > {self.constraints.max_risk:.1f}")

        if self.constraints.max_stops is not None:
            stops = max(0, len(path_indices) - 1)
            if stops > self.constraints.max_stops:
                violations.append(f"Max stops exceeded: {stops} > {self.constraints.max_stops}")

        w_c, w_t, w_r = (
            override_weights
            if override_weights is not None
            else (
                self.constraints.weight_cost,
                self.constraints.weight_time,
                self.constraints.weight_risk,
            )
        )
        w_sum = max(1e-9, w_c + w_t + w_r)
        nw_c, nw_t, nw_r = w_c / w_sum, w_t / w_sum, w_r / w_sum

        norm_cost = cum_cost / self.ref_cost
        norm_time = total_time / self.ref_time
        norm_risk = cum_risk / self.ref_risk

        penalty = (
            blocked_count * self.solver_settings.penalty_blocked_edge
            + window_violations * self.solver_settings.penalty_window_violation
            + capacity_excess * self.solver_settings.penalty_capacity_violation
            + (budget_excess + risk_excess) * self.solver_settings.penalty_budget_violation * 0.01
        )
        objective = (nw_c * norm_cost + nw_t * norm_time + nw_r * norm_risk) + penalty

        return {
            "total_distance": round(cum_dist, 4),
            "total_time": round(total_time, 3),
            "total_cost": round(cum_cost, 2),
            "cumulative_risk": round(cum_risk, 2),
            "total_load": round(cum_load, 2),
            "objective_score": round(objective, 4),
            "is_feasible": len(violations) == 0,
            "violations": violations,
            "schedule": schedule,
            "breaks_taken": breaks_taken,
        }
