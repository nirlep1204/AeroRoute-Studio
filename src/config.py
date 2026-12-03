import os
from pathlib import Path
from typing import Any, Dict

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
    sa_iterations: int = 45000
    sa_seed: int = 42
    greedy_risk_weight: float = 0.65
    greedy_distance_weight: float = 0.35
    brute_force_max_nodes: int = 10
    two_opt_max_passes: int = 250
    pareto_weight_steps: int = 9
    penalty_window_violation: float = 1000.0
    penalty_capacity_violation: float = 1500.0
    penalty_blocked_edge: float = 100000.0
    penalty_budget_violation: float = 1200.0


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
