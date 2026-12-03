# AeroRoute Studio — Route, Flight & Logistics Planner

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776AB.svg?style=flat&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Typer & Rich](https://img.shields.io/badge/CLI-Typer%20%2B%20Rich-7928CA.svg?style=flat)](https://typer.tiangolo.com/)

An interactive **Route, Flight & Logistics Optimization Studio** featuring real-time HTML5 Canvas graphics, constrained multi-objective pathfinding, scheduling timelines, and Pareto trade-off exploration—inspired by **Stanford CS248** interactive visualization projects and grounded in classic Design & Analysis of Algorithms (DAA) optimization benchmarks.

---

## Core Capabilities

### 1. CS248-Inspired Interactive Map & Simulation Canvas
- **Live Spatial Graph Editor**: Drag nodes in real time to recompute routes instantaneously, drop new waypoints onto the canvas, zoom/pan with smooth HiDPI rendering, and toggle **Risk Contour Heatmaps**, **Prim's MST Overlays**, and **Search Frontier Waves**.
- **Corridor Closures & Rerouting**: Click any two nodes in **Block Corridor** mode to simulate road closures or no-fly airspace restrictions and watch every solver adapt.
- **Animated Route Playback**: Play/pause live vehicle or aircraft traversal along smooth quadratic Bezier flight/route arcs with leg-by-leg HUD telemetry.

### 2. Multi-Objective Algorithms & Priority Criteria
Select a priority (`balanced`, `money`, `time`, `risk`, `efficiency`, or `custom` weights) and compare **7 specialized solvers** in each mode:

- **Multi-Stop Tour & VRP Mode** (7–8 Solvers):
  - **Simulated Annealing + 2-Opt Refinement**
  - **Genetic Algorithm (Order Crossover OX1 + Elitism)**
  - **Cheapest Insertion TSP**
  - **Earliest Deadline First (EDF Time-Window Scheduler)**
  - **Weighted Multi-Objective Greedy**
  - **TSP Nearest Neighbor**
  - **Prim's Minimum Spanning Tree + Preorder Tour**
  - **Brute Force Branch-and-Bound (Exact Optimal)** for $N \le 10$
- **Point-to-Point Flight / Corridor Mode** (7 Solvers):
  - **A\* Informed Search** (admissible Euclidean heuristic + frontier trace)
  - **Weighted A\* ($\epsilon=2.5$)** (fast heuristic focus)
  - **Dijkstra Shortest Path**
  - **Bidirectional Dijkstra** (meet-in-the-middle dual frontier)
  - **Bellman-Ford Relaxation**
  - **Greedy Best-First Search**
  - **Constrained Pareto Label-Setting** (discovers non-dominated Cost vs. Time vs. Risk paths respecting max hops, budget, risk caps, and time windows)
- **Operational Constraints & Gantt Schedule**:
  - Tracks arrival time, early wait buffers, service duration, departure time, time-window violations, vehicle capacity limits, max budget, and max risk caps.

### 3. Pareto Cost / Time / Risk Trade-Off Explorer
- Adjust priority presets or normalized weights ($\alpha$ Cost, $\beta$ Time, $\gamma$ Risk) interactively or inspect the automatically generated **Pareto Frontier** scatter plot—click any Pareto point to visualize its route and Gantt schedule.

---

## Included Benchmark Scenarios

1. **`global_50_logistics_hub` (Default — 50 Nodes)**: Large-scale 50-node, 141-corridor network featuring critical biohazard hubs, expressway toll multipliers (`0.42x–2.95x`), staggered time windows, and variable payload demands.
2. **`metro_22_checkpoints`**: 22-checkpoint Mega-City logistics network with high cost/time/risk variability.
3. **`continental_18_hubs`**: 18-city multi-hub transcontinental air & freight network (`SEA` $\rightarrow$ `MIA`) with 39 sparse flight corridors and turbulence zones.
4. **`urban_garbage_collection` (DAA Benchmark)**: 10-node Urban Route & Risk Optimization dataset (`Depot`, `Sector A`–`I`) with exact parity to the classic C++ benchmark (`Brute Force Risk = 210`, `NN Dist = 34.0966`, `Prim's MST = 26.324`, `Greedy Risk = 214`, `Simulated Annealing Risk = 210`).
5. **`flight_corridor_network`**: 11-hub North America air corridor graph (`SFO` $\rightarrow$ `JFK`).
6. **`regional_supply_chain`**: 12-station autonomous fleet & drone cold-chain distribution network.

---

## Verified 50-Node Benchmark Highlights (`Nexus-50`)

- **Tour Mode (`Balanced` Priority)**:
  - `Simulated Annealing + 2-Opt`: `445.81 km` | `12.20 h` | `$6,256.2` | `Risk 4,959.2` (**PASS**, Recommended)
  - `Weighted Greedy`: `417.03 km` | `12.86 h` | `$6,218.2` | `Risk 5,013.1` (**PASS**)
  - `Cheapest Insertion TSP`: `433.02 km` | `12.63 h` | `$6,042.7` | `Risk 6,107.6` (`FAIL 2`)
  - `Nearest Neighbor`: `343.23 km` | `14.75 h` | `$5,643.2` | `Risk 7,450.0` (`FAIL 10`)
  - `Prim's MST + Preorder`: `383.38 km` | `15.45 h` | `$6,146.2` | `Risk 7,240.5` (`FAIL 17`)
  - `EDF Scheduler`: `1017.13 km` | `22.27 h` | `$15,183.2` | `Risk 5,200.0` (`FAIL 19`)
- **Tour Mode (`Time` Priority)**:
  - `Cheapest Insertion TSP` wins at **`11.72 h` (`PASS`)**, beating `Simulated Annealing` (`11.96 h`) and `Genetic Algorithm` (`13.49 h`).
- **Corridor Mode (`nd_05` $\rightarrow$ `nd_49`)**:
  - Under `Time` priority, `Constrained Pareto Label-Setting` discovers a **`3.64 h`** time-window-optimized path vs. `5.31 h` (`A*` / `Dijkstra`) and `5.54 h` (`Greedy Best-First`), while `Weighted A*` reduces node expansions from `50` (`Dijkstra`) to `9`.

---

## Directory Structure

```text
RouteFlightPlanner/
├── .github/workflows/ci.yml
├── configs/config.yaml
├── data/scenarios/
│   ├── global_50_logistics_hub.json
│   ├── metro_22_checkpoints.json
│   ├── continental_18_hubs.json
│   ├── urban_garbage_collection.json
│   ├── flight_corridor_network.json
│   └── regional_supply_chain.json
├── src/
│   ├── solvers/
│   │   ├── pathfinding.py
│   │   └── routing.py
│   ├── static/index.html
│   ├── api.py
│   ├── cli.py
│   ├── config.py
│   ├── graph.py
│   ├── planner.py
│   └── schema.py
├── tests/
├── Dockerfile
├── Makefile
├── pyproject.toml
├── requirements.txt
└── README.md
```

---

## Quick Start

### 1. Install
```bash
pip install -r requirements.txt
pip install -e .
```

### 2. Launch Interactive Studio (Web UI + API)
```bash
uvicorn src.api:app --host 0.0.0.0 --port 8000 --reload
```
Open **`http://localhost:8000`** in your browser. OpenAPI documentation is available at **`http://localhost:8000/docs`**.

### 3. Run Terminal CLI
```bash
python -m src.cli scenarios
python -m src.cli compare --scenario urban_garbage_collection --w-cost 0 --w-time 0 --w-risk 1
python -m src.cli compare --scenario flight_corridor_network --mode point_to_point
```

### 4. Testing & Linting
```bash
ruff check .
pytest tests/ -v
```
