import math
from typing import Dict, List, Literal, Tuple, cast

from src.schema import Edge, Node, OsmImportRequest, Scenario

_OSM_PRESETS: Dict[str, Dict[str, object]] = {
    "manhattan_midtown": {
        "name": "Manhattan Midtown (Real Map OSM)",
        "description": "Real WGS84 Midtown Manhattan street grid (5th/Lex/Park Ave, one-ways, Queensboro approach) ready for MapLibre GL + deck.gl.",
        "origin_id": "ny_penn",
        "destination_id": "ny_bellevue",
        "nodes": [
            {"id": "ny_penn", "name": "Penn Station Hub", "lat": 40.7506, "lon": -73.9935, "node_type": "hub", "risk": 2.2, "demand": 0.0, "tw_start": 5.0, "tw_end": 23.0},
            {"id": "ny_times", "name": "Times Square", "lat": 40.7580, "lon": -73.9855, "node_type": "priority", "risk": 4.8, "demand": 6.0, "tw_start": 6.0, "tw_end": 21.0},
            {"id": "ny_bryant", "name": "Bryant Park 6th", "lat": 40.7536, "lon": -73.9832, "node_type": "standard", "risk": 2.4, "demand": 4.0, "tw_start": 6.0, "tw_end": 21.0},
            {"id": "ny_herald", "name": "Herald Sq 34th", "lat": 40.7495, "lon": -73.9878, "node_type": "standard", "risk": 3.0, "demand": 5.0, "tw_start": 6.0, "tw_end": 20.0, "transit_only": True},
            {"id": "ny_grand", "name": "Grand Central 42nd", "lat": 40.7527, "lon": -73.9772, "node_type": "hub", "risk": 3.2, "demand": 7.0, "tw_start": 6.0, "tw_end": 22.0},
            {"id": "ny_madison", "name": "Madison & 34th", "lat": 40.7478, "lon": -73.9822, "node_type": "standard", "risk": 1.8, "demand": 4.0, "tw_start": 6.0, "tw_end": 21.0, "transit_only": True},
            {"id": "ny_lex53", "name": "Lexington & 53rd", "lat": 40.7585, "lon": -73.9708, "node_type": "priority", "risk": 2.6, "demand": 5.0, "tw_start": 6.5, "tw_end": 21.0},
            {"id": "ny_un", "name": "1st Ave UN Corridor", "lat": 40.7489, "lon": -73.9680, "node_type": "standard", "risk": 1.6, "demand": 4.0, "tw_start": 6.0, "tw_end": 22.0},
            {"id": "ny_fdr34", "name": "FDR 34th Overpass", "lat": 40.7438, "lon": -73.9718, "node_type": "standard", "risk": 2.0, "demand": 3.0, "tw_start": 5.0, "tw_end": 23.0},
            {"id": "ny_bellevue", "name": "Bellevue Hospital", "lat": 40.7392, "lon": -73.9752, "node_type": "critical", "risk": 1.5, "demand": 8.0, "tw_start": 6.0, "tw_end": 23.0},
        ],
        "edges": [
            {"source": "ny_penn", "target": "ny_times", "name": "7th Ave One-Way", "road_type": "arterial", "speed_limit": 32.0, "traffic_factor": 1.5, "road_capacity": 18.0, "one_way": True},
            {"source": "ny_times", "target": "ny_penn", "name": "8th Ave Uptown Return", "road_type": "arterial", "speed_limit": 30.0, "traffic_factor": 1.4, "road_capacity": 18.0},
            {"source": "ny_penn", "target": "ny_herald", "name": "W 34th St", "road_type": "arterial", "speed_limit": 34.0, "traffic_factor": 1.3, "road_capacity": 24.0},
            {"source": "ny_times", "target": "ny_bryant", "name": "W 42nd St", "road_type": "arterial", "speed_limit": 32.0, "traffic_factor": 1.4, "road_capacity": 20.0},
            {"source": "ny_herald", "target": "ny_bryant", "name": "6th Ave Uptown", "road_type": "arterial", "speed_limit": 36.0, "traffic_factor": 1.2, "road_capacity": 22.0, "one_way": True},
            {"source": "ny_bryant", "target": "ny_grand", "name": "E 42nd Crosstown", "road_type": "arterial", "speed_limit": 30.0, "traffic_factor": 1.5, "road_capacity": 20.0},
            {"source": "ny_herald", "target": "ny_madison", "name": "E 34th Crosstown", "road_type": "arterial", "speed_limit": 35.0, "traffic_factor": 1.25, "road_capacity": 24.0},
            {"source": "ny_madison", "target": "ny_grand", "name": "Park Ave Viaduct", "road_type": "highway", "speed_limit": 45.0, "traffic_factor": 1.15, "road_capacity": 28.0},
            {"source": "ny_grand", "target": "ny_lex53", "name": "Lexington Express", "road_type": "arterial", "speed_limit": 38.0, "traffic_factor": 1.2, "road_capacity": 22.0},
            {"source": "ny_lex53", "target": "ny_un", "name": "2nd Ave Express", "road_type": "arterial", "speed_limit": 42.0, "traffic_factor": 1.15, "road_capacity": 25.0},
            {"source": "ny_grand", "target": "ny_un", "name": "42nd Tunnel Approach", "road_type": "tunnel", "speed_limit": 48.0, "traffic_factor": 1.2, "road_capacity": 20.0, "risk_score": 1.5},
            {"source": "ny_madison", "target": "ny_bellevue", "name": "E 28th St Direct", "road_type": "local", "speed_limit": 28.0, "traffic_factor": 1.35, "road_capacity": 14.0},
            {"source": "ny_un", "target": "ny_fdr34", "name": "FDR Drive South", "road_type": "highway", "speed_limit": 65.0, "traffic_factor": 1.1, "road_capacity": 35.0},
            {"source": "ny_madison", "target": "ny_fdr34", "name": "E 34th River Ramp", "road_type": "arterial", "speed_limit": 40.0, "traffic_factor": 1.15, "road_capacity": 22.0},
            {"source": "ny_fdr34", "target": "ny_bellevue", "name": "FDR Ambulance Exit", "road_type": "highway", "speed_limit": 60.0, "traffic_factor": 1.05, "road_capacity": 32.0},
        ],
    },
    "bengaluru_indiranagar": {
        "name": "Bengaluru Indiranagar–MG Road (OSM)",
        "description": "WGS84 Bengaluru emergency corridor from MG Road to Manipal Hospital across 100ft Rd & Inner Ring Rd.",
        "origin_id": "blr_mg",
        "destination_id": "blr_manipal",
        "nodes": [
            {"id": "blr_mg", "name": "MG Road Trinity", "lat": 12.9733, "lon": 77.6197, "node_type": "hub", "risk": 2.0, "tw_start": 6.0, "tw_end": 22.0},
            {"id": "blr_ulsoor", "name": "Ulsoor Lake Jct", "lat": 12.9817, "lon": 77.6285, "node_type": "standard", "risk": 2.5, "tw_start": 6.0, "tw_end": 21.0},
            {"id": "blr_domlur", "name": "Domlur Flyover", "lat": 12.9609, "lon": 77.6387, "node_type": "priority", "risk": 3.2, "tw_start": 6.0, "tw_end": 22.0},
            {"id": "blr_100ft", "name": "Indiranagar 100ft", "lat": 12.9784, "lon": 77.6408, "node_type": "standard", "risk": 3.5, "tw_start": 6.0, "tw_end": 22.0},
            {"id": "blr_cmh", "name": "CMH Road Metro", "lat": 12.9854, "lon": 77.6435, "node_type": "standard", "risk": 2.2, "tw_start": 6.0, "tw_end": 22.0, "transit_only": True},
            {"id": "blr_manipal", "name": "Manipal Hospital", "lat": 12.9592, "lon": 77.6480, "node_type": "critical", "risk": 1.4, "tw_start": 6.0, "tw_end": 23.0},
        ],
        "edges": [
            {"source": "blr_mg", "target": "blr_ulsoor", "name": "Ulsoor Rd", "road_type": "arterial", "speed_limit": 35.0, "road_capacity": 20.0},
            {"source": "blr_mg", "target": "blr_domlur", "name": "Old Airport Express", "road_type": "highway", "speed_limit": 52.0, "traffic_factor": 1.35, "road_capacity": 28.0},
            {"source": "blr_ulsoor", "target": "blr_100ft", "name": "CMH Link", "road_type": "arterial", "speed_limit": 38.0, "road_capacity": 22.0},
            {"source": "blr_100ft", "target": "blr_domlur", "name": "100 Feet Rd", "road_type": "arterial", "speed_limit": 42.0, "road_capacity": 25.0},
            {"source": "blr_100ft", "target": "blr_cmh", "name": "80 Feet Rd", "road_type": "local", "speed_limit": 30.0, "road_capacity": 16.0},
            {"source": "blr_cmh", "target": "blr_manipal", "name": "Surajpur Bypass", "road_type": "arterial", "speed_limit": 45.0, "road_capacity": 20.0},
            {"source": "blr_domlur", "target": "blr_manipal", "name": "Old Airport Flyover", "road_type": "bridge", "speed_limit": 55.0, "traffic_factor": 1.2, "road_capacity": 26.0},
        ],
    },
}


