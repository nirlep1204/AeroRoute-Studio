from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional

from src.graph import GraphContext

GuaranteeKind = Literal["exact", "pareto_exact", "bounded_approx", "heuristic", "metaheuristic"]


@dataclass(frozen=True)
class AlgorithmCapability:
    algorithm: str
    display_name: str
    mode: Literal["point_to_point", "tour", "both"]
    guarantee: GuaranteeKind
    supports_time_dependent: bool = False
    supports_negative_weights: bool = False
    supports_blocked_edges: bool = True
    supports_turn_restrictions: bool = False
    supports_multi_objective: bool = True
    supports_time_windows: bool = False
    supports_capacity: bool = False
    supports_multi_vehicle: bool = False
    supports_pickup_delivery: bool = False
    supports_balance_loads: bool = False
    supports_open_dest: bool = True
    fallback_algorithm: Optional[str] = None
    notes: str = ""


ALGORITHM_REGISTRY: Dict[str, AlgorithmCapability] = {
    # ---------------- Point-to-Point Solvers ----------------
    "dijkstra": AlgorithmCapability(
        algorithm="dijkstra",
        display_name="Dijkstra Shortest Path",
        mode="point_to_point",
        guarantee="exact",
        supports_time_dependent=True,
        supports_turn_restrictions=True,
        fallback_algorithm=None,
        notes="Exact optimal for non-negative edge weights, FIFO traffic, and turn rules.",
    ),
    "astar": AlgorithmCapability(
        algorithm="astar",
        display_name="A* Informed Search",
        mode="point_to_point",
        guarantee="exact",
        supports_time_dependent=True,
        supports_turn_restrictions=True,
        fallback_algorithm="dijkstra",
        notes="Exact optimal under admissible lower-bound heuristic (auto-falls back to h=0 if custom edges violate geometric bounds).",
    ),
    "weighted_astar": AlgorithmCapability(
        algorithm="weighted_astar",
        display_name="Weighted A* (Fast Heuristic)",
        mode="point_to_point",
        guarantee="bounded_approx",
        supports_time_dependent=True,
        supports_turn_restrictions=True,
        fallback_algorithm="astar",
        notes="Speed/quality trade-off with cost bounded by epsilon * optimal when admissible.",
    ),
    "bidirectional": AlgorithmCapability(
        algorithm="bidirectional",
        display_name="Bidirectional Dijkstra",
        mode="point_to_point",
        guarantee="exact",
        supports_time_dependent=False,
        supports_turn_restrictions=False,
        fallback_algorithm="dijkstra",
        notes="Exact on static non-negative graphs without turn restrictions or FIFO departure dependency.",
    ),
    "bellman_ford": AlgorithmCapability(
        algorithm="bellman_ford",
        display_name="Bellman-Ford Relaxation",
        mode="point_to_point",
        guarantee="exact",
        supports_time_dependent=False,
        supports_negative_weights=True,
        supports_turn_restrictions=False,
        fallback_algorithm="dijkstra",
        notes="Exact on static graphs (including negative weights with cycle detection); no time-dependent or turn state.",
    ),
    "greedy_best_first": AlgorithmCapability(
        algorithm="greedy_best_first",
        display_name="Greedy Best-First Search",
        mode="point_to_point",
        guarantee="heuristic",
        supports_time_dependent=False,
        supports_turn_restrictions=False,
        supports_multi_objective=False,
        fallback_algorithm="astar",
        notes="Fast distance-greedy search; does not guarantee shortest path.",
    ),
    "alt": AlgorithmCapability(
        algorithm="alt",
        display_name="ALT (A* + Landmarks)",
        mode="point_to_point",
        guarantee="exact",
        supports_time_dependent=True,
        supports_turn_restrictions=True,
        fallback_algorithm="dijkstra",
        notes="Exact optimal; landmark potentials use minimum speed-profile lower bounds when time-dependent.",
    ),
    "ch": AlgorithmCapability(
        algorithm="ch",
        display_name="Contraction Hierarchies",
        mode="point_to_point",
        guarantee="exact",
        supports_time_dependent=False,
        supports_turn_restrictions=False,
        fallback_algorithm="dijkstra",
        notes="Exact fast query on static graphs; incompatible with time-dependent edge speeds and turn restrictions.",
    ),
    "pareto_constrained": AlgorithmCapability(
        algorithm="pareto_constrained",
        display_name="Constrained Pareto Label-Setting",
        mode="point_to_point",
        guarantee="pareto_exact",
        supports_time_dependent=True,
        supports_turn_restrictions=False,
        supports_time_windows=True,
        fallback_algorithm="dijkstra",
        notes="Finds non-dominated simple paths under budget, risk, stop, and time-window limits (up to stop/pop caps).",
    ),
    "namoa_star": AlgorithmCapability(
        algorithm="namoa_star",
        display_name="NAMOA* Multi-Objective",
        mode="point_to_point",
        guarantee="pareto_exact",
        supports_time_dependent=True,
        supports_turn_restrictions=False,
        supports_time_windows=True,
        fallback_algorithm="astar",
        notes="Goal-directed multi-objective A* with per-criterion reverse potentials.",
    ),
    "yen_k_shortest": AlgorithmCapability(
        algorithm="yen_k_shortest",
        display_name="Yen's K-Shortest Paths",
        mode="point_to_point",
        guarantee="exact",
        supports_time_dependent=False,
        supports_turn_restrictions=True,
        fallback_algorithm="dijkstra",
        notes="Generates top-K loopless static routes honoring turn restrictions at spur splices.",
    ),
    # ---------------- Single- & Multi-Vehicle Tour Solvers ----------------
    "brute_force": AlgorithmCapability(
        algorithm="brute_force",
        display_name="Brute Force (Exact Optimal)",
        mode="tour",
        guarantee="exact",
        supports_time_windows=True,
        supports_capacity=True,
        fallback_algorithm="simulated_annealing",
        notes="Exact Branch-and-Bound for N <= brute_force_max_nodes; explicitly delegates to SA for larger N.",
    ),
    "simulated_annealing": AlgorithmCapability(
        algorithm="simulated_annealing",
        display_name="Simulated Annealing + 2-Opt",
        mode="tour",
        guarantee="metaheuristic",
        supports_time_windows=True,
        supports_capacity=True,
        fallback_algorithm=None,
        notes="Single-vehicle tour metaheuristic optimizing weighted cost/time/risk and constraint penalties.",
    ),
    "genetic": AlgorithmCapability(
        algorithm="genetic",
        display_name="Genetic Algorithm (OX1)",
        mode="tour",
        guarantee="metaheuristic",
        supports_time_windows=True,
        supports_capacity=True,
        fallback_algorithm="simulated_annealing",
        notes="Population-based order crossover evolutionary tour solver.",
    ),
    "cheapest_insertion": AlgorithmCapability(
        algorithm="cheapest_insertion",
        display_name="Cheapest Insertion TSP",
        mode="tour",
        guarantee="heuristic",
        supports_time_windows=True,
        supports_capacity=True,
        fallback_algorithm=None,
        notes="Incremental minimum-cost tour builder with deadline urgency awareness.",
    ),
    "edf_scheduler": AlgorithmCapability(
        algorithm="edf_scheduler",
        display_name="Earliest Deadline First (EDF)",
        mode="tour",
        guarantee="heuristic",
        supports_time_windows=True,
        supports_capacity=False,
        fallback_algorithm="cheapest_insertion",
        notes="Orders service stops strictly by earliest time-window deadline.",
    ),
    "greedy": AlgorithmCapability(
        algorithm="greedy",
        display_name="Weighted Multi-Objective Greedy",
        mode="tour",
        guarantee="heuristic",
        supports_time_windows=False,
        supports_capacity=False,
        fallback_algorithm="cheapest_insertion",
        notes="Myopic step-by-step tour heuristic trading off edge distance and node risk.",
    ),
    "nearest_neighbor": AlgorithmCapability(
        algorithm="nearest_neighbor",
        display_name="TSP Nearest Neighbor",
        mode="tour",
        guarantee="heuristic",
        supports_time_windows=False,
        supports_capacity=False,
        supports_multi_objective=False,
        fallback_algorithm="cheapest_insertion",
        notes="Pure shortest-hop distance greedy baseline.",
    ),
    "prims_mst": AlgorithmCapability(
        algorithm="prims_mst",
        display_name="Prim's MST + Preorder Tour",
        mode="tour",
        guarantee="heuristic",
        supports_time_windows=False,
        supports_capacity=False,
        supports_multi_objective=False,
        fallback_algorithm="cheapest_insertion",
        notes="MST preorder tour (2-approx only for closed symmetric metric TSP without TW/capacity).",
    ),
    "pyvrp": AlgorithmCapability(
        algorithm="pyvrp",
        display_name="PyVRP (HGS-VRPTW)",
        mode="tour",
        guarantee="metaheuristic",
        supports_time_windows=True,
        supports_capacity=True,
        supports_multi_vehicle=True,
        fallback_algorithm="alns",
        notes="Hybrid Genetic Search VRP solver; does not enforce pickup-delivery pairs or load balancing.",
    ),
    "ortools": AlgorithmCapability(
        algorithm="ortools",
        display_name="OR-Tools (VRPTW)",
        mode="tour",
        guarantee="metaheuristic",
        supports_time_windows=True,
        supports_capacity=True,
        supports_multi_vehicle=True,
        supports_pickup_delivery=True,
        supports_balance_loads=True,
        fallback_algorithm="alns",
        notes="Guided Local Search VRPTW supporting heterogeneous fleets, P&D pairs, and load balance.",
    ),
    "alns": AlgorithmCapability(
        algorithm="alns",
        display_name="Adaptive Large Neighborhood Search (ALNS)",
        mode="tour",
        guarantee="metaheuristic",
        supports_time_windows=True,
        supports_capacity=True,
        supports_multi_vehicle=True,
        supports_pickup_delivery=True,
        supports_balance_loads=True,
        fallback_algorithm="fleet_sa",
        notes="Destroy/repair operators (Random, Worst, Related + Greedy, Regret-2) with adaptive weights.",
    ),
    "fleet_sa": AlgorithmCapability(
        algorithm="fleet_sa",
        display_name="Multi-Vehicle Simulated Annealing",
        mode="tour",
        guarantee="metaheuristic",
        supports_time_windows=True,
        supports_capacity=True,
        supports_multi_vehicle=True,
        supports_balance_loads=True,
        fallback_algorithm="fleet_dispatch",
        notes="Heterogeneous fleet SA supporting relocate, swap, and 2-opt moves.",
    ),
    "clarke_wright": AlgorithmCapability(
        algorithm="clarke_wright",
        display_name="Clarke-Wright Savings VRP",
        mode="tour",
        guarantee="heuristic",
        supports_time_windows=False,
        supports_capacity=True,
        supports_multi_vehicle=True,
        fallback_algorithm="alns",
        notes="Parallel savings VRP heuristic respecting capacities.",
    ),
    "sweep_vrp": AlgorithmCapability(
        algorithm="sweep_vrp",
        display_name="Polar Sweep VRP",
        mode="tour",
        guarantee="heuristic",
        supports_time_windows=False,
        supports_capacity=True,
        supports_multi_vehicle=True,
        fallback_algorithm="alns",
        notes="Geometric polar-angle sweep clustering heuristic.",
    ),
    "fleet_dispatch": AlgorithmCapability(
        algorithm="fleet_dispatch",
        display_name="Multi-Vehicle Fleet Dispatch",
        mode="tour",
        guarantee="heuristic",
        supports_time_windows=True,
        supports_capacity=True,
        supports_multi_vehicle=True,
        supports_pickup_delivery=True,
        supports_balance_loads=True,
        fallback_algorithm=None,
        notes="Constructive fleet dispatcher honoring capacities, P&D pairs, and balance.",
    ),
}


