import math

from hypothesis import given, settings
from hypothesis import strategies as st

from src.config import AppConfig
from src.graph import GraphContext, compute_fifo_travel_time
from src.planner import RoutePlannerService
from src.schema import Edge, Node, PlanningConstraints, Scenario
from src.solvers.pathfinding import solve_astar, solve_dijkstra, solve_weighted_astar

_DEFAULT_SOLVER = AppConfig.from_yaml().solver


@given(
    dist=st.floats(min_value=0.1, max_value=50.0, allow_nan=False, allow_infinity=False),
    speed=st.floats(min_value=15.0, max_value=90.0, allow_nan=False, allow_infinity=False),
    t1=st.floats(min_value=0.0, max_value=22.0, allow_nan=False, allow_infinity=False),
    dt=st.floats(min_value=0.01, max_value=2.0, allow_nan=False, allow_infinity=False),
    road_type=st.sampled_from(["local", "arterial", "highway", "bridge", "tunnel"]),
)
def test_fifo_property_holds_for_all_departure_times(dist, speed, t1, dt, road_type):
    t2 = t1 + dt
    arr1 = t1 + compute_fifo_travel_time(dist, speed, t1, road_type=road_type)
    arr2 = t2 + compute_fifo_travel_time(dist, speed, t2, road_type=road_type)
    assert arr1 <= arr2 + 1e-9


@settings(max_examples=20, deadline=None)
@given(
    w_cost=st.floats(min_value=0.1, max_value=1.0),
    w_time=st.floats(min_value=0.1, max_value=1.0),
    w_risk=st.floats(min_value=0.0, max_value=1.0),
    extra_weights=st.lists(
        st.floats(min_value=0.8, max_value=3.0, allow_nan=False, allow_infinity=False),
        min_size=5,
        max_size=5,
    ),
)
def test_astar_matches_dijkstra_and_weighted_bound(w_cost, w_time, w_risk, extra_weights):
    nodes = [
        Node(id="n0", name="Start", x=0.0, y=0.0, risk=1.0),
        Node(id="n1", name="North", x=3.0, y=4.0, risk=2.0),
        Node(id="n2", name="South", x=3.0, y=-2.0, risk=1.5),
        Node(id="n3", name="East", x=6.0, y=1.0, risk=2.5),
        Node(id="n4", name="Goal", x=9.0, y=0.0, risk=1.0),
    ]
    edges = [
        Edge(source="n0", target="n1", speed_limit=45.0, cost_multiplier=extra_weights[0]),
        Edge(source="n0", target="n2", speed_limit=45.0, cost_multiplier=extra_weights[1]),
        Edge(source="n1", target="n3", speed_limit=55.0, cost_multiplier=extra_weights[2]),
        Edge(source="n2", target="n3", speed_limit=35.0, cost_multiplier=extra_weights[3]),
        Edge(source="n3", target="n4", speed_limit=50.0, cost_multiplier=extra_weights[4]),
    ]
    sc = Scenario(
        id="prop_graph",
        name="Property Graph",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        origin_id="n0",
        destination_id="n4",
        vehicle_speed=45.0,
        nodes=nodes,
        edges=edges,
    )
    cons = PlanningConstraints(
        mode="point_to_point",
        priority="custom",
        origin_id="n0",
        destination_id="n4",
        weight_cost=w_cost,
        weight_time=w_time,
        weight_risk=w_risk,
        enforce_time_windows=False,
        enforce_capacity=False,
    )
    ctx = GraphContext(sc, cons, _DEFAULT_SOLVER)
    dij = solve_dijkstra(ctx)
    ast = solve_astar(ctx)
    wast = solve_weighted_astar(ctx)

    assert math.isclose(ast.objective_score, dij.objective_score, rel_tol=1e-6, abs_tol=1e-6)
    if dij.objective_score > 0:
        assert wast.objective_score <= 2.5 * dij.objective_score + 1e-6


@settings(max_examples=8, deadline=None)
@given(
    start_hr=st.floats(min_value=6.0, max_value=18.0, allow_nan=False, allow_infinity=False),
)
def test_pareto_frontier_has_no_dominated_points(start_hr):
    svc = RoutePlannerService()
    city = svc.load_scenario("metro_city_dispatch")
    res = svc.compare(
        city,
        constraints=PlanningConstraints(
            mode="point_to_point",
            origin_id=city.origin_id,
            destination_id=city.destination_id,
            start_time=start_hr,
        ),
        algorithms=["dijkstra", "pareto_constrained"],
        include_pareto=True,
    )
    pts = res.pareto_frontier
    for i, a in enumerate(pts):
        for j, b in enumerate(pts):
            if i == j:
                continue
            strictly_dominated = (
                b.total_cost <= a.total_cost
                and b.cumulative_risk <= a.cumulative_risk
                and b.total_time <= a.total_time
                and (
                    b.total_cost < a.total_cost
                    or b.cumulative_risk < a.cumulative_risk
                    or b.total_time < a.total_time
                )
            )
            assert not strictly_dominated
