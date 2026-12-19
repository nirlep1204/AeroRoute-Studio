# AeroRoute Studio — Urban Dispatch, VRP & Simulation Workbench

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776AB.svg?style=flat&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Mypy](https://img.shields.io/badge/type%20check-mypy-blue.svg?style=flat)](https://mypy-lang.org/)
[![MapLibre GL](https://img.shields.io/badge/Real%20Maps-MapLibre%20GL-396CB2.svg?style=flat)](https://maplibre.org/)

An interactive **Route, Flight & Urban Dispatch Optimization Studio** combining verified graph shortest-path solvers, multi-vehicle routing (**ALNS**, **PyVRP**, **Google OR-Tools**, **Clarke-Wright**, **Sweep VRP**, **Fleet SA**), explicit algorithm capability checks, independent solution validation, event-driven congestion and reliability simulation, a **City Map Builder**, and **MapLibre GL / OpenStreetMap** real-street maps.

---

## 1. Overview & Workspaces

The frontend is organized into modular ES modules (`src/static/js/*.js`) with three workspaces:

1. **Dispatch Workspace**: Priority weights (`balanced`, `money`, `time`, `risk`, `efficiency`, `custom`), multi-vehicle fleet capacity/speed groups, optional fixed destination vs. closed return-to-depot tours, interactive roadblock toggles, **"% Preferable"** comparison ranking, and honest guarantee badges (`Exact Optimal`, `Pareto Optimal`, `Approximate`, `Heuristic`, `Infeasible`) with capability warnings.
2. **City Builder Workspace**: Interactive drag-and-drop map authoring (`standard`, `hub`, `priority`, `critical`, `transit_only` nodes; `one_way` or two-way roads with per-road distance and speed limits), depot/optional destination selection, and persistent scenario saving.
3. **Simulation & Research Labs (`Sim Labs`)**: Dynamic mid-route incident replanning, BPR congestion equilibrium, Monte Carlo CVaR reliability analysis, coverage siting, scaling studies, and OpenStreetMap preset/OSMnx import with **Schematic Canvas / MapLibre GL** view switching.

---

## 2. Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full dataflow diagram, mathematical formulation, and complexity summary.

Core pipeline:
1. **API / CLI** (`src/api.py`, `src/cli.py`) validates inputs via Pydantic v2 schemas (`src/schema.py`).
2. **Planner Orchestrator** (`src/planner.py`) loads scenarios safely (SQLite + JSON with path-traversal rejection and atomic writes), builds `GraphContext` (`src/graph.py`), enforces capability compatibility (`src/capabilities.py`), dispatches the solver (`src/solvers/`), and runs **independent post-solve constraint validation** (`src/validation.py`) before returning any `RouteSolution`.

---

## 3. Algorithms & Honest Compatibility

### Point-to-Point Solvers (`src/solvers/pathfinding.py`)
- **`dijkstra` / `astar` / `bidirectional_search`**: Exact optimal on non-negative weights. `astar` automatically degrades its heuristic to `0.0` if custom explicit edge distances violate the Euclidean/Haversine triangle inequality (`has_custom_short_edges`), preserving exact optimality.
- **`alt`**: A\* with farthest-point landmarks using time-dependent lower bounds (`use_lower_bound_time=True`) to maintain admissibility under FIFO rush-hour traffic.
- **`weighted_astar`**: Bounded-suboptimal (`w = weighted_astar_epsilon`, default `2.5`).
- **`bellman_ford`**: Supports negative risk/cost weights and explicitly flags reachable negative-weight cycles as `infeasible`.
- **`ch` (Contraction Hierarchies)**: Precomputes static shortcuts (`ContractionHierarchyIndex`); **incompatible with time-dependent edge weights and turn penalties**.
- **`namoa_star`**: Multi-objective label-setting yielding verified Pareto non-dominated Cost vs. Time vs. Risk paths (`pareto_optimal`).
- **`yens_k_shortest`**: $k$-shortest loopless paths honoring turn state and penalizing constraint-violating detours.
- **`greedy_best_first`**: Unweighted/cost-blind heuristic (`heuristic`).

### Multi-Stop Tours & Multi-Vehicle VRP (`src/solvers/routing.py`, `src/solvers/alns.py`, `src/solvers/vrp_adapters.py`)
- **`brute_force`**: Exact optimal permutation search for single-vehicle tours with $\le 10$ service stops (`optimal`).
- **`alns`**: **Adaptive Large Neighborhood Search** (random, worst-cost, related removal; greedy and 2-regret insertion; SA acceptance; adaptive operator weights) supporting heterogeneous fleet capacities/speeds, VRPTW, coupled pickup-delivery (`pickup_delivery_pairs`), and open/closed destinations (`heuristic`).
- **`pyvrp` & `ortools`**: External VRP adapters with explicit fallback notices in `capability_warnings` when optional backends or unsupported edge features trigger fallback to `fleet_dispatch`.
- **`simulated_annealing`, `genetic_algorithm`, `cheapest_insertion`, `edf`, `weighted_greedy`, `nearest_neighbor`, `mst_approx`, `fleet_sa`, `clarke_wright`, `sweep_vrp`, `fleet_dispatch`**: Heuristic tour/fleet solvers validated independently after solving.

### Capability Enforcement
Query `GET /api/v1/algorithms` to inspect declared capabilities per solver. Setting `constraints.strict_compatibility: true` causes `/api/v1/plan` and `/api/v1/compare` to reject incompatible combinations with HTTP `400` rather than silently ignoring constraints; otherwise `fallback_on_incompatible: true` records explicit warnings in `capability_warnings`.

---

## 4. Installation & Configuration

### Install
```bash
pip install -r requirements.txt
pip install -e .
```
*(Optional)* `pip install osmnx` enables live OpenStreetMap Overpass queries (curated offline WGS84 presets always work without `osmnx`). `pip install playwright && playwright install chromium` enables the Playwright E2E smoke test.

### Configuration
Defaults live in `configs/config.yaml` and are loaded via Pydantic settings (`src/config.py`), including default scenario (`global_50_logistics_hub`), SA/GA/ALNS parameters, priority weights, and constraint violation penalties. Environment overrides can also be configured via `AppConfig`.

---

## 5. Running the Application & CLI

### Web Studio & Swagger Docs
```bash
uvicorn src.api:app --host 0.0.0.0 --port 8000 --reload
```
- UI: `http://localhost:8000`
- Swagger / OpenAPI: `http://localhost:8000/docs`

### CLI (`src/cli.py`)
```bash
python -m src.cli scenarios
python -m src.cli compare --scenario urban_garbage_collection --w-cost 0 --w-time 0 --w-risk 1
python -m src.cli compare --scenario metro_city_dispatch --mode point_to_point
python -m src.cli serve --host 127.0.0.1 --port 8000
```

### Key REST Endpoints (`src/api.py`)
- `GET /api/v1/scenarios` | `GET /api/v1/scenarios/{id}` | `POST /api/v1/scenarios` | `DELETE /api/v1/scenarios/{id}`
- `GET /api/v1/algorithms` — full algorithm capability registry
- `POST /api/v1/plan` — solve single algorithm (`strict_compatibility` returns HTTP `400` on mismatch)
- `POST /api/v1/compare` — rank compatible solvers with independent constraint validation
- `POST /api/v1/simulate/dynamic`, `POST /api/v1/simulate/congestion`, `POST /api/v1/analyze/reliability`, `POST /api/v1/analyze/coverage`
- `POST /api/v1/benchmark/scaling`, `POST /api/v1/maps/import-osm`, `POST /api/v1/solve/stream`, `POST /api/v1/export/csv`

---

## 6. Reproducible Benchmarking (`src/benchmarking.py`)

Multi-run benchmarks (separated from server startup and ordinary unit tests) measure runtime, context preprocessing time, `tracemalloc` peak KB, optimality gap against exact baselines (`dijkstra` or small `brute_force`), feasibility rate, and statistics across fixed random seeds:

```python
from src.planner import RoutePlannerService
from src.schema import PlanningConstraints
from src.benchmarking import run_reproducible_benchmark, format_benchmark_markdown

planner = RoutePlannerService()
sc = planner.load_scenario("urban_garbage_collection")
summaries = run_reproducible_benchmark(
    planner,
    sc,
    ["alns", "fleet_sa", "clarke_wright", "sweep_vrp", "ortools", "pyvrp"],
    PlanningConstraints(mode="tour", num_vehicles=3, vehicle_capacities=[100, 100, 100], priority="efficiency"),
    runs=3,
    base_seed=42,
)
print(format_benchmark_markdown(summaries))
```

---

## 7. Testing & Quality Checks

```bash
pytest -q
node --check src/static/js/main.js
node --check src/static/js/labs.js
ruff check .
mypy src --ignore-missing-imports
```

---

## 8. Known Limitations

- **Dynamic/Time-Dependent Graphs**: Contraction Hierarchies (`ch`) shortcuts assume static arc weights and are marked incompatible when time-dependent speeds or turn restrictions are active.
- **Exact Tour Scaling**: `brute_force` is capped at `brute_force_max_nodes = 10` service stops; larger multi-stop tours and multi-vehicle fleets use heuristic/metaheuristic solvers (`alns`, `pyvrp`, `ortools`, `simulated_annealing`, etc.).
- **OSM Import Graph Size**: Live `osmnx` imports are bounded via BFS to 45 connected nodes to keep interactive browser rendering responsive; if `osmnx` is unavailable or offline, curated built-in WGS84 presets (`manhattan_midtown`, `bengaluru_indiranagar`) are used.
- **E2E Browser Suite**: `tests/e2e/test_e2e_ui.py` skips cleanly when `playwright` is not installed.
