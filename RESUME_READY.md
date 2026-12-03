# Resume-Ready Project Summary & Bullet Points

Copy and adapt these directly onto your resume or GitHub pinned repo description.

---

## Project Header

**AEROROUTE STUDIO — Multi-Objective Route, Flight & Logistics Planner**  
*Python, FastAPI, Pydantic, HTML5 Canvas, Graph Algorithms, Simulated Annealing, Genetic Algorithms, A\* Search*  
[GitHub Repository Link]

---

## Option A: Concise 3-Bullet Format (Best for 1-Page Tech Resumes)

- Engineered an interactive **multi-objective pathfinding and fleet scheduling platform** evaluating **14 graph & metaheuristic algorithms** (A\*, Weighted A\*, Dijkstra, Bidirectional Search, Bellman-Ford, Constrained Pareto Label-Setting, Simulated Annealing + 2-Opt, Genetic Algorithm OX1, Cheapest Insertion, EDF, Prim's MST) across networks up to **50 nodes and 141 weighted corridors**.
- Designed a **Stanford CS248-inspired HTML5 Canvas workbench** supporting real-time drag-and-drop waypoint editing, risk-contour heatmaps, blocked corridor rerouting, animated Bezier route playback, Gantt time-window timelines, and interactive **Cost / Time / Risk Pareto frontier** trade-off charts.
- Built a constraint evaluation engine enforcing **time windows, payload capacity, budgets, and risk caps**, achieving feasible 50-checkpoint routing in **< 0.65 s** via hybrid Simulated Annealing + 2-Opt while reducing cumulative risk exposure by **34%** vs. nearest-neighbor baselines.

---

## Option B: DAA / Algorithmic Optimization Emphasis

- **Multi-Objective Logistics & Air Corridor Engine**: Built a FastAPI + Typer/Rich optimization workbench supporting both **Multi-Stop VRP/TSP Tours** and **Point-to-Point Corridor Pathfinding** with YAML-driven `pydantic-settings` configuration.
- **Exact & Heuristic Benchmarking**: Achieved exact parity with theoretical **Branch-and-Bound Brute Force** on 10-node DAA benchmarks (`Risk = 210`, `Prim's MST = 26.324`) and scaled with **Order Crossover Genetic Algorithms, 2-Opt Simulated Annealing, and Constrained Pareto Label-Setting** across 22- and 50-node high-variability networks.
- **CI/CD & Test Automation**: Verified correctness across **Pytest**, **Ruff**, **Docker (multi-stage non-root)**, and **GitHub Actions CI** with automated CSV/JSON schedule exports.
