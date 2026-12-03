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

### 2. Multi-Objective Algorithms & Scheduling
- **Multi-Stop Tour & VRP Mode**:
  - **Brute Force (Exact Optimal)** for $N \le 10$
  - **Simulated Annealing + 2-Opt Refinement**
  - **Weighted Multi-Objective Greedy**
  - **TSP Nearest Neighbor**
  - **Prim's Minimum Spanning Tree + Preorder Tour**
- **Point-to-Point Flight / Corridor Mode**:
  - **A\* Informed Search** (admissible Euclidean heuristic + frontier trace)
  - **Dijkstra Shortest Path**
  - **Constrained Pareto Label-Setting** (discovers non-dominated Cost vs. Time vs. Risk paths respecting max hops, budget, risk caps, and time windows)
- **Operational Constraints & Gantt Schedule**:
  - Tracks arrival time, early wait buffers, service duration, departure time, time-window violations, vehicle capacity limits, max budget, and max risk caps.

### 3. Pareto Cost / Time / Risk Trade-Off Explorer
- Adjust normalized weights ($\alpha$ Cost, $\beta$ Time, $\gamma$ Risk) interactively or inspect the automatically generated **Pareto Frontier** scatter plot—click any Pareto point to visualize its route and Gantt schedule.

---

## Included Benchmark Scenarios

1. **`urban_garbage_collection` (DAA Benchmark)**: 10-node Urban Route & Risk Optimization dataset (`Depot`, `Sector A`–`I`) with exact parity to the classic C++ benchmark (`Brute Force Risk = 210`, `NN Dist = 34.0966`, `Prim's MST = 26.324`, `Greedy Risk = 214`, `Simulated Annealing Risk = 210`).
2. **`flight_corridor_network`**: 11-hub transcontinental air corridor graph (`SFO` $\rightarrow$ `JFK`) with airspace turbulence risk, cost multipliers, and turnaround windows.
3. **`regional_supply_chain`**: 12-station autonomous fleet & drone cold-chain distribution network.

---

## Directory Structure

```text
RouteFlightPlanner/
├── .github/workflows/ci.yml
├── configs/config.yaml
├── data/scenarios/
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
