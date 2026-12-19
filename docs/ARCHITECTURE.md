# AeroRoute Studio — Architecture & Mathematical Design

## 1. End-to-End Execution Flow

```text
  Web UI (src/static/) / Typer CLI (src/cli.py)
                     │
                     ▼
        FastAPI (src/api.py)
                     │
                     ▼
   RoutePlannerService (src/planner.py)
     ├── 1. Path & Payload Validation (no traversal, Pydantic v2 schemas)
     ├── 2. GraphContext Build (src/graph.py)
     │      • Directed adjacency + inverse adjacency (reverse_adj)
     │      • Geographic projection / Haversine & Euclidean fallback
     │      • Geometric lower-bound matrix & custom-short-edge detection
     │      • FIFO time-dependent piecewise-positive speed profile
     │      • All-pairs shortest-path metric closure for multi-stop tours
     ├── 3. Capability & Compatibility Gate (src/capabilities.py)
     │      • Checks time-dependent weights, negative edge weights, turns,
     │        capacity, time windows, fleet size, dynamic blockages
     │      • strict_compatibility=True -> ValueError (HTTP 400)
     │      • fallback_on_incompatible=True -> explicit warning + compatible solver
     ├── 4. Solver Dispatch (src/solvers/)
     │      • pathfinding.py (Dijkstra, A*, Weighted A*, Bidir, BF, Greedy, ALT, CH, NAMOA*, Yen K)
     │      • routing.py (Brute Force, SA, GA, Cheapest Insertion, NN, Greedy, EDF, MST)
     │      • alns.py (Adaptive Large Neighborhood Search for heterogeneous VRP / VRPTW / P&D)
     │      • vrp_adapters.py (PyVRP HGS-VRPTW, Google OR-Tools VRPTW, Fleet SA, Clarke-Wright, Sweep, Dispatch)
     └── 5. Independent Constraint Verification (src/validation.py)
            • Validates endpoints, stop completeness, road blockages, turn bans
            • Validates per-vehicle capacity & shift hours, TW violations
            • Validates P&D same-vehicle pickup-before-delivery precedence
            • Validates fleet-wide budget, risk, and stop-count limits
            • Assigns honest optimality_status:
              optimal | pareto_optimal | approximate | feasible | heuristic | infeasible
```

## 2. Mathematical Model & Assumptions

### Composite Edge Cost
For weighted optimization weights `(w_cost, w_time, w_risk)` determined from `PlanningConstraints.priority` (`balanced`, `money`, `time`, `risk`, `efficiency`, `custom`), each traversed road arc `(u, v)` entered at departure hour `t`:
- **Travel Distance `d(u, v)`**: Explicit `Edge.distance` (clamped `>= 0.0`) if supplied; otherwise WGS84 Haversine distance (`_haversine_km`, `coord_system == "geo"`) or scaled 2D Euclidean distance.
- **Travel Time `tau(u, v, t)`**: Computed by `compute_fifo_travel_time` using sub-step integration across peak traffic windows so that later departure never yields an earlier arrival (**FIFO property**: if `t1 < t2`, then `t1 + tau(t1) <= t2 + tau(t2)`).
- **Monetary Cost `c(u, v)`**: `d(u, v) * cost_per_distance * Edge.cost_multiplier`.
- **Edge Weight**:
  `W(u, v, t) = w_cost * c(u, v) + w_time * tau(u, v, t) + w_risk * Edge.risk_score`.

### Heuristic Admissibility & Exactness
- **A\*** (`solve_astar`): Admissible only when `has_custom_short_edges == False` (no explicit edge has `distance < geom_dist`) and `(w_cost > 0 or w_time > 0)` and edge costs are non-negative. When custom short edges violate the Euclidean triangle inequality, A\* automatically sets `h(u) = 0` to match exact Dijkstra rather than pruning an optimal shortcut.
- **ALT** (`solve_alt`): Computes landmark triangle-inequality potentials using `use_lower_bound_time=True` (1.05x peak speed multiplier) so time-dependent traffic remains lower-bounded without breaking admissibility.
- **Contraction Hierarchies** (`ContractionHierarchyIndex` / `solve_ch`): Precomputes static upward/downward shortcuts over static arc weights. Marked incompatible with dynamic time-dependent queries or turn restrictions in `src/capabilities.py`.
- **Bellman-Ford** (`solve_bellman_ford`): Supports negative `Edge.risk_score` / cost multipliers up to `V - 1` relaxations and explicitly runs an edge pass checking for reachable negative-cost cycles (`is_feasible = False` if found).

## 3. Algorithmic Complexity Summary

| Family | Solver | Time Complexity (Worst Case) | Space |
|---|---|---|---|
| Exact P2P | `dijkstra`, `astar`, `bidirectional_search` | $O((V + E)\log V)$ static | $O(V + E)$ |
| Exact Negative-Weight | `bellman_ford` | $O(V \cdot E)$ | $O(V)$ |
| Preprocessing P2P | `alt` | $O(k(V+E)\log V)$ prep + $O((V+E)\log V)$ query | $O(kV)$ |
| Hierarchy P2P | `ch` | Witness-bounded contraction + fast upward query | $O(V + E_{\text{shortcuts}})$ |
| Multi-Objective / $k$-Path | `namoa_star`, `yens_k_shortest` | Label-exponential / $O(K V (E + V\log V))$ | $O(L_{\max})$ |
| Exact Small Tour | `brute_force` | $O(S!)$ ($S \le 10$) | $O(S)$ |
| Metric Closure Prep | `GraphContext._build_metric_closure` | $O(R (V + E)\log V)$ for $R$ service stops | $O(R^2)$ |
| Fleet Metaheuristic | `alns` | $O(I \cdot V_{\text{fleet}} \cdot R^2)$ | $O(R)$ |

## 4. Storage, Reproducibility & Security

- **Persistence (`src/storage.py`)**: Scenarios are mirrored into SQLite (`data/scenarios/scenarios.db`) inside explicit `BEGIN IMMEDIATE` transactions with rollback on errors. Scenario JSON writes in `RoutePlannerService.save_scenario` write to a temporary file and atomically swap via `os.replace`.
- **Path Traversal Guard (`src/planner.py`)**: `load_scenario` rejects scenario IDs containing `/`, `\`, or `..`.
- **Reproducible Benchmarking (`src/benchmarking.py`)**: Multi-run analytics (`mean`, `median`, `stdev`, `best`, peak `tracemalloc` memory, preprocessing time, optimality gap) operate on explicit fixed seeds outside server startup and default pytest runs.
