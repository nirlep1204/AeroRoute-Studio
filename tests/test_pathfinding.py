from src.planner import RoutePlannerService
from src.schema import PlanningConstraints


def test_continental_18_hubs_all_seven_solvers():
    service = RoutePlannerService()
    scenario = service.load_scenario("continental_18_hubs")
    res = service.compare(
        scenario,
        constraints=PlanningConstraints(
            mode="point_to_point",
            priority="balanced",
            origin_id="hub_sea",
            destination_id="hub_mia",
        ),
        include_pareto=True,
    )
    assert len(res.solutions) == 7
    assert all(s.path_ids[0] == "hub_sea" and s.path_ids[-1] == "hub_mia" for s in res.solutions)
    assert res.recommended_algorithm is not None


def test_priority_changes_selected_flight_corridor():
    service = RoutePlannerService()
    scenario = service.load_scenario("continental_18_hubs")

    money_res = service.solve(
        scenario,
        "dijkstra",
        PlanningConstraints(
            mode="point_to_point",
            priority="money",
            origin_id="hub_sea",
            destination_id="hub_mia",
            enforce_time_windows=False,
        ),
    )
    time_res = service.solve(
        scenario,
        "dijkstra",
        PlanningConstraints(
            mode="point_to_point",
            priority="time",
            origin_id="hub_sea",
            destination_id="hub_mia",
            enforce_time_windows=False,
        ),
    )
    risk_res = service.solve(
        scenario,
        "dijkstra",
        PlanningConstraints(
            mode="point_to_point",
            priority="risk",
            origin_id="hub_sea",
            destination_id="hub_mia",
            enforce_time_windows=False,
        ),
    )

    assert money_res.total_cost <= time_res.total_cost
    assert time_res.total_time <= money_res.total_time
    assert risk_res.cumulative_risk <= time_res.cumulative_risk


def test_nexus_50_point_to_point_all_seven_solvers():
    service = RoutePlannerService()
    scenario = service.load_scenario("global_50_logistics_hub")
    res = service.compare(
        scenario,
        constraints=PlanningConstraints(
            mode="point_to_point",
            priority="time",
            origin_id="nd_05",
            destination_id="nd_49",
        ),
        include_pareto=True,
    )
    assert len(res.solutions) == 7
    assert all(s.is_feasible for s in res.solutions)
    explored_counts = {len(s.search_trace.visited_order) for s in res.solutions if s.search_trace}
    assert len(explored_counts) >= 3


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
