from fastapi.testclient import TestClient
from typer.testing import CliRunner

from src.api import app
from src.cli import app as cli_app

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


def test_cli_commands():
    ver = runner.invoke(cli_app, ["version"])
    assert ver.exit_code == 0
    assert "Route & Flight Logistics Planner" in ver.stdout

    sc = runner.invoke(cli_app, ["scenarios"])
    assert sc.exit_code == 0
    assert "urban_garbage_collection" in sc.stdout

    cmp_res = runner.invoke(cli_app, ["compare", "--scenario", "urban_garbage_collection"])
    assert cmp_res.exit_code == 0
    assert "Brute Force" in cmp_res.stdout
