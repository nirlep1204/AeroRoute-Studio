"""
Reproducible on-demand benchmarking and multi-run analytics for AeroRoute solvers.

Separated intentionally from production startup and unit tests unless explicitly invoked.
Uses only the Python standard library (`time`, `tracemalloc`, `statistics`).
"""

from __future__ import annotations

import statistics
import time
import tracemalloc
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Sequence

from src.capabilities import check_algorithm_compatibility
from src.graph import GraphContext
from src.planner import RoutePlannerService
from src.schema import PlanningConstraints, Scenario


@dataclass
class BenchmarkRun:
    run_index: int
    seed: int
    runtime_ms: float
    preprocessing_ms: float
    peak_memory_kb: float
    objective_score: float
    total_distance: float
    total_time: float
    total_cost: float
    cumulative_risk: float
    vehicles_used: int
    is_feasible: bool
    violations: List[str]
    optimality_status: str
    timed_out: bool = False
    optimality_gap_pct: Optional[float] = None


@dataclass
class AlgorithmBenchmarkSummary:
    algorithm: str
    runs: int
    feasible_runs: int
    mean_objective: float
    median_objective: float
    stdev_objective: float
    best_objective: float
    mean_runtime_ms: float
    median_runtime_ms: float
    mean_preprocessing_ms: float
    mean_peak_memory_kb: float
    mean_distance: float
    mean_time: float
    mean_cost: float
    vehicles_used_min: int
    vehicles_used_max: int
    best_gap_pct: Optional[float]
    optimality_status: str
    compatible: bool
    compatibility_reasons: List[str] = field(default_factory=list)
    run_details: List[BenchmarkRun] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _compute_reference_optimum(
    planner: RoutePlannerService,
    scenario: Scenario,
    constraints: PlanningConstraints,
) -> Optional[float]:
    """Compute exact reference bound when an exact solver applies cleanly."""
    effective_mode = constraints.mode or scenario.default_mode
    if effective_mode == "point_to_point":
        try:
            ref = planner.solve(scenario, "dijkstra", constraints)
            return ref.objective_score if ref.is_feasible else None
        except Exception:
            return None
    if effective_mode == "tour" and constraints.num_vehicles <= 1:
        origin_id = constraints.origin_id or scenario.origin_id
        dest_id = constraints.destination_id or scenario.destination_id
        service_count = len(
            [n for n in scenario.nodes if n.id not in (origin_id, dest_id) and n.demand >= 0]
        )
        if service_count <= 7:
            try:
                ref = planner.solve(scenario, "brute_force", constraints)
                return ref.objective_score if ref.is_feasible else None
            except Exception:
                return None
    return None


