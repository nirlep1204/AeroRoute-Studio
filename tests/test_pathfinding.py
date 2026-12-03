from src.planner import RoutePlannerService
from src.schema import PlanningConstraints


def test_flight_astar_and_dijkstra():
    service = RoutePlannerService()
    scenario = service.load_scenario("flight_corridor_network")
    constraints = PlanningConstraints(
        mode="point_to_point",
        origin_id="sfo",
        destination_id="jfk",
        weight_cost=0.5,
        weight_time=0.5,
        weight_risk=0.0,
        enforce_time_windows=False,
    )
    astar_sol = service.solve(scenario, "astar", constraints)
    dijkstra_sol = service.solve(scenario, "dijkstra", constraints)

    assert astar_sol.is_feasible is True
    assert astar_sol.path_ids[0] == "sfo"
    assert astar_sol.path_ids[-1] == "jfk"
    assert astar_sol.total_cost == dijkstra_sol.total_cost
    assert astar_sol.search_trace is not None
    assert len(astar_sol.search_trace.visited_order) > 0


def test_blocked_corridor_rerouting():
    service = RoutePlannerService()
    scenario = service.load_scenario("flight_corridor_network")
    unblocked = service.solve(
        scenario,
        "astar",
        PlanningConstraints(mode="point_to_point", origin_id="sfo", destination_id="jfk"),
    )
    first_leg = [unblocked.path_ids[0], unblocked.path_ids[1]]

    rerouted = service.solve(
        scenario,
        "astar",
        PlanningConstraints(
            mode="point_to_point",
            origin_id="sfo",
            destination_id="jfk",
            blocked_edges=[first_leg],
        ),
    )
    assert rerouted.is_feasible is True
    assert rerouted.path_ids != unblocked.path_ids


def test_pareto_constrained_paths():
    service = RoutePlannerService()
    scenario = service.load_scenario("flight_corridor_network")
    res = service.compare(
        scenario,
        constraints=PlanningConstraints(
            mode="point_to_point",
            origin_id="sfo",
            destination_id="jfk",
            max_stops=5,
        ),
        include_pareto=True,
    )
    assert len(res.solutions) == 3
    assert len(res.pareto_frontier) >= 1
