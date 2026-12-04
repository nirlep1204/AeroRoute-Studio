from src.config import AppConfig
from src.graph import GraphContext
from src.schema import PlanningConstraints
from src.solvers.pathfinding import (
    ContractionHierarchyIndex,
    solve_alt,
    solve_astar,
    solve_dijkstra,
)
from src.solvers.scaling import generate_grid_graph


def _make_grid_ctx(n_nodes: int = 64) -> GraphContext:
    sc = generate_grid_graph(n_nodes, seed=42)
    cons = PlanningConstraints(
        mode="point_to_point",
        origin_id=sc.origin_id,
        destination_id=sc.destination_id,
        enforce_time_windows=False,
        enforce_capacity=False,
    )
    return GraphContext(sc, cons, AppConfig.from_yaml().solver)


def test_benchmark_dijkstra_64(benchmark):
    ctx = _make_grid_ctx(64)
    res = benchmark(solve_dijkstra, ctx)
    assert res.is_feasible is True


def test_benchmark_astar_64(benchmark):
    ctx = _make_grid_ctx(64)
    res = benchmark(solve_astar, ctx)
    assert res.is_feasible is True


def test_benchmark_alt_64(benchmark):
    ctx = _make_grid_ctx(64)
    res = benchmark(solve_alt, ctx)
    assert res.is_feasible is True


def test_benchmark_ch_query_64(benchmark):
    ctx = _make_grid_ctx(64)
    ch = ContractionHierarchyIndex(ctx, (0.34, 0.33, 0.33))
    path, _ = benchmark(ch.query, ctx.origin_idx, ctx.dest_idx)
    assert path[-1] == ctx.dest_idx
