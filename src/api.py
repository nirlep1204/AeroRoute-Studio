import csv
import io
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger

from src.capabilities import list_algorithm_capabilities
from src.planner import RoutePlannerService
from src.schema import (
    AlternativeRoute,
    CompareRequest,
    ComparisonResponse,
    CongestionComparisonResponse,
    CongestionRequest,
    CoverageRequest,
    CoverageResponse,
    DynamicSimulationRequest,
    DynamicSimulationResponse,
    OsmImportRequest,
    PlanRequest,
    ReliabilityRequest,
    ReliabilityResponse,
    RouteSolution,
    ScalingBenchmarkRequest,
    ScalingBenchmarkResponse,
    Scenario,
)
from src.solvers.vrp_adapters import list_vrp_backends

planner_service: RoutePlannerService | None = None
static_dir = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    global planner_service
    logger.info("Initializing Route & Flight Logistics Planner...")
    planner_service = RoutePlannerService()
    logger.info("Planner ready.")
    yield
    logger.info("Shutting down Route & Flight Logistics Planner.")


app = FastAPI(
    title="Route & Flight Logistics Planner API",
    description="Interactive multi-objective pathfinding, constrained scheduling, and Pareto trade-off engine.",
    version="2.0.0",
    lifespan=lifespan,
)
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.middleware("http")
async def disable_static_cache(request, call_next):
    resp = await call_next(request)
    if request.url.path.startswith("/static/") or request.url.path == "/":
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
    return resp


def _get_service() -> RoutePlannerService:
    if planner_service is None:
        return RoutePlannerService()
    return planner_service


def _resolve_scenario(service: RoutePlannerService, scenario_id: str | None, scenario: Scenario | None) -> Scenario:
    if scenario is not None:
        return scenario
    try:
        return service.load_scenario(scenario_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/", response_class=HTMLResponse)
def index_page():
    index_path = static_dir / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h3>Planner UI missing.</h3>", status_code=404)
    resp = HTMLResponse(content=index_path.read_text(encoding="utf-8"))
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@app.get("/health")
def health_check():
    svc = _get_service()
    return {
        "status": "healthy",
        "service": svc.config.app.title,
        "version": svc.config.app.version,
        "scenarios_loaded": len(svc.list_scenarios()),
    }


@app.get("/api/v1/config")
def get_config():
    return _get_service().config.model_dump()


@app.get("/api/v1/vrp-backends")
def get_vrp_backends():
    return list_vrp_backends()


@app.get("/api/v1/algorithms")
def get_algorithm_capabilities():
    return list_algorithm_capabilities()


@app.get("/api/v1/scenarios", response_model=List[Scenario])
def list_scenarios():
    return _get_service().list_scenarios()


@app.get("/api/v1/scenarios/{scenario_id}", response_model=Scenario)
def get_scenario(scenario_id: str):
    svc = _get_service()
    try:
        return svc.load_scenario(scenario_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/v1/scenarios", response_model=Scenario)
def save_scenario(scenario: Scenario):
    svc = _get_service()
    try:
        return svc.save_scenario(scenario)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/plan", response_model=RouteSolution)
def plan_route(request: PlanRequest):
    svc = _get_service()
    scenario = _resolve_scenario(svc, request.scenario_id, request.scenario)
    try:
        if request.path_ids:
            return svc.evaluate_explicit_path(
                scenario,
                path_ids=request.path_ids,
                algorithm=request.algorithm,
                constraints=request.constraints,
            )
        return svc.solve(scenario, algorithm=request.algorithm, constraints=request.constraints)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/compare", response_model=ComparisonResponse)
def compare_algorithms(request: CompareRequest):
    svc = _get_service()
    scenario = _resolve_scenario(svc, request.scenario_id, request.scenario)
    try:
        return svc.compare(
            scenario,
            constraints=request.constraints,
            algorithms=request.algorithms,
            include_pareto=request.include_pareto,
            include_sota=request.include_sota,
            include_tier3=request.include_tier3,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/alternatives", response_model=List[AlternativeRoute])
def get_route_alternatives(request: PlanRequest):
    svc = _get_service()
    scenario = _resolve_scenario(svc, request.scenario_id, request.scenario)
    return svc.alternatives(scenario, constraints=request.constraints, k=3)


@app.post("/api/v1/simulate/dynamic", response_model=DynamicSimulationResponse)
def simulate_dynamic_routing(request: DynamicSimulationRequest):
    svc = _get_service()
    scenario = _resolve_scenario(svc, request.scenario_id, request.scenario)
    return svc.dynamic_simulate(scenario, request)


@app.post("/api/v1/simulate/congestion", response_model=CongestionComparisonResponse)
def simulate_congestion(request: CongestionRequest):
    svc = _get_service()
    scenario = _resolve_scenario(svc, request.scenario_id, request.scenario)
    return svc.congestion_simulate(scenario, request)


@app.post("/api/v1/analyze/reliability", response_model=ReliabilityResponse)
def analyze_reliability(request: ReliabilityRequest):
    svc = _get_service()
    scenario = _resolve_scenario(svc, request.scenario_id, request.scenario)
    return svc.reliability_analyze(scenario, request)


@app.post("/api/v1/analyze/coverage", response_model=CoverageResponse)
def analyze_coverage(request: CoverageRequest):
    svc = _get_service()
    scenario = _resolve_scenario(svc, request.scenario_id, request.scenario)
    return svc.coverage_analyze(scenario, request)


@app.post("/api/v1/benchmarks/scaling", response_model=ScalingBenchmarkResponse)
def benchmark_scaling(request: ScalingBenchmarkRequest):
    svc = _get_service()
    return svc.scaling_benchmark(request)


@app.post("/api/v1/maps/import-osm", response_model=Scenario)
def import_osm_map(request: OsmImportRequest):
    svc = _get_service()
    try:
        return svc.import_osm(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/solve/stream")
def stream_anytime_solve(request: PlanRequest):
    svc = _get_service()
    scenario = _resolve_scenario(svc, request.scenario_id, request.scenario)
    return StreamingResponse(
        svc.stream_tour_progress(scenario, constraints=request.constraints),
        media_type="text/event-stream",
    )


@app.post("/api/v1/export/csv")
def export_schedule_csv(request: PlanRequest):
    svc = _get_service()
    scenario = _resolve_scenario(svc, request.scenario_id, request.scenario)
    if request.path_ids:
        sol = svc.evaluate_explicit_path(
            scenario,
            path_ids=request.path_ids,
            algorithm=request.algorithm,
            constraints=request.constraints,
        )
    else:
        sol = svc.solve(scenario, algorithm=request.algorithm, constraints=request.constraints)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Step",
            "Node ID",
            "Location",
            "Arrival (hr)",
            "Wait (hr)",
            "Service (hr)",
            "Departure (hr)",
            "TW Start",
            "TW End",
            "TW Violated",
            "Leg Distance",
            "Cumulative Distance",
            "Cumulative Cost",
            "Cumulative Risk",
            "Cumulative Load",
        ]
    )
    for stop in sol.schedule:
        writer.writerow(
            [
                stop.step,
                stop.node_id,
                stop.node_name,
                stop.arrival_time,
                stop.wait_time,
                stop.service_time,
                stop.departure_time,
                stop.tw_start,
                stop.tw_end,
                stop.window_violated,
                stop.leg_distance,
                stop.cumulative_distance,
                stop.cumulative_cost,
                stop.cumulative_risk,
                stop.cumulative_load,
            ]
        )

    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={scenario.id}_{sol.algorithm}_schedule.csv"
        },
    )
