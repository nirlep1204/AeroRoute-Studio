from src.config import AppConfig


def test_config_loads_from_yaml():
    cfg = AppConfig.from_yaml()
    assert cfg.app.default_scenario == "urban_garbage_collection"
    assert cfg.solver.sa_iterations > 0
    assert cfg.solver.brute_force_max_nodes == 10
    assert cfg.defaults.speed_units_per_hour > 0
