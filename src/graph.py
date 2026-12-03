import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

from src.config import SolverSettings
from src.schema import Edge, Node, PlanningConstraints, Scenario, ScheduleStop


@dataclass
class EdgeMetrics:
    distance: float
    travel_time: float
    cost: float
    edge_risk: float
    blocked: bool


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
        self.cost_per_dist = constraints.cost_per_distance or scenario.cost_per_distance
        self.capacity = constraints.vehicle_capacity or scenario.vehicle_capacity
        self.start_time = (
            constraints.start_time if constraints.start_time is not None else scenario.start_time
        )

        self.origin_id = constraints.origin_id or scenario.origin_id
        self.destination_id = constraints.destination_id or scenario.destination_id

        if self.origin_id not in self.id_to_idx and self.nodes:
            self.origin_id = self.nodes[0].id
        if self.destination_id not in self.id_to_idx and self.nodes:
            self.destination_id = self.nodes[-1].id

        self.origin_idx = self.id_to_idx.get(self.origin_id, 0)
        self.dest_idx = self.id_to_idx.get(self.destination_id, 0)

        self.blocked_pairs: Set[Tuple[int, int]] = set()
        for pair in constraints.blocked_edges:
            if len(pair) == 2 and pair[0] in self.id_to_idx and pair[1] in self.id_to_idx:
                u, v = self.id_to_idx[pair[0]], self.id_to_idx[pair[1]]
                self.blocked_pairs.add((u, v))
                self.blocked_pairs.add((v, u))

        self.explicit_edges: Dict[Tuple[int, int], Edge] = {}
        self.is_sparse_graph = len(scenario.edges) > 0 and (
            not scenario.allow_implicit_edges or constraints.mode == "point_to_point"
        )
        for edge in scenario.edges:
            if edge.source in self.id_to_idx and edge.target in self.id_to_idx:
                u, v = self.id_to_idx[edge.source], self.id_to_idx[edge.target]
                self.explicit_edges[(u, v)] = edge
                self.explicit_edges[(v, u)] = edge
                if edge.blocked:
                    self.blocked_pairs.add((u, v))
                    self.blocked_pairs.add((v, u))

        self.dist_matrix: List[List[float]] = [[0.0] * self.n for _ in range(self.n)]
        self.adj: Dict[int, List[int]] = {i: [] for i in range(self.n)}
        self.edge_metrics: Dict[Tuple[int, int], EdgeMetrics] = {}

        for i in range(self.n):
            for j in range(self.n):
                if i == j:
                    continue
                dx = self.nodes[i].x - self.nodes[j].x
                dy = self.nodes[i].y - self.nodes[j].y
                dist = math.hypot(dx, dy)
                self.dist_matrix[i][j] = dist

                if self.is_sparse_graph and (i, j) not in self.explicit_edges:
                    continue

                edge_obj = self.explicit_edges.get((i, j))
                cost_mult = edge_obj.cost_multiplier if edge_obj else 1.0
                edge_risk = edge_obj.risk_score if edge_obj else 0.0
                is_blocked = (i, j) in self.blocked_pairs

                t_time = dist / max(0.1, self.speed)
                cost = dist * self.cost_per_dist * cost_mult
                self.edge_metrics[(i, j)] = EdgeMetrics(
                    distance=dist,
                    travel_time=t_time,
                    cost=cost,
                    edge_risk=edge_risk,
                    blocked=is_blocked,
                )
                if not is_blocked:
                    self.adj[i].append(j)

        self.max_risk = max((node.risk for node in self.nodes), default=1.0) or 1.0
        self.max_dist = max(
            (self.dist_matrix[i][j] for i in range(self.n) for j in range(self.n)),
            default=1.0,
        ) or 1.0
        self.ref_dist = max(1.0, self.max_dist * max(1, self.n - 1) * 0.6)
        self.ref_cost = max(1.0, self.ref_dist * self.cost_per_dist)
        self.ref_time = max(1.0, self.ref_dist / max(0.1, self.speed))
        self.ref_risk = max(1.0, sum(node.risk for node in self.nodes) * max(1, self.n) * 0.4)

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
        )

    def evaluate_path(
        self,
        path_indices: List[int],
        mode: str = "tour",
        override_weights: Optional[Tuple[float, float, float]] = None,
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
            )
        )
        curr_time += start_node.service_time

        for step_idx in range(1, len(path_indices)):
            u = path_indices[step_idx - 1]
            v = path_indices[step_idx]
            node = self.nodes[v]
            edge = self.get_edge(u, v)

            if edge.blocked:
                blocked_count += 1
                violations.append(f"Blocked corridor used: {self.nodes[u].name} -> {node.name}")

            cum_dist += edge.distance
            cum_cost += edge.cost

            is_final_return = mode == "tour" and step_idx == len(path_indices) - 1 and v == path_indices[0]
            if not is_final_return:
                cum_risk += node.risk * step_idx + edge.edge_risk
                cum_load += node.demand
            else:
                cum_risk += edge.edge_risk

            arrival = curr_time + edge.travel_time
            wait = max(0.0, node.tw_start - arrival) if self.constraints.enforce_time_windows else 0.0
            service_start = arrival + wait
            win_violated = self.constraints.enforce_time_windows and (service_start > node.tw_end + 1e-6)
            if win_violated:
                window_violations += 1
                violations.append(
                    f"Time window missed at {node.name} (arrived {service_start:.2f}h > {node.tw_end:.2f}h)"
                )

            service_dur = 0.0 if is_final_return else node.service_time
            departure = service_start + service_dur

            schedule.append(
                ScheduleStop(
                    step=step_idx,
                    node_id=node.id,
                    node_name=node.name,
                    x=node.x,
                    y=node.y,
                    arrival_time=round(arrival, 3),
                    wait_time=round(wait, 3),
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
                    leg_time=round(edge.travel_time, 3),
                    leg_cost=round(edge.cost, 2),
                )
            )
            curr_time = departure

        total_time = curr_time - self.start_time

        capacity_excess = 0.0
        if self.constraints.enforce_capacity and cum_load > self.capacity + 1e-6:
            capacity_excess = cum_load - self.capacity
            violations.append(f"Capacity exceeded: {cum_load:.1f} > {self.capacity:.1f}")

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
        }
