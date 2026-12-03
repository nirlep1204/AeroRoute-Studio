import pytest

from src.planner import RoutePlannerService
from src.schema import PlanningConstraints


def test_daa_benchmark_parity():
    service = RoutePlannerService()
    scenario = service.load_scenario("urban_garbage_collection")
    constraints = PlanningConstraints(
        mode="tour",
        priority="custom",
        weight_cost=0.0,
        weight_time=0.0,
        weight_risk=1.0,
        enforce_time_windows=False,
        enforce_capacity=False,
    )

    bf = service.solve(scenario, "brute_force", constraints)
    nn = service.solve(scenario, "nearest_neighbor", constraints)
    mst = service.solve(scenario, "prims_mst", constraints)
    gr = service.solve(scenario, "greedy", constraints)
    sa = service.solve(scenario, "simulated_annealing", constraints)

    assert bf.cumulative_risk == pytest.approx(210.0, abs=0.1)
    assert bf.total_distance == pytest.approx(57.5792, abs=0.01)

    assert nn.total_distance == pytest.approx(34.0966, abs=0.01)
    assert nn.cumulative_risk == pytest.approx(283.0, abs=0.1)

    assert mst.mst_total_cost == pytest.approx(26.324, abs=0.01)
    assert len(mst.mst_edges) == 9

    assert gr.cumulative_risk == pytest.approx(214.0, abs=0.1)
    assert gr.total_distance == pytest.approx(48.485, abs=0.01)

    assert sa.cumulative_risk == pytest.approx(210.0, abs=0.1)


def test_metro_22_checkpoints_all_seven_tour_solvers():
    service = RoutePlannerService()
    scenario = service.load_scenario("metro_22_checkpoints")
    res = service.compare(
        scenario,
        constraints=PlanningConstraints(mode="tour", priority="balanced"),
        include_pareto=True,
    )
    assert len(res.solutions) == 7
    assert res.recommended_algorithm is not None
    assert len(res.pareto_frontier) >= 2


def test_nexus_50_checkpoints_all_seven_tour_solvers():
    service = RoutePlannerService()
    scenario = service.load_scenario("global_50_logistics_hub")
    res = service.compare(
        scenario,
        constraints=PlanningConstraints(mode="tour", priority="balanced"),
        include_pareto=True,
    )
    assert len(res.solutions) == 7
    assert res.recommended_algorithm is not None
    assert len(res.pareto_frontier) >= 3
    times = {round(s.total_time, 2) for s in res.solutions}
    assert len(times) >= 5


def test_capacity_and_time_window_constraints():
    service = RoutePlannerService()
    scenario = service.load_scenario("urban_garbage_collection")
    tight_constraints = PlanningConstraints(
        mode="tour",
        vehicle_capacity=20.0,
        enforce_capacity=True,
        enforce_time_windows=True,
    )
    sol = service.solve(scenario, "nearest_neighbor", tight_constraints)
    assert sol.is_feasible is False
    assert any("Capacity exceeded" in v for v in sol.violations)