@dataclass
class CompatibilityResult:
    compatible: bool
    warnings: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    recommended_fallback: Optional[str] = None


def check_algorithm_compatibility(algorithm: str, ctx: GraphContext) -> CompatibilityResult:
    """Inspect whether `algorithm` supports the active scenario and constraint configuration."""
    spec = ALGORITHM_REGISTRY.get(algorithm)
    if spec is None:
        return CompatibilityResult(
            compatible=False,
            reasons=[f"Unknown algorithm '{algorithm}'."],
            recommended_fallback="dijkstra" if ctx.constraints.mode == "point_to_point" else "simulated_annealing",
        )

    c = ctx.constraints
    reasons: List[str] = []
    warnings: List[str] = []

    if spec.mode != "both" and spec.mode != c.mode:
        reasons.append(f"'{algorithm}' only supports '{spec.mode}' mode, not '{c.mode}'.")

    if c.mode == "point_to_point":
        if ctx.use_time_dependent and not spec.supports_time_dependent:
            reasons.append(f"'{algorithm}' assumes static edge weights and cannot model FIFO time-dependent speeds.")
        if (c.prohibit_uturns or c.left_turn_penalty > 0.0) and not spec.supports_turn_restrictions:
            reasons.append(f"'{algorithm}' does not evaluate turn restrictions / U-turn state.")
    else:
        is_multi = c.num_vehicles > 1 or len(c.depot_ids) > 1
        if is_multi and not spec.supports_multi_vehicle:
            reasons.append(f"'{algorithm}' only solves single-vehicle tours, not {c.num_vehicles}-vehicle fleets.")
        if c.pickup_delivery_pairs and not spec.supports_pickup_delivery:
            reasons.append(f"'{algorithm}' does not enforce pickup-and-delivery precedence pairs.")
        if c.enforce_time_windows and not spec.supports_time_windows:
            warnings.append(f"'{algorithm}' ignores time-window urgency during construction (validated post-hoc).")
        if c.enforce_capacity and not spec.supports_capacity and c.num_vehicles == 1:
            warnings.append(f"'{algorithm}' does not optimize around capacity bounds (validated post-hoc).")
        if c.balance_loads and is_multi and not spec.supports_balance_loads:
            warnings.append(f"'{algorithm}' does not optimize inter-vehicle load balance.")

    return CompatibilityResult(
        compatible=len(reasons) == 0,
        warnings=warnings,
        reasons=reasons,
        recommended_fallback=spec.fallback_algorithm,
    )


def list_algorithm_capabilities() -> List[Dict[str, object]]:
    return [
        {
            "algorithm": s.algorithm,
            "display_name": s.display_name,
            "mode": s.mode,
            "guarantee": s.guarantee,
            "supports_time_dependent": s.supports_time_dependent,
            "supports_negative_weights": s.supports_negative_weights,
            "supports_blocked_edges": s.supports_blocked_edges,
            "supports_turn_restrictions": s.supports_turn_restrictions,
            "supports_multi_objective": s.supports_multi_objective,
            "supports_time_windows": s.supports_time_windows,
            "supports_capacity": s.supports_capacity,
            "supports_multi_vehicle": s.supports_multi_vehicle,
            "supports_pickup_delivery": s.supports_pickup_delivery,
            "supports_balance_loads": s.supports_balance_loads,
            "supports_open_dest": s.supports_open_dest,
            "fallback_algorithm": s.fallback_algorithm,
            "notes": s.notes,
        }
        for s in ALGORITHM_REGISTRY.values()
    ]
