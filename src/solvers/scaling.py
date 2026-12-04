import random
import time
from typing import List

from src.config import SolverSettings
from src.graph import GraphContext
from src.schema import (
    Edge,
    Node,
    PlanningConstraints,
    ScalingBenchmarkPoint,
    ScalingBenchmarkResponse,
    Scenario,
)
from src.solvers.pathfinding import (
    ContractionHierarchyIndex,
    solve_alt,
    solve_astar,
    solve_dijkstra,
)


def generate_grid_graph(node_count: int, seed: int = 42) -> Scenario:
    """Create a connected urban road grid + diagonals with N nodes for scaling studies."""
    rng = random.Random(seed)
    side = max(3, int(round(node_count ** 0.5)))
    actual_n = side * side
    nodes: List[Node] = []
    edges: List[Edge] = []

    for idx in range(actual_n):
        r, c = divmod(idx, side)
        nodes.append(
            Node(
                id=f"g_{idx}",
                name=f"J-{idx}",
                x=float(c * 2.0 + rng.uniform(-0.2, 0.2)),
                y=float(r * 2.0 + rng.uniform(-0.2, 0.2)),
                risk=round(rng.uniform(0.5, 4.0), 1),
            )
        )

    for r in range(side):
        for c in range(side):
            u = r * side + c
            if c + 1 < side:
                v = r * side + (c + 1)
                edges.append(
                    Edge(
                        source=f"g_{u}",
                        target=f"g_{v}",
                        road_type="highway" if r % 3 == 0 else "arterial",
                        speed_limit=70.0 if r % 3 == 0 else 45.0,
                        traffic_factor=round(rng.uniform(1.0, 1.35), 2),
                    )
                )
            if r + 1 < side:
                v = (r + 1) * side + c
                edges.append(
                    Edge(
                        source=f"g_{u}",
                        target=f"g_{v}",
                        road_type="arterial",
                        speed_limit=45.0,
                        traffic_factor=round(rng.uniform(1.0, 1.3), 2),
                    )
                )

    return Scenario(
        id=f"scale_{actual_n}",
        name=f"Scaling Grid {actual_n}",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        origin_id="g_0",
        destination_id=f"g_{actual_n - 1}",
        vehicle_speed=50.0,
        nodes=nodes,
        edges=edges,
    )


def run_scaling_study(
    node_counts: List[int],
    solver_settings: SolverSettings,
    seed: int = 42,
) -> ScalingBenchmarkResponse:
    points: List[ScalingBenchmarkPoint] = []
    for target_n in node_counts:
        sc = generate_grid_graph(max(9, min(225, target_n)), seed=seed)
        cons = PlanningConstraints(
            mode="point_to_point",
            origin_id=sc.origin_id,
            destination_id=sc.destination_id,
            enforce_time_windows=False,
            enforce_capacity=False,
        )
        ctx = GraphContext(sc, cons, solver_settings)
        dij = solve_dijkstra(ctx)
        ast = solve_astar(ctx)
        alt = solve_alt(ctx)

        t_prep0 = time.perf_counter()
        ch = ContractionHierarchyIndex(ctx, (0.34, 0.33, 0.33))
        ch_prep_ms = (time.perf_counter() - t_prep0) * 1000.0

        t_q0 = time.perf_counter()
        _, ch_vis = ch.query(ctx.origin_idx, ctx.dest_idx)
        ch_query_ms = (time.perf_counter() - t_q0) * 1000.0

        points.append(
            ScalingBenchmarkPoint(
                node_count=ctx.n,
                edge_count=len(sc.edges),
                dijkstra_ms=round(dij.runtime_ms, 3),
                astar_ms=round(ast.runtime_ms, 3),
                alt_ms=round(alt.runtime_ms, 3),
                ch_query_ms=round(ch_query_ms, 4),
                ch_prep_ms=round(ch_prep_ms, 2),
                dijkstra_visited=len(dij.search_trace.visited_order) if dij.search_trace else ctx.n,
                astar_visited=len(ast.search_trace.visited_order) if ast.search_trace else ctx.n,
                alt_visited=len(alt.search_trace.visited_order) if alt.search_trace else ctx.n,
                ch_visited=ch_vis,
            )
        )
    return ScalingBenchmarkResponse(points=points)
