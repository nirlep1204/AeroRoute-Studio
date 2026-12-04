"""Generate TypeScript API types and OpenAPI schema from FastAPI's app.openapi()."""

import json
from pathlib import Path
from typing import Any, Dict

from src.api import app


def _ts_type(schema: Dict[str, Any]) -> str:
    if "$ref" in schema:
        return schema["$ref"].split("/")[-1]
    if "anyOf" in schema:
        parts = [_ts_type(s) for s in schema["anyOf"]]
        return " | ".join(dict.fromkeys(parts))
    if "enum" in schema:
        return " | ".join(json.dumps(v) for v in schema["enum"])
    t = schema.get("type")
    if t == "null":
        return "null"
    if t == "string":
        return "string"
    if t in {"number", "integer"}:
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "array":
        item_t = _ts_type(schema.get("items", {}))
        return f"Array<{item_t}>"
    if t == "object":
        return "Record<string, unknown>"
    return "unknown"


def generate() -> None:
    root = Path(__file__).resolve().parent.parent
    docs_dir = root / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    spec = app.openapi()
    (docs_dir / "openapi.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")

    schemas = spec.get("components", {}).get("schemas", {})
    lines = [
        "// Auto-generated from FastAPI OpenAPI schema via scripts/generate_api_client.py",
        "",
    ]
    for name, body in sorted(schemas.items()):
        props = body.get("properties", {})
        required = set(body.get("required", []))
        lines.append(f"export interface {name} {{")
        for prop_name, prop_schema in props.items():
            opt = "" if prop_name in required else "?"
            lines.append(f"  {prop_name}{opt}: {_ts_type(prop_schema)};")
        lines.append("}")
        lines.append("")

    out_ts = root / "src" / "static" / "js" / "api-types.d.ts"
    out_ts.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    generate()
