# AeroRoute Studio — Urban Dispatch, SOTA VRP & Simulation Workbench

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776AB.svg?style=flat&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Mypy](https://img.shields.io/badge/type%20check-mypy-blue.svg?style=flat)](https://mypy-lang.org/)
[![MapLibre GL](https://img.shields.io/badge/Real%20Maps-MapLibre%20GL-396CB2.svg?style=flat)](https://maplibre.org/)

An interactive **Route, Flight & Urban Dispatch Optimization Studio** combining classic graph algorithms, state-of-the-art vehicle routing (**PyVRP** & **Google OR-Tools**), event-driven congestion and reliability simulation, a **City Map Builder**, and **free MapLibre GL / OpenStreetMap** real-street maps.

![AeroRoute Studio UI Design Preview](docs/screenshots/aeroroute_dashboard.png)

---

## Core Architecture & Workspaces

The frontend is structured into modular ES modules (`src/static/js/*.js`) separated into three uncluttered workspaces inspired by Linear, Mapbox Studio, and Uber Movement:

1. **Dispatch Workspace**: Progressive-disclosure priority/constraint panels, real-time obstacle placement (`Roadblock`, `Accident`, `Construction`, `Flooding`) with before/after dashed diff overlays, **"Why This Route?"** constraint explainers, **Departure Time Advisor**, and a collapsible **Solver Benchmarks / Pareto Frontier / Gantt Schedule** drawer.
2. **City Builder Workspace**: Author custom street networks with intersections (`standard`, `hub`, `priority`, `critical`, `transit_only`), roads/bridges/tunnels (`one_way` streets, speed/traffic/toll profiles), and terrain features (`river`, `pond`, `park`, `district`), complete with live reachability & orphan-node validation.
3. **Simulation & Research Labs (`Sim Labs`)**: Dedicated workspace housing dynamic incident timelines, BPR traffic congestion assignment, Monte Carlo CVaR reliability analysis, hospital coverage isochrones, algorithm scaling curves, and OpenStreetMap imports—paired with a 1-click **Schematic Canvas / Real Map (MapLibre GL)** switcher and **Day / Night** themes.

---

## Algorithms & Optimization Engines

### Point-to-Point & Research Pathfinding (`src/solvers/pathfinding.py`)
- **Exact & Heuristic**: Dijkstra, A\* (admissible heuristic), Weighted A\* (bounded suboptimality $\le 2.5\times$ optimal), Bidirectional Dijkstra (directed reverse-graph search), and Bellman-Ford.
- **Turn & Time-of-Day Aware**: Edge-based `(prev_node, curr_node)` turn restrictions (`prohibit_uturns`, `left_turn_penalty`), directed `one_way` corridors, and piecewise-positive **FIFO** rush-hour travel profiles (`compute_fifo_travel_time`).
- **Tier 3 Scaling & Multi-Objective**:
  - **ALT**: A\* with 4 farthest-point landmarks and triangle-inequality lower bounds.
  - **Contraction Hierarchies (CH)**: Greedy edge-difference vertex ordering, bounded witness search, upward bidirectional queries, and shortcut unpacking (`ContractionHierarchyIndex`).
  - **NAMOA\*** & **Constrained Pareto Label-Setting**: Multi-objective search yielding verified non-dominated Cost vs. Time vs. Risk trade-offs.
  - **Yen's $k$-Shortest Paths**: Produces distinct primary/backup corridors (`Route A / B / C`).

### Multi-Stop Tours & SOTA Fleet Dispatch (`src/solvers/routing.py`, `src/solvers/vrp_adapters.py`)
- **Road-Network Metric Closure**: Precomputes all-pairs shortest street paths between service stops (`stop_role="serve"` vs `"transit"` junctions) and expands tour legs back into real street segments.
- **SOTA Benchmarks & Optimality Gaps**: Interchangeable adapters (`list_vrp_backends`) for **PyVRP (HGS-VRPTW)** and **Google OR-Tools (VRPTW)** alongside Simulated Annealing + 2-Opt (Cheapest-Insertion warm-started), Genetic Algorithm (OX1), Cheapest Insertion, EDF, Weighted Greedy, Nearest Neighbor, Prim's MST, and Brute Force ($N \le 10$). Reports exact **Optimality Gap %** per solver.
- **Multi-Vehicle Fleet Constraints**: Supports `num_vehicles`, multi-depot origins (`depot_ids`), shift limits (`vehicle_shift_hours`), mandatory driver breaks (`driver_break_after_hours`), load balancing, pickup-delivery pairs, and SSE anytime progress streaming (`/api/v1/solve/stream`).

---

## Simulation & Urban Analytics Labs (`src/simulation.py`)

- **Event-Driven Dynamic Simulation (`POST /api/v1/simulate/dynamic`)**: Advances the vehicle over clock time, injects timed mid-route incidents, triggers online replanning from the vehicle's live junction, and provides a scrubbable frame timeline.
- **BPR Congestion Equilibrium (`POST /api/v1/simulate/congestion`)**: Evaluates Bureau of Public Roads delay $t(f) = t_{\text{free}}(1 + 0.15(f/c)^4)$ across fleets of 10–200 vehicles, comparing **Selfish User Equilibrium** vs. **System-Optimal** routing (demonstrating bridge-closure detour jams).
- **Stochastic Travel-Time Reliability (`POST /api/v1/analyze/reliability`)**: Runs Monte Carlo trials to compute Mean, $P_{95}$, $\text{CVaR}_{95}$ tail risk, and SLA arrival probability $P(T \le \text{SLA})$.
- **Hospital Coverage & Station Siting (`POST /api/v1/analyze/coverage`)**: Generates response-time isochrone classifications (`fast`, `within_sla`, `exceeds_sla`) and solves greedy Max-Coverage / $p$-median placement for new EMS stations.
- **Free Real Street Maps (`src/osm_import.py`)**: WGS84 Haversine distance routing rendered via **MapLibre GL JS + free OpenStreetMap / CARTO basemaps** (includes offline `manhattan_midtown` and `bengaluru_indiranagar` presets, plus optional live `osmnx` city import).

---

## Included Scenarios (`data/scenarios/`)

- **`metro_city_dispatch.json`** (24 nodes): Predefined urban ambulance/logistics street network with bridges, tunnels, river, parks, `one_way` streets, `transit_only` junctions, default construction blockage, and rush-hour FIFO profile.
- **`manhattan_midtown.json`** (10 nodes): Real WGS84 Midtown Manhattan street grid (`Penn Station` $\rightarrow$ `Bellevue Hospital`).
- **`bengaluru_indiranagar.json`** (6 nodes): Real WGS84 Bengaluru corridor (`MG Road` $\rightarrow$ `Manipal Hospital`).
- **`global_50_logistics_hub.json`** (50 nodes): Large-scale 50-hub, 141-corridor logistics network.
- **`metro_22_checkpoints.json`** (22 nodes): Dense urban checkpoint network with tight cost/risk trade-offs.
- **`continental_18_hubs.json`** & **`flight_corridor_network.json`**: Multi-hub air & freight corridor graphs.
- **`urban_garbage_collection.json`** (10 nodes) & **`regional_supply_chain.json`** (12 nodes): Classic DAA & cold-chain benchmarks (`Brute Force Risk = 210`, `NN Dist = 34.0966`, `Prim's MST = 26.324`, `SA Risk = 210`).

---

## Repository Layout

```text
RouteFlightPlanner/
├── .github/workflows/ci.yml        # Ruff, Mypy, OpenAPI check, Pytest coverage
├── configs/config.yaml             # Default solver, penalty & scenario config
├── data/scenarios/                 # Versioned JSON scenarios + SQLite scenarios.db
├── docs/                           # OpenAPI schema + UI screenshots
├── scripts/generate_api_client.py  # Exports OpenAPI JSON & TypeScript types
├── src/
│   ├── solvers/
│   │   ├── pathfinding.py          # Dijkstra, A*, Weighted A*, ALT, CH, NAMOA*, Yen K-Paths
│   │   ├── routing.py              # Metric-closure TSP/VRP heuristics, warm starts & 2-Opt
│   │   ├── vrp_adapters.py         # PyVRP, OR-Tools & multi-vehicle fleet dispatcher
│   │   └── scaling.py              # Multi-size graph benchmark generator
│   ├── static/
│   │   ├── index.html              # Uncluttered Dispatch, City Builder & Sim Labs UI
│   │   └── js/                     # Modular ES frontend (api, builder, labs, main, realMap, renderer, state)
│   ├── api.py                      # FastAPI REST & SSE endpoints
│   ├── cli.py                      # Typer + Rich CLI
│   ├── config.py                   # Pydantic YAML/Env config
│   ├── graph.py                    # GraphContext, FIFO curves, Haversine, turn & metric closure
│   ├── osm_import.py               # OSMnx + curated WGS84 street presets
│   ├── planner.py                  # Unified solver, explainer & simulation orchestrator
│   ├── schema.py                   # Pydantic v2 models (v2.0)
│   ├── simulation.py               # Dynamic incidents, BPR congestion, CVaR & coverage engines
│   └── storage.py                  # SQLite scenario persistence store
├── tests/
│   ├── test_api_cli.py             # API, CLI, VRP backends & path-traversal security tests
│   ├── test_benchmarks.py          # pytest-benchmark microbenchmarks
│   ├── test_config.py              # YAML configuration tests
│   ├── test_pathfinding.py         # Routing, directed one-ways, fleet & FIFO tests
│   ├── test_properties.py          # Hypothesis property tests (FIFO, A* parity, Pareto non-dominance)
│   ├── test_solvers.py             # DAA benchmark parity & constraint checks
│   ├── test_tier2_4.py             # Dynamic sim, BPR, CVaR, coverage, ALT/CH/SSE & SQLite tests
│   └── e2e/test_e2e_ui.py          # Optional Playwright UI smoke test
├── pyproject.toml
├── requirements.txt
└── README.md
```

---

## Quick Start & Verification

### 1. Install
```bash
pip install -r requirements.txt
pip install -e .
```
*(Optional)* For arbitrary live OpenStreetMap city downloads: `pip install osmnx`. For browser E2E tests: `pip install playwright && playwright install chromium`.

### 2. Run Web Studio & OpenAPI Docs
```bash
uvicorn src.api:app --host 0.0.0.0 --port 8000 --reload
```
Open **`http://localhost:8000`** for the UI or **`http://localhost:8000/docs`** for Swagger/OpenAPI.

### 3. CLI Usage
```bash
python -m src.cli scenarios
python -m src.cli compare --scenario urban_garbage_collection --w-cost 0 --w-time 0 --w-risk 1
python -m src.cli compare --scenario metro_city_dispatch --mode point_to_point
```

### 4. Lint, Type Check, Codegen & Tests
```bash
python -m scripts.generate_api_client
ruff check .
mypy src --ignore-missing-imports
pytest tests/ -v --cov=src --cov-report=term-missing
```
