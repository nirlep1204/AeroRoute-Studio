import math

from fastapi.testclient import TestClient

from src.api import app
from src.config import AppConfig
from src.graph import GraphContext
from src.planner import RoutePlannerService
from src.schema import PlanningConstraints
from src.solvers.pathfinding import (
    solve_alt,
    solve_astar,
    solve_contraction_hierarchies,
    solve_dijkstra,
    solve_namoa_star,
    solve_yens_k_shortest,
)
from src.storage import ScenarioSQLiteStore

client = TestClient(app)


def test_tier2_dynamic_simulation_replanning():
    resp = client.post(
        "/api/v1/simulate/dynamic",
        json={
            "scenario_id": "metro_city_dispatch",
            "constraints": {"mode": "point_to_point", "start_time": 8.0},
            "algorithm": "astar",
            "incidents": [
                {
                    "edge_source": "c_south_gate",
                    "edge_target": "c_civic",
                    "trigger_hour": 8.01,
                    "kind": "block",
                    "label": "Bridge Strike",
                }
            ],
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["reached_destination"] is True
    assert len(data["frames"]) >= 3


def test_tier2_bpr_congestion_and_reliability_and_coverage():
    cong = client.post(
        "/api/v1/simulate/congestion",
        json={
            "scenario_id": "metro_city_dispatch",
            "num_vehicles": 40,
            "close_bridge_or_edges": [["c_south_gate", "c_civic"]],
        },
    )
    assert cong.status_code == 200
    cdata = cong.json()
    assert cdata["num_vehicles"] == 40
    assert cdata["optimal_avg_time_min"] <= cdata["selfish_avg_time_min"] + 1e-6
    assert len(cdata["edge_stats"]) >= 3

    rel = client.post(
        "/api/v1/analyze/reliability",
        json={"scenario_id": "metro_city_dispatch", "sla_minutes": 18.0, "num_samples": 200},
    )
    assert rel.status_code == 200
    rdata = rel.json()
    assert len(rdata["candidates"]) >= 1
    for cand in rdata["candidates"]:
        assert cand["mean_time_min"] <= cand["p95_time_min"] + 0.5
        assert cand["p95_time_min"] <= cand["cvar_95_min"] + 0.1
        assert 0.0 <= cand["prob_within_sla"] <= 1.0

    cov = client.post(
        "/api/v1/analyze/coverage",
        json={"scenario_id": "metro_city_dispatch", "sla_minutes": 6.0, "max_new_stations": 2},
    )
    assert cov.status_code == 200
    vdata = cov.json()
    assert vdata["improved_coverage_pct"] >= vdata["baseline_coverage_pct"]
    assert len(vdata["node_statuses"]) == 24


def test_tier3_alt_ch_namoa_kpaths_scaling_and_sse():
    svc = RoutePlannerService()
    sc = svc.load_scenario("metro_city_dispatch")
    cons = PlanningConstraints(
        mode="point_to_point",
        origin_id=sc.origin_id,
        destination_id=sc.destination_id,
        enforce_time_windows=False,
        enforce_capacity=False,
    )
    ctx = GraphContext(sc, cons, AppConfig.from_yaml().solver)

    dij = solve_dijkstra(ctx)
    ast = solve_astar(ctx)
    alt = solve_alt(ctx)
    ch = solve_contraction_hierarchies(ctx)
    namoa_sol, namoa_pts = solve_namoa_star(ctx)
    alts = solve_yens_k_shortest(ctx, k=3)

    assert math.isclose(alt.objective_score, dij.objective_score, rel_tol=1e-5, abs_tol=1e-5)
    assert math.isclose(ch.objective_score, ast.objective_score, rel_tol=1e-5, abs_tol=1e-5)
    assert namoa_sol.is_feasible is True
    assert len(namoa_pts) >= 1
    assert len(alts) >= 2

    cmp_tier3 = svc.compare(sc, constraints=cons, include_tier3=True)
    algo_ids = {s.algorithm for s in cmp_tier3.solutions}
    assert {"alt", "ch", "namoa_star"}.issubset(algo_ids)

    scale_resp = client.post("/api/v1/benchmarks/scaling", json={"node_counts": [16, 36]})
    assert scale_resp.status_code == 200
    pts = scale_resp.json()["points"]
    assert len(pts) == 2
    assert pts[1]["ch_visited"] <= pts[1]["dijkstra_visited"]

    stream_resp = client.post(
        "/api/v1/solve/stream",
        json={"scenario_id": "urban_garbage_collection", "constraints": {"mode": "tour"}},
    )
    assert stream_resp.status_code == 200
    assert "text/event-stream" in stream_resp.headers["content-type"]
    assert '"type": "complete"' in stream_resp.text


def test_tier4_osm_geo_sqlite_and_static_modules(tmp_path):
    osm_resp = client.post(
        "/api/v1/maps/import-osm",
        json={"preset": "bengaluru_indiranagar", "save": False},
    )
    assert osm_resp.status_code == 200
    geo_sc = osm_resp.json()
    assert geo_sc["coord_system"] == "geo"
    assert geo_sc["nodes"][0]["lat"] is not None

    # Verify Geo routing executes cleanly on Haversine distances
    geo_cmp = client.post(
        "/api/v1/compare",
        json={"scenario_id": "manhattan_midtown", "constraints": {"mode": "point_to_point"}},
    )
    assert geo_cmp.status_code == 200
    assert any(s["is_feasible"] for s in geo_cmp.json()["solutions"])

    # Verify SQLite persistence store
    db = ScenarioSQLiteStore(tmp_path / "scenarios.db")
    svc = RoutePlannerService()
    sc = svc.load_scenario("manhattan_midtown")
    db.upsert_scenario(sc)
    loaded = db.get_scenario("manhattan_midtown")
    assert loaded is not None and loaded.id == "manhattan_midtown"
    assert db.delete_scenario("manhattan_midtown") is True

    # Verify modular ES frontend scripts are served
    assert client.get("/static/js/main.js").status_code == 200
    assert client.get("/static/js/labs.js").status_code == 200
