from fastapi.testclient import TestClient
from typer.testing import CliRunner

from src.api import app
from src.cli import app as cli_app
from src.planner import RoutePlannerService
from src.schema import Edge, Node, Scenario

client = TestClient(app)
runner = CliRunner()


def test_api_endpoints():
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"

    scenarios = client.get("/api/v1/scenarios")
    assert scenarios.status_code == 200
    assert len(scenarios.json()) >= 3

    compare_resp = client.post(
        "/api/v1/compare",
        json={"scenario_id": "urban_garbage_collection"},
    )
    assert compare_resp.status_code == 200
    data = compare_resp.json()
    assert len(data["solutions"]) >= 4

    city_cmp = client.post(
        "/api/v1/compare",
        json={"scenario_id": "metro_city_dispatch", "constraints": {"mode": "point_to_point"}},
    )
    assert city_cmp.status_code == 200
    city_data = city_cmp.json()
    assert len(city_data["pareto_frontier"]) >= 1
    first_pareto = city_data["pareto_frontier"][0]

    plan_resp = client.post(
        "/api/v1/plan",
        json={
            "scenario_id": "metro_city_dispatch",
            "algorithm": "pareto_constrained",
            "path_ids": first_pareto["path_ids"],
            "constraints": {"mode": "point_to_point"},
        },
    )
    assert plan_resp.status_code == 200
    assert plan_resp.json()["path_ids"] == first_pareto["path_ids"]

    csv_resp = client.post(
        "/api/v1/export/csv",
        json={
            "scenario_id": "metro_city_dispatch",
            "algorithm": "pareto_constrained",
            "path_ids": first_pareto["path_ids"],
            "constraints": {"mode": "point_to_point"},
        },
    )
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]


def test_cli_commands():
    ver = runner.invoke(cli_app, ["version"])
    assert ver.exit_code == 0
    assert "AeroRoute Studio" in ver.stdout

    sc = runner.invoke(cli_app, ["scenarios"])
    assert sc.exit_code == 0
    assert "urban_garbage_collection" in sc.stdout

    cmp_res = runner.invoke(cli_app, ["compare", "--scenario", "urban_garbage_collection"])
    assert cmp_res.exit_code == 0
    assert "Brute Force" in cmp_res.stdout


def test_save_custom_city_map(tmp_path):
    svc = RoutePlannerService()
    svc.scenarios_dir = tmp_path
    custom = Scenario(
        id="test_custom_city",
        name="Test Custom City",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        origin_id="n1",
        destination_id="n2",
        nodes=[
            Node(id="n1", name="Depot", x=1.0, y=1.0, node_type="hub"),
            Node(id="n2", name="Hospital", x=8.0, y=6.0, node_type="critical"),
        ],
        edges=[
            Edge(source="n1", target="n2", name="Harbor Bridge", road_type="bridge", speed_limit=55.0)
        ],
        city_features=[
            {"type": "river", "name": "Test River", "width": 1.0, "points": [[0.0, 4.0], [10.0, 4.0]]},
            {"type": "pond", "name": "Duck Pond", "x": 3.0, "y": 2.0, "rx": 0.8, "ry": 0.5},
        ],
    )
    saved = svc.save_scenario(custom)
    assert saved.id == "test_custom_city"
    loaded = svc.load_scenario("test_custom_city")
    assert len(loaded.city_features) == 2
    assert loaded.edges[0].road_type == "bridge"


def test_vrp_backends_and_sota_compare():
    resp = client.get("/api/v1/vrp-backends")
    assert resp.status_code == 200
    backends = {b["id"]: b for b in resp.json()}
    assert backends["pyvrp"]["available"] is True
    assert backends["ortools"]["available"] is True

    cmp_resp = client.post(
        "/api/v1/compare",
        json={
            "scenario_id": "urban_garbage_collection",
            "include_sota": True,
            "constraints": {"mode": "tour", "priority": "balanced"},
        },
    )
    assert cmp_resp.status_code == 200
    data = cmp_resp.json()
    algos = {s["algorithm"]: s for s in data["solutions"]}
    assert "pyvrp" in algos
    assert "ortools" in algos
    assert algos["pyvrp"]["optimality_gap_pct"] is not None


def test_save_scenario_blocks_path_traversal(tmp_path, monkeypatch):
    from src import api as api_module

    svc = RoutePlannerService()
    svc.scenarios_dir = tmp_path
    monkeypatch.setattr(api_module, "planner_service", svc)
    payload = {
        "id": "../../evil_payload",
        "name": "Path Traversal Probe",
        "default_mode": "point_to_point",
        "allow_implicit_edges": False,
        "origin_id": "a",
        "destination_id": "b",
        "nodes": [
            {"id": "a", "name": "Origin", "x": 0.0, "y": 0.0},
            {"id": "b", "name": "Dest", "x": 5.0, "y": 0.0},
        ],
        "edges": [{"source": "a", "target": "b", "name": "Safe Ave", "speed_limit": 40.0}],
    }
    resp = client.post("/api/v1/scenarios", json=payload)
    assert resp.status_code == 200
    saved_id = resp.json()["id"]
    assert "/" not in saved_id and "\\" not in saved_id and ".." not in saved_id
    saved_files = list(tmp_path.glob("*.json"))
    assert len(saved_files) == 1
    assert saved_files[0].parent == tmp_path
