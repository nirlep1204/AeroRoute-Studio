import os
from pathlib import Path
from typing import Any, Dict, List

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseModel):
    title: str = "Route & Flight Logistics Planner"
    version: str = "1.0.0"
    scenarios_dir: str = "data/scenarios"
    output_dir: str = "outputs"
    default_scenario: str = "urban_garbage_collection"


class SolverSettings(BaseModel):
    default_mode: str = "tour"
    sa_initial_temp: float = 5000.0
    sa_cooling_rate: float = 0.9992
    sa_iterations: int = 3500
    pareto_sa_iterations: int = 1200
    sa_seed: int = 42
    ga_population: int = 48
    ga_generations: int = 75
    ga_mutation_rate: float = 0.22
    ga_seed: int = 42
    weighted_astar_epsilon: float = 2.5
    greedy_risk_weight: float = 0.65
    greedy_distance_weight: float = 0.35
    brute_force_max_nodes: int = 10
    two_opt_max_passes: int = 250
    pareto_two_opt_passes: int = 4
    pareto_weight_steps: int = 9
    penalty_window_violation: float = 1000.0
    penalty_capacity_violation: float = 1500.0
    penalty_blocked_edge: float = 100000.0
    penalty_budget_violation: float = 1200.0
    budget_penalty_scale: float = 0.01
    blocked_hop_penalty: float = 1e6
    eps: float = 1e-9
    time_window_eps: float = 1e-6
    dist_tie_weight: float = 1e-4
    frontier_trace_limit: int = 12
    visited_trace_limit: int = 100
    pareto_max_pops: int = 6000
    pareto_max_goals: int = 36
    namoa_max_pops: int = 5000
    namoa_max_goals: int = 32
    alt_num_landmarks: int = 4
    ch_witness_max_hops: int = 8
    sa_temp_scale: float = 0.001
    sa_two_opt_prob: float = 0.35
    sa_warm_start_max_stops: int = 35
    sa_large_tour_threshold: int = 25
    sa_large_tour_two_opt_passes: int = 12
    ci_exact_max_unvisited: int = 18
    ci_tw_urgency_weight: float = 0.05
    greedy_min_weight: float = 0.05
    fleet_balance_weight: float = 0.08
    vrp_cost_scale: int = 100
    vrp_obj_scale: int = 10000
    priority_presets: Dict[str, List[float]] = Field(
        default_factory=lambda: {
            "balanced": [0.34, 0.33, 0.33],
            "money": [1.0, 0.0, 0.0],
            "time": [0.0, 1.0, 0.0],
            "risk": [0.0, 0.0, 1.0],
            "efficiency": [0.55, 0.35, 0.10],
        }
    )


class DefaultsSettings(BaseModel):
    speed_units_per_hour: float = 4.0
    cost_per_unit_distance: float = 10.0
    service_time_hours: float = 0.25
    start_time_hours: float = 6.0
    max_capacity: float = 60.0
    max_budget: float = 2500.0
    max_risk_limit: float = 500.0
    weight_cost: float = 0.34
    weight_time: float = 0.33
    weight_risk: float = 0.33


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PLANNER_",
        env_nested_delimiter="__",
        extra="ignore",
    )

    app: AppSettings = Field(default_factory=AppSettings)
    solver: SolverSettings = Field(default_factory=SolverSettings)
    defaults: DefaultsSettings = Field(default_factory=DefaultsSettings)

    @classmethod
    def from_yaml(cls, path: str | Path | None = None) -> "AppConfig":
        if path is None:
            path = Path(__file__).resolve().parent.parent / "configs" / "config.yaml"
        else:
            path = Path(path)

        data: Dict[str, Any] = {}
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                loaded = yaml.safe_load(f)
                if isinstance(loaded, dict):
                    data = loaded
        return cls(**data)

    def resolve_path(self, relative_path: str) -> Path:
        p = Path(relative_path)
        if p.is_absolute():
            return p
        project_root = Path(__file__).resolve().parent.parent
        return project_root / p


def get_config_path() -> Path:
    return Path(
        os.environ.get(
            "PLANNER_CONFIG_PATH",
            str(Path(__file__).resolve().parent.parent / "configs" / "config.yaml"),
        )
    )