def _parse_osm_speed(raw_speed: object, road_type: str) -> float:
    """Parse OSM maxspeed string/list/number into positive km/h with safe defaults."""
    default = 55.0 if road_type == "highway" else (42.0 if road_type == "arterial" else 30.0)
    if raw_speed is None:
        return default
    if isinstance(raw_speed, list) and raw_speed:
        raw_speed = raw_speed[0]
    if isinstance(raw_speed, (int, float)) and float(raw_speed) > 0:
        return float(raw_speed)
    text = str(raw_speed).strip().lower()
    is_mph = "mph" in text
    digits = "".join(ch for ch in text.split(";")[0] if ch.isdigit() or ch == ".")
    try:
        val = float(digits) if digits else 0.0
    except ValueError:
        return default
    if val <= 0:
        return default
    return round(val * (1.60934 if is_mph else 1.0), 2)


def _bfs_connected_nodes(graph, max_nodes: int = 45) -> List[object]:
    """Select up to `max_nodes` connected vertices via BFS rather than an arbitrary slice."""
    all_nodes = list(graph.nodes)
    if not all_nodes:
        return []
    start = all_nodes[0]
    visited = [start]
    seen = {start}
    idx = 0
    while idx < len(visited) and len(visited) < max_nodes:
        cur = visited[idx]
        idx += 1
        neighbors = list(graph.successors(cur)) if hasattr(graph, "successors") else list(graph.neighbors(cur))
        for nb in neighbors:
            if nb not in seen:
                seen.add(nb)
                visited.append(nb)
                if len(visited) >= max_nodes:
                    break
    return visited


