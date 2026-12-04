from pathlib import Path
from typing import Annotated, Literal, Optional, cast

import typer
import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.planner import RoutePlannerService
from src.schema import PlanningConstraints

app = typer.Typer(
    name="route-planner",
    help="Route & Flight Logistics Planner CLI",
    add_completion=False,
)
console = Console()


@app.command("scenarios")
def list_scenarios():
    service = RoutePlannerService()
    items = service.list_scenarios()
    table = Table(title="Available Planning Scenarios", border_style="cyan")
    table.add_column("ID", style="bold magenta", no_wrap=True)
    table.add_column("Name", style="white")
    table.add_column("Domain", style="cyan")
    table.add_column("Mode", style="green")
    table.add_column("Nodes", justify="right")

    for sc in items:
        table.add_row(sc.id, sc.name, sc.domain, sc.default_mode, str(len(sc.nodes)))
    console.print(table)


@app.command("compare")
def compare(
    scenario_id: Annotated[
        Optional[str], typer.Option("--scenario", "-s", help="Scenario ID or JSON path")
    ] = None,
    mode: Annotated[
        Optional[str], typer.Option("--mode", "-m", help="Routing mode: tour or point_to_point")
    ] = None,
    priority: Annotated[
        str,
        typer.Option(
            "--priority",
            "-p",
            help="Priority: balanced, money, time, risk, efficiency, custom",
        ),
    ] = "balanced",
    weight_cost: Annotated[float, typer.Option("--w-cost", help="Cost weight")] = 0.0,
    weight_time: Annotated[float, typer.Option("--w-time", help="Time weight")] = 0.0,
    weight_risk: Annotated[float, typer.Option("--w-risk", help="Risk weight")] = 1.0,
    enforce_tw: Annotated[
        bool, typer.Option("--tw/--no-tw", help="Enforce time windows")
    ] = True,
    enforce_cap: Annotated[
        bool, typer.Option("--cap/--no-cap", help="Enforce vehicle capacity")
    ] = True,
    output: Annotated[
        Optional[Path], typer.Option("--output", "-o", help="Export JSON path")
    ] = None,
):
    service = RoutePlannerService()
    try:
        scenario = service.load_scenario(scenario_id)
    except FileNotFoundError as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    active_mode = cast(Literal["tour", "point_to_point"], mode or scenario.default_mode)
    active_priority = cast(
        Literal["balanced", "money", "time", "risk", "efficiency", "custom"],
        priority,
    )
    constraints = PlanningConstraints(
        mode=active_mode,
        priority=active_priority,
        weight_cost=weight_cost,
        weight_time=weight_time,
        weight_risk=weight_risk,
        enforce_time_windows=enforce_tw,
        enforce_capacity=enforce_cap,
    )
    res = service.compare(scenario, constraints=constraints)

    console.print(
        Panel.fit(
            f"[bold cyan]{scenario.name}[/bold cyan]\n"
            f"Mode: [magenta]{res.mode}[/magenta] | Nodes: {len(scenario.nodes)} | "
            f"Pareto Points: {len(res.pareto_frontier)}",
            border_style="cyan",
        )
    )

    table = Table(title="Algorithm Benchmark Comparison", border_style="purple")
    table.add_column("Algorithm", style="bold white", no_wrap=True)
    table.add_column("Distance", justify="right", style="cyan")
    table.add_column("Time (hr)", justify="right", style="blue")
    table.add_column("Cost", justify="right", style="yellow")
    table.add_column("Risk", justify="right", style="magenta")
    table.add_column("Feasible", justify="center")
    table.add_column("Runtime (ms)", justify="right", style="green")

    for sol in res.solutions:
        feas = "[green]PASS[/green]" if sol.is_feasible else f"[red]FAIL ({len(sol.violations)})[/red]"
        table.add_row(
            sol.display_name,
            f"{sol.total_distance:.4f}",
            f"{sol.total_time:.2f}",
            f"{sol.total_cost:.2f}",
            f"{sol.cumulative_risk:.1f}",
            feas,
            f"{sol.runtime_ms:.2f}",
        )
    console.print(table)

    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(res.model_dump_json(indent=2), encoding="utf-8")
        console.print(f"[green]Exported comparison -> {output}[/green]")


@app.command("serve")
def serve(
    host: Annotated[str, typer.Option("--host", help="Bind host")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="Bind port")] = 8000,
    reload: Annotated[bool, typer.Option("--reload", help="Enable hot reload")] = False,
):
    uvicorn.run("src.api:app", host=host, port=port, reload=reload)


@app.command("version")
def version():
    service = RoutePlannerService()
    console.print(
        f"[bold cyan]{service.config.app.title}[/bold cyan] v{service.config.app.version}"
    )


if __name__ == "__main__":
    app()