def run_reproducible_benchmark(
    planner: RoutePlannerService,
    scenario: Scenario,
    algorithms: Sequence[str],
    constraints: Optional[PlanningConstraints] = None,
    runs: int = 3,
    base_seed: int = 42,
    reference_optimum: Optional[float] = None,
    auto_reference: bool = True,
    measure_memory: bool = True,
    timeout_ms: Optional[float] = None,
) -> List[AlgorithmBenchmarkSummary]:
    """
    Execute multiple reproducible runs per algorithm on the exact same scenario and constraints.

    Computes runtime, preprocessing time, peak traced memory (KB), objective statistics
    (mean, median, stdev, best), vehicles used, feasibility/violations, and optimality gap.
    """
    if runs < 1:
        raise ValueError("runs must be >= 1")

    base_constraints = constraints or PlanningConstraints()
    effective_ref = reference_optimum
    if effective_ref is None and auto_reference:
        effective_ref = _compute_reference_optimum(planner, scenario, base_constraints)

    summaries: List[AlgorithmBenchmarkSummary] = []

    for algo in algorithms:
        run_details: List[BenchmarkRun] = []

        # Measure shared context/preprocessing setup & compatibility once before runs
        t_pre0 = time.perf_counter()
        ctx_probe = GraphContext(scenario, base_constraints, planner.config.solver)
        prep_ms = (time.perf_counter() - t_pre0) * 1000.0
        compat = check_algorithm_compatibility(algo, ctx_probe)

        for idx in range(runs):
            run_seed = base_seed + idx
            run_constraints = base_constraints.model_copy(update={"seed": run_seed, "strict_compatibility": False})

            was_tracing = tracemalloc.is_tracing()
            if measure_memory and not was_tracing:
                tracemalloc.start()

            t0 = time.perf_counter()
            sol = planner.solve(scenario, algo, run_constraints)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            peak_kb = 0.0
            if measure_memory:
                _, peak_bytes = tracemalloc.get_traced_memory()
                peak_kb = peak_bytes / 1024.0
                if not was_tracing:
                    tracemalloc.stop()

            timed_out = bool(timeout_ms is not None and elapsed_ms > timeout_ms)
            gap_pct: Optional[float] = None
            if effective_ref is not None and abs(effective_ref) > 1e-9 and sol.is_feasible:
                gap_pct = ((sol.objective_score - effective_ref) / abs(effective_ref)) * 100.0

            vehicles_used = sum(
                1 for vr in (sol.vehicle_routes or []) if len(vr.path_ids) > 1 or any(s.stop_role == "serve" for s in vr.schedule)
            )
            if vehicles_used == 0 and len(sol.path_ids) > 1:
                vehicles_used = 1

            run_details.append(
                BenchmarkRun(
                    run_index=idx,
                    seed=run_seed,
                    runtime_ms=elapsed_ms,
                    preprocessing_ms=prep_ms,
                    peak_memory_kb=peak_kb,
                    objective_score=sol.objective_score,
                    total_distance=sol.total_distance,
                    total_time=sol.total_time,
                    total_cost=sol.total_cost,
                    cumulative_risk=sol.cumulative_risk,
                    vehicles_used=vehicles_used,
                    is_feasible=sol.is_feasible and not timed_out,
                    violations=list(sol.violations) + (["Benchmark timeout exceeded"] if timed_out else []),
                    optimality_status=sol.optimality_status,
                    timed_out=timed_out,
                    optimality_gap_pct=gap_pct,
                )
            )

        objs = [r.objective_score for r in run_details]
        feasible_objs = [r.objective_score for r in run_details if r.is_feasible]
        runtimes = [r.runtime_ms for r in run_details]
        gaps = [r.optimality_gap_pct for r in run_details if r.optimality_gap_pct is not None]
        veh_counts = [r.vehicles_used for r in run_details]

        best_pool = feasible_objs if feasible_objs else objs
        summaries.append(
            AlgorithmBenchmarkSummary(
                algorithm=algo,
                runs=runs,
                feasible_runs=len(feasible_objs),
                mean_objective=statistics.fmean(objs),
                median_objective=statistics.median(objs),
                stdev_objective=statistics.stdev(objs) if len(objs) > 1 else 0.0,
                best_objective=min(best_pool),
                mean_runtime_ms=statistics.fmean(runtimes),
                median_runtime_ms=statistics.median(runtimes),
                mean_preprocessing_ms=statistics.fmean([r.preprocessing_ms for r in run_details]),
                mean_peak_memory_kb=statistics.fmean([r.peak_memory_kb for r in run_details]),
                mean_distance=statistics.fmean([r.total_distance for r in run_details]),
                mean_time=statistics.fmean([r.total_time for r in run_details]),
                mean_cost=statistics.fmean([r.total_cost for r in run_details]),
                vehicles_used_min=min(veh_counts),
                vehicles_used_max=max(veh_counts),
                best_gap_pct=min(gaps) if gaps else None,
                optimality_status=run_details[0].optimality_status if run_details else "feasible",
                compatible=compat.compatible,
                compatibility_reasons=list(compat.reasons),
                run_details=run_details,
            )
        )

    return summaries


def format_benchmark_markdown(summaries: Sequence[AlgorithmBenchmarkSummary]) -> str:
    """Format multi-run benchmark summaries into a compact Markdown table."""
    lines = [
        "| Algorithm | Compatible | Status | Feasible | Mean Obj | Median Obj | Stdev | Best Obj | Gap (%) | Mean Time (ms) | Peak Mem (KB) | Vehicles |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in summaries:
        gap_str = f"{s.best_gap_pct:+.2f}%" if s.best_gap_pct is not None else "n/a"
        veh_str = str(s.vehicles_used_min) if s.vehicles_used_min == s.vehicles_used_max else f"{s.vehicles_used_min}-{s.vehicles_used_max}"
        lines.append(
            f"| `{s.algorithm}` | {'yes' if s.compatible else 'no'} | {s.optimality_status} | "
            f"{s.feasible_runs}/{s.runs} | {s.mean_objective:.3f} | {s.median_objective:.3f} | "
            f"{s.stdev_objective:.3f} | {s.best_objective:.3f} | {gap_str} | "
            f"{s.mean_runtime_ms:.2f} | {s.mean_peak_memory_kb:.1f} | {veh_str} |"
        )
    return "\n".join(lines)