def _project_latlon_to_xy(nodes_raw: List[dict]) -> Tuple[float, float, List[Node]]:
    if not nodes_raw:
        raise ValueError("Cannot project an empty OSM node collection.")
    lat0 = sum(n["lat"] for n in nodes_raw) / len(nodes_raw)
    lon0 = sum(n["lon"] for n in nodes_raw) / len(nodes_raw)
    km_per_lat = 111.32
    km_per_lon = 111.32 * math.cos(math.radians(lat0))
    out: List[Node] = []
    min_x = min((n["lon"] - lon0) * km_per_lon for n in nodes_raw)
    min_y = min((n["lat"] - lat0) * km_per_lat for n in nodes_raw)
    for n in nodes_raw:
        px = round(((n["lon"] - lon0) * km_per_lon - min_x) + 1.0, 3)
        py = round(((n["lat"] - lat0) * km_per_lat - min_y) + 1.0, 3)
        out.append(
            Node(
                id=n["id"],
                name=n["name"],
                x=px,
                y=py,
                lat=n["lat"],
                lon=n["lon"],
                node_type=n.get("node_type", "standard"),
                risk=n.get("risk", 2.0),
                demand=n.get("demand", 4.0),
                tw_start=n.get("tw_start", 6.0),
                tw_end=n.get("tw_end", 22.0),
                transit_only=n.get("transit_only", False),
            )
        )
    return lat0, lon0, out


