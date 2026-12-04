# Resume-Ready Project Summary & Bullet Points

Copy and adapt these directly onto your resume, portfolio, or GitHub pinned repository description.

---

## Project Header

**AEROROUTE STUDIO v2.0 — Multi-Objective Routing, SOTA VRP Benchmarking & Real-Map Simulation Workbench**  
*Python, FastAPI, Pydantic v2, ES Modules, MapLibre GL JS, HTML5 Canvas, PyVRP, Google OR-Tools, SQLite, Hypothesis, Ruff, Mypy, GitHub Actions*

---

## Option A: Concise 3-Bullet Format (Best for 1-Page Tech Resumes)

- **Built AeroRoute Studio**, an interactive full-stack dispatch and logistics workbench (FastAPI, Python, ES Modules, MapLibre GL JS) benchmarking **18+ pathfinding, heuristic, and SOTA VRP solvers** (**PyVRP HGS-VRPTW**, **Google OR-Tools**, **Contraction Hierarchies**, **ALT Landmarks**, **NAMOA\***, **Yen's $k$-Shortest Paths**, Simulated Annealing + 2-Opt, Genetic Algorithm OX1) across real WGS84 street grids and 50-node / 141-corridor networks.
- **Engineered realistic urban routing & fleet mechanics** featuring Dijkstra metric-closure tours over sparse road graphs (`transit_only` junctions), directed `one_way` turn graphs (U-turn bans, left-turn penalties), piecewise time-of-day **FIFO** speeds with departure-time recommendations, and multi-vehicle fleet shifts/breaks/load-balancing with SSE progressive streaming.
- **Implemented Tier 2–4 simulation labs & rigorous CI**, including event-driven mid-route incident replanning, Selfish vs. System-Optimal **BPR congestion** equilibrium, Monte Carlo **$\text{CVaR}_{95}$** reliability analysis, greedy max-coverage hospital siting, SQLite versioning, OpenAPI TypeScript codegen, and **Hypothesis** + `pytest-benchmark` + `mypy` + `ruff` CI checks.

---

## Option B: Backend Systems & Operations Research Emphasis

- **SOTA VRP Benchmarking & Research Pathfinding (`PyVRP` + `OR-Tools` + `CH`/`ALT`/`NAMOA*`)**: Unified classic heuristics (Cheapest Insertion warm starts, 2-Opt SA, OX1 GA) with industrial VRPTW solvers to report live optimality gaps and Contraction Hierarchies / ALT scaling benchmarks over directed, time-dependent street graphs.
- **Dynamic Simulation, Congestion & Risk Lab (`src/simulation.py`)**: Built an event-driven simulation timeline for mid-route obstacle closures, BPR link-delay congestion comparisons (detour bridge jam modeling), stochastic travel-time Monte Carlo **$\text{CVaR}_{95}$** SLA scoring, and hospital response-time isochrones + station siting.
- **Full-Stack Quality, Geospatial & Security**: Modularized vanilla ES frontend into 7 modules integrated with free **MapLibre GL / OpenStreetMap** tiles and a **City Map Builder** (with live graph reachability validation), backed by SQLite + JSON schema versioning, path-traversal sanitization tests, OpenAPI client generation, and GitHub Actions CI.