def import_osm_scenario(req: OsmImportRequest) -> Scenario:
    """Import real OSM street network via OSMnx if installed & requested, or curated WGS84 OSM presets."""
    preset_key = req.preset or "manhattan_midtown"
    if (req.place_query or (req.lat is not None and req.lon is not None)):
        try:
            import osmnx as ox  # type: ignore

            if req.place_query:
                g = ox.graph_from_place(req.place_query, network_type="drive", simplify=True)
            else:
                g = ox.graph_from_point(
                    (req.lat, req.lon), dist=req.dist_meters, network_type="drive", simplify=True
                )
            # Select a connected subgraph up to 45 nodes so canvas and routing stay valid
            node_ids = _bfs_connected_nodes(g, max_nodes=45)
            sub = g.subgraph(node_ids)
            raw_nodes = []
            for nid, data in sub.nodes(data=True):
                raw_nodes.append(
                    {
                        "id": f"osm_{nid}",
                        "name": f"OSM {str(nid)[-4:]}",
                        "lat": float(data["y"]),
                        "lon": float(data["x"]),
                        "node_type": "standard",
                    }
                )
            _, _, nodes = _project_latlon_to_xy(raw_nodes)
            edges: List[Edge] = []
            seen_arcs = set()
            for u, v, _, data in sub.edges(keys=True, data=True):
                if u == v or (u, v) in seen_arcs:
                    continue
                seen_arcs.add((u, v))
                name = data.get("name", "OSM Street")
                if isinstance(name, list):
                    name = name[0]
                hw = data.get("highway", "residential")
                if isinstance(hw, list):
                    hw = hw[0]
                hw_str = str(hw).lower()
                rt: Literal["highway", "arterial", "local"] = (
                    "highway"
                    if "motorway" in hw_str or "trunk" in hw_str
                    else ("arterial" if "primary" in hw_str or "secondary" in hw_str else "local")
                )
                raw_len = data.get("length")
                dist_km = round(float(raw_len) / 1000.0, 4) if isinstance(raw_len, (int, float)) and raw_len > 0 else None
                edges.append(
                    Edge(
                        source=f"osm_{u}",
                        target=f"osm_{v}",
                        name=str(name),
                        road_type=rt,
                        speed_limit=_parse_osm_speed(data.get("maxspeed"), rt),
                        distance=dist_km,
                        # OSMnx MultiDiGraph encodes bidirectional roads as opposing directed arcs
                        one_way=True,
                    )
                )
            if len(nodes) >= 2:
                nodes[0].node_type = "hub"
                nodes[-1].node_type = "critical"
                slug = (req.place_query or "osm_point").lower().replace(",", "").replace(" ", "_")[:24]
                return Scenario(
                    schema_version="2.0",
                    id=f"osm_{slug}",
                    name=f"OSM: {req.place_query or f'{req.lat:.3f},{req.lon:.3f}'}",
                    domain="urban_dispatch",
                    description="Live OpenStreetMap road network imported via OSMnx.",
                    coord_system="geo",
                    default_mode="point_to_point",
                    allow_implicit_edges=False,
                    use_time_dependent=True,
                    origin_id=nodes[0].id,
                    destination_id=nodes[-1].id,
                    vehicle_speed=40.0,
                    cost_per_distance=14.0,
                    vehicle_capacity=120.0,
                    start_time=8.0,
                    distance_unit="km",
                    nodes=nodes,
                    edges=edges,
                )
        except Exception:
            # Fallback cleanly to curated real-map WGS84 preset if osmnx is not installed or offline
            pass

    if preset_key not in _OSM_PRESETS:
        preset_key = "manhattan_midtown"
    p = _OSM_PRESETS[preset_key]
    _, _, nodes = _project_latlon_to_xy(cast(List[dict], p["nodes"]))
    edges = [Edge(**e) for e in cast(List[dict], p["edges"])]
    return Scenario(
        schema_version="2.0",
        id=preset_key,
        name=str(p["name"]),
        domain="urban_dispatch",
        description=str(p["description"]),
        coord_system="geo",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        use_time_dependent=True,
        origin_id=str(p["origin_id"]),
        destination_id=str(p["destination_id"]),
        vehicle_speed=40.0,
        cost_per_distance=14.0,
        vehicle_capacity=140.0,
        start_time=8.25,
        distance_unit="km",
        nodes=nodes,
        edges=edges,
    )
