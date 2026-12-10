from pathlib import Path
import json
import math
import os
import threading
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import networkx as nx
import streamlit as st

from gis_layers import read_gpkg_features
import scenario_generation
from simulation import load_inputs, node_coordinate_lookup, run_simulation
from tsunami_scenarios import load_valid_tsunami_scenarios, scenario_input_revision


st.set_page_config(page_title="Evacuation Scenario Explorer", page_icon="🌊", layout="wide", initial_sidebar_state="collapsed")
st.markdown(
    """<style>
    [data-testid="stAppViewBlockContainer"] {
        height: calc(100vh - 4rem); max-height: calc(100vh - 4rem);
        overflow: hidden; padding-top: 0 !important; padding-bottom: .5rem;
    }
    section[data-testid="stMain"] { height: calc(100vh - 1rem); overflow: hidden; }
    div[data-testid="stHorizontalBlock"] { align-items: flex-start; }
    .st-key-map_stage {
        position: sticky; top: 0; z-index: 20; align-self: flex-start;
        height: calc(100vh - 6rem) !important; max-height: calc(100vh - 6rem);
        overflow-y: auto; background: var(--background-color); padding: 0 .4rem .4rem;
    }
    .st-key-right_results_panel {
        height: calc(100vh - 5rem) !important; max-height: calc(100vh - 5rem);
        overflow-y: auto; padding: .15rem .4rem .5rem; background: var(--background-color);
    }
    .st-key-map_controls_dock_open, .st-key-map_controls_dock_closed {
        position: fixed; bottom: .8rem; max-height: 44vh; overflow-y: auto;
        z-index: 1000; padding: .45rem .7rem; border: 1px solid rgba(100,116,139,.42);
        border-radius: .8rem; background: rgba(255,255,255,.97);
        box-shadow: 0 8px 26px rgba(15,23,42,.2); backdrop-filter: blur(8px);
    }
    .st-key-map_controls_dock_open {
        left: max(18vw, 310px); width: min(56vw, 1080px);
    }
    .st-key-map_controls_dock_closed {
        right: max(23vw, 320px); width: min(22rem, calc(100vw - 2rem));
    }
    .st-key-map_controls_dock_closed .st-key-map_controls_body { display: none !important; }
    .st-key-map_controls_dock_closed button {
        min-height: 3.1rem; font-size: 1.05rem; font-weight: 650;
    }
    .st-key-map_controls_dock_open [data-testid="stVerticalBlock"],
    .st-key-map_controls_dock_closed [data-testid="stVerticalBlock"] { gap: .45rem !important; }
    .map-legend { display:flex; flex-wrap:wrap; gap:.35rem .75rem; padding:.5rem .25rem; font-size:.78rem; line-height:1.3; }
    .map-legend-item { display:inline-flex; align-items:center; gap:.35rem; white-space:nowrap; }
    .map-legend-swatch { width:1rem; height:.65rem; display:inline-block; border:1px solid rgba(15,23,42,.25); border-radius:2px; }
    .map-legend-line { width:1rem; height:0; display:inline-block; border-top:2px solid; }
    .map-legend-dot { width:.65rem; height:.65rem; display:inline-block; border-radius:50%; }
    .st-key-map_stage [data-testid="stVerticalBlock"] { gap: .45rem !important; }
    [data-testid="stSidebar"] > div:first-child { max-height: 100vh; overflow-y: auto; }
    [data-testid="stSidebarCollapsedControl"] button {
        width: auto !important; min-width: 10.5rem; padding: .4rem .75rem !important;
        display: flex; align-items: center; gap: .45rem;
        border: 1px solid rgba(100,116,139,.35); border-radius: .65rem;
        background: var(--background-color); box-shadow: 0 2px 8px rgba(15,23,42,.12);
    }
    [data-testid="stSidebarCollapsedControl"] button::after {
        content: "Explore Details"; font-size: .85rem; font-weight: 600; white-space: nowrap;
    }
    @media (max-width: 1050px) {
        section[data-testid="stMain"] { height: auto; overflow: visible; }
        [data-testid="stAppViewBlockContainer"] { height: auto; max-height: none; overflow: visible; }
        .st-key-map_stage, .st-key-right_results_panel { position: static; height: auto; max-height: none; overflow: visible; }
        .st-key-map_controls_dock_open, .st-key-map_controls_dock_closed {
            position: sticky; left: auto; bottom: .5rem; width: auto; max-height: 48vh;
            margin: .5rem; z-index: 1000;
        }
    }
    </style>""",
    unsafe_allow_html=True,
)

map_pdf_path = Path(__file__).parent / "gubat_tsunami_exposure_map.pdf"
map_preview_path = Path(__file__).parent / "gubat_tsunami_exposure_map_preview.png"
project_dir = Path(__file__).parent
_nominatim_rate_lock = threading.Lock()
_nominatim_last_request = 0.0

road_review_png = Path(__file__).parent / "output" / "daet_basud_road_review.png"
road_review_pdf = Path(__file__).parent / "output" / "daet_basud_road_review.pdf"
origin_access_review_csv = Path(__file__).parent / "data" / "origin_access_review.csv"
component_gap_review_csv = Path(__file__).parent / "data" / "daet_basud_component_gap_review.csv"
component_gap_review_geojson = Path(__file__).parent / "data" / "daet_basud_component_gap_review.geojson"

@st.cache_data(show_spinner=False)
def cached_tsunami_scenario_validation(base_dir: str, revision: tuple):
    return load_valid_tsunami_scenarios(base_dir)


@st.cache_data(show_spinner=False)
def cached_project_inputs(data_dir: str):
    return load_inputs(data_dir)


tsunami_scenarios, tsunami_scenario_issues = cached_tsunami_scenario_validation(
    str(project_dir), scenario_input_revision(project_dir)
)
tsunami_time_series_available = bool(tsunami_scenarios)
# Scenario loading and playback are separate increments. The clock/renderer
# will be enabled only after the frame loader and timeline engine exist.
tsunami_playback_engine_available = False

scenario_loading_placeholder = st.empty()
scenario_loading_placeholder.markdown(
    """
    <style>
    .scenario-loading-overlay { position: fixed; inset: 0; z-index: 1000000; display: flex;
      align-items: center; justify-content: center; background: rgba(15, 23, 42, .34); backdrop-filter: blur(2px); }
    .scenario-loading-card { width: min(460px, calc(100vw - 40px)); padding: 28px 32px; border-radius: 16px;
      background: white; color: #1f2937; box-shadow: 0 16px 50px rgba(15, 23, 42, .28); text-align: center; font-family: sans-serif; }
    .scenario-loading-wheel { width: 42px; height: 42px; margin: 0 auto 16px; border: 5px solid #e5e7eb;
      border-top-color: #c9364b; border-radius: 50%; animation: scenario-spin .8s linear infinite; }
    @keyframes scenario-spin { to { transform: rotate(360deg); } }
    .scenario-loading-title { font-size: 20px; font-weight: 650; margin-bottom: 8px; }
    .scenario-loading-copy { color: #667085; font-size: 14px; line-height: 1.5; }
    </style>
    <div class="scenario-loading-overlay"><div class="scenario-loading-card">
      <div class="scenario-loading-wheel"></div><div class="scenario-loading-title">Updating the scenario</div>
      <div class="scenario-loading-copy">Applying this step’s settings, replaying route queues, and comparing candidate roads. The first calculation can take longer while the road graph is prepared.</div>
    </div></div>
    """,
    unsafe_allow_html=True,
)

try:
    inputs = cached_project_inputs(str(Path(__file__).parent / "data"))
    origin_zones = pd.read_csv(Path(__file__).parent / "data" / "origin_zones.csv")
    gubat_zone = origin_zones.loc[origin_zones["zone_id"].astype(str) == "GUBAT"].iloc[0]
    gubat_population_total = int(gubat_zone["population_total"])
    population_reference = pd.read_csv(Path(__file__).parent / "data" / "population_by_barangay.csv")
    population_reference_totals = dict(zip(
        population_reference["area_id"].astype(str),
        population_reference["population_total"].astype(int),
    ))
    population_reference_labels = dict(zip(
        population_reference["area_id"].astype(str),
        population_reference["area_name"].astype(str),
    ))
    if population_reference_totals.get("GUBAT") != gubat_population_total:
        raise ValueError("The Gubat total in the population reference CSV does not match origin_zones.csv.")
    if "DAET_TOTAL" not in population_reference_totals:
        raise ValueError("The population reference CSV is missing the whole-Daet total.")
    origin_candidates = pd.read_csv(Path(__file__).parent / "data" / "origin_zone_candidates.csv")
    include_candidate = origin_candidates["include_in_gubat_origins"].astype(str).str.lower().isin({"true", "1", "yes"})
    origin_candidates = origin_candidates.loc[include_candidate].copy()
except Exception as exc:
    scenario_loading_placeholder.empty()
    st.error(f"Could not load the project data: {exc}")
    st.stop()

custom_origins = list(st.session_state.get("scenario_custom_origins", []))
origin_labels = {
    **dict(zip(origin_candidates["zone_id"].astype(str), origin_candidates["zone_name"].astype(str))),
    **{str(item["zone_id"]): str(item["zone_name"]) for item in custom_origins},
}
all_origin_ids = list(origin_labels)
origin_widget_key = "selected_origin_ids_widget"
if origin_widget_key not in st.session_state:
    st.session_state[origin_widget_key] = all_origin_ids.copy()
selected_origin_ids = [
    str(zone_id) for zone_id in st.session_state.get(origin_widget_key, [])
    if str(zone_id) in origin_labels
]
st.session_state.setdefault("committed_population_origin_ids", selected_origin_ids.copy())
scenario_people_limit_key = "scenario_people_limit"
population_reference_key = "population_reference_id"
population_reference_widget_key = "population_reference_widget"
# One-time migration repairs sessions that carried a stale run cap (for
# example, 1) while retaining the older 6,502-person origin allocations.
population_reference_migration_key = "population_reference_migration_v1"
if not st.session_state.get(population_reference_migration_key, False):
    st.session_state[population_reference_key] = "GUBAT"
    st.session_state[population_reference_widget_key] = "GUBAT"
    st.session_state[scenario_people_limit_key] = gubat_population_total
    st.session_state["scenario_people_limit_widget"] = gubat_population_total
    if selected_origin_ids:
        default_people, remainder = divmod(gubat_population_total, len(selected_origin_ids))
        for index, zone_id in enumerate(selected_origin_ids):
            people = default_people + (1 if index < remainder else 0)
            st.session_state[f"origin_people_cap_{zone_id}"] = people
            st.session_state[f"origin_people_cap_widget_{zone_id}"] = people
    st.session_state[population_reference_migration_key] = True
st.session_state.setdefault(population_reference_widget_key, st.session_state[population_reference_key])
population_reference_options = ["GUBAT"] + [
    str(area_id) for area_id in population_reference["area_id"].astype(str)
    if str(area_id) not in {"GUBAT", "DAET_TOTAL"}
] + ["DAET_TOTAL", "CUSTOM"]
if st.session_state[population_reference_widget_key] not in population_reference_options:
    st.session_state[population_reference_widget_key] = "GUBAT"
scenario_people_limit = max(1, min(
    200_000,
    int(st.session_state.setdefault(
        scenario_people_limit_key,
        st.session_state.get("scenario_people_limit_widget", gubat_population_total),
    )),
))
st.session_state["scenario_people_limit_widget"] = scenario_people_limit
MAX_SCENARIO_PEOPLE = max(200_000, max(population_reference_totals.values()))
origin_people_caps = {}
remaining_people = scenario_people_limit
if selected_origin_ids:
    default_cap, remainder = divmod(scenario_people_limit, len(selected_origin_ids))
    for index, zone_id in enumerate(selected_origin_ids):
        default_value = min(remaining_people, default_cap + (1 if index < remainder else 0))
        cap_key = f"origin_people_cap_{zone_id}"
        current_value = int(st.session_state.setdefault(cap_key, default_value))
        current_value = max(0, min(current_value, remaining_people))
        st.session_state[cap_key] = current_value
        origin_people_caps[zone_id] = current_value
        remaining_people -= current_value

small_party_share_pct = int(st.session_state.setdefault("small_party_share_pct", 15))
departure_window_min = int(st.session_state.setdefault("departure_window_min", 15))
random_seed = int(st.session_state.setdefault("random_seed", 2026))
speed_scale = float(st.session_state.setdefault("speed_scale", 1.0))
departure_delay = int(st.session_state.setdefault("departure_delay", 0))
planning_window = int(st.session_state.setdefault("planning_window", 20))
route_strategy = str(st.session_state.setdefault("route_strategy", "Fastest estimated route"))
spread_groups_across_routes = bool(st.session_state.setdefault("spread_groups_across_routes", True))
route_alternative_count = max(1, min(12, int(st.session_state.setdefault("route_alternative_count", 8))))
st.session_state["route_alternative_count"] = route_alternative_count
route_load_penalty_min = float(st.session_state.setdefault("route_load_penalty_min", 4.0))
ROAD_CAPACITY_CLASSES = {
    "major": {"label": "Main roads · OSM trunk / primary", "highways": {"trunk", "primary"}, "default_width_m": 2.0},
    "collector": {"label": "Collector roads · OSM secondary / tertiary", "highways": {"secondary", "tertiary", "primary_link", "secondary_link", "tertiary_link"}, "default_width_m": 1.5},
    "local": {"label": "Local streets · residential / unclassified / service", "highways": {"residential", "unclassified", "service", "living_street", "road"}, "default_width_m": 1.0},
    "path": {"label": "Paths · footway / path / track / steps", "highways": {"footway", "path", "pedestrian", "steps", "track", "bridleway"}, "default_width_m": 0.8},
}
road_capacity_flow_rate = float(st.session_state.setdefault("road_capacity_flow_rate", 23.0))
road_capacity_widths = {
    capacity_class: float(st.session_state.setdefault(
        f"road_capacity_width_{capacity_class}", details["default_width_m"]
    ))
    for capacity_class, details in ROAD_CAPACITY_CLASSES.items()
}
population_scale = float(st.session_state.setdefault("demo_population_scale", 1.0))
capacity_scale = float(st.session_state.setdefault("demo_capacity_scale", 1.0))
closed_edges = set(st.session_state.setdefault("demo_closed_edges", []))
st.session_state.setdefault("map_controls_open", True)
if not st.session_state.get("scenario_wizard_order_v2_applied", False):
    st.session_state["scenario_wizard_step"] = 1
    st.session_state["scenario_wizard_order_v2_applied"] = True
st.session_state.setdefault("scenario_wizard_step", 1)
st.session_state.setdefault("simulation_started", False)
if not st.session_state.get("map_extent_default_daet_applied", False):
    st.session_state["map_extent"] = "Daet"
    st.session_state["map_extent_default_daet_applied"] = True
st.session_state.setdefault("show_roads", True)
st.session_state.setdefault("show_hazard_v2", False)
st.session_state.setdefault("show_boundaries_v2", False)
st.session_state.setdefault("show_origins_v2", False)
st.session_state.setdefault("map_point_type", "Receiving pin")
st.session_state.setdefault("pick_destination_on_map", False)
st.session_state.setdefault("evacuation_movement_enabled_v2", True)

scenario_destination_ids = list(dict.fromkeys(
    str(node_id) for node_id in st.session_state.get("candidate_destination_node_ids", [])
))
origin_pin_shares = {}
for zone_id in selected_origin_ids:
    shares = {}
    for node_id in scenario_destination_ids:
        pin_key = f"origin_pin_share_{zone_id}_{node_id}"
        shares[node_id] = int(st.session_state.setdefault(pin_key, 0))
    origin_pin_shares[zone_id] = shares
for node_id in scenario_destination_ids:
    st.session_state.setdefault(f"receiving_capacity_{node_id}", 0)

scenario_signature = (
    tuple(selected_origin_ids), scenario_people_limit,
    tuple((zone_id, origin_people_caps.get(zone_id, 0)) for zone_id in selected_origin_ids),
    tuple(scenario_destination_ids),
    tuple((node_id, int(st.session_state.get(f"receiving_capacity_{node_id}", 0))) for node_id in scenario_destination_ids),
    tuple((zone_id, tuple(origin_pin_shares.get(zone_id, {}).items())) for zone_id in selected_origin_ids),
    small_party_share_pct, departure_window_min, random_seed, speed_scale, departure_delay,
    planning_window, route_strategy, spread_groups_across_routes, route_load_penalty_min,
    route_alternative_count, road_capacity_flow_rate, tuple(road_capacity_widths.items()),
    str(st.session_state.get("map_extent", "Daet")),
)
if st.session_state.get("simulation_run_signature") != scenario_signature:
    st.session_state["simulation_started"] = False
if st.session_state.pop("start_simulation_after_refresh", False):
    st.session_state["simulation_run_signature"] = scenario_signature
    st.session_state["simulation_started"] = True

result = run_simulation(
    inputs,
    population_scale=population_scale,
    speed_scale=speed_scale,
    capacity_scale=capacity_scale,
    departure_delay_min=departure_delay,
    planning_window_min=planning_window,
    closed_edges=closed_edges,
)

@st.cache_resource(show_spinner=False)
def load_interactive_map_data(base_dir: str, graph_revision: tuple[int, int]):
    """Share the read-only, parsed GIS layers between app reruns and sessions."""
    base = Path(base_dir)
    return {
        "hazard": read_gpkg_features(base / "data" / "gubat_tsunami_clip_fixed.gpkg"),
        "daet_hazard": read_gpkg_features(base / "data" / "daet_tsunami_inundation.gpkg"),
        "gubat_boundary": read_gpkg_features(base / "data" / "gubat_boundary_traced_fixed.gpkg"),
        "daet_boundary": read_gpkg_features(base / "data" / "daet_boundary.gpkg"),
        "regional_boundary": read_gpkg_features(base / "data" / "daet_basud_boundary.gpkg"),
        "road_nodes": pd.read_csv(base / "data" / "daet_basud_network_nodes.csv"),
        "road_edges": pd.read_csv(base / "data" / "daet_basud_network_edges.csv"),
    }


@st.cache_resource(show_spinner=False)
def load_routing_graphs(base_dir: str, graph_revision: tuple[int, int]):
    """Cache graph construction so control reruns reuse the parsed road network."""
    map_data = load_interactive_map_data(base_dir, graph_revision)
    road_nodes = map_data["road_nodes"]
    road_edges = map_data["road_edges"]
    forward_edges = road_edges.loc[road_edges["edge_id"].astype(str).str.endswith("_F")]
    candidate_graph = nx.Graph()
    candidate_graph.add_nodes_from(road_nodes["node_id"].astype(str))
    routing_graph = nx.Graph()
    routing_graph.add_nodes_from(road_nodes["node_id"].astype(str))
    node_road_names = {}

    denied = {"no", "private", "restricted", "customers", "delivery", "permit"}
    allowed = {"yes", "designated", "permissive", "official"}
    for edge in forward_edges.itertuples(index=False):
        length_m = max(float(edge.length_m), 0.0)
        free_flow_min = length_m / (1.15 * 60.0)
        highway_tag = str(edge.highway).strip().lower()
        access_tag = str(edge.access).strip().lower()
        foot_tag = str(edge.foot).strip().lower()
        road_name = str(edge.name).strip()
        node_road_names.setdefault(str(edge.from_node), set()).add(road_name)
        node_road_names.setdefault(str(edge.to_node), set()).add(road_name)
        candidate_graph.add_edge(
            str(edge.from_node), str(edge.to_node), length_m=length_m,
            free_flow_min=free_flow_min, highway=str(edge.highway), name=road_name,
        )
        if highway_tag in {"construction", "motorway", "motorway_link"} or foot_tag in denied | {"use_sidepath"}:
            continue
        if foot_tag not in allowed and access_tag in denied:
            continue
        routing_graph.add_edge(
            str(edge.from_node), str(edge.to_node), length_m=length_m,
            free_flow_min=free_flow_min, highway=highway_tag, name=str(edge.name),
            osm_id=str(edge.osm_id),
        )

    component_for_node = {}
    component_size_for_node = {}
    for component_index, component in enumerate(nx.connected_components(candidate_graph)):
        component_size = len(component)
        for node_id in component:
            component_for_node[node_id] = component_index
            component_size_for_node[node_id] = component_size

    route_component_for_node = {}
    route_component_size = {}
    route_component_nodes = {}
    for component_index, component in enumerate(nx.connected_components(routing_graph), start=1):
        members = set(component)
        route_component_nodes[component_index] = members
        for node_id in members:
            route_component_for_node[node_id] = component_index
            route_component_size[node_id] = len(members)

    road_node_lookup = road_nodes.assign(
        node_id=lambda frame: frame["node_id"].astype(str)
    ).set_index("node_id")
    return (
        routing_graph, component_for_node, component_size_for_node,
        route_component_for_node, route_component_size, route_component_nodes,
        node_road_names, road_node_lookup,
    )


def compute_destination_path_options(
    routing_graph, origins, destination_node_ids, route_component_for_node,
    route_strategy, spread_groups_across_routes, hazard_edge_exposure, exposure_priority,
    speed_scale, route_alternative_count,
):
    """Calculate a small set of candidate paths per origin and receiving pin."""
    destination_path_options = {}
    for origin in origins:
        origin_node_id = str(origin["road_node_id"])
        origin_component = route_component_for_node.get(origin_node_id)
        options = []
        for destination_node_id in destination_node_ids:
            if origin_component is None or route_component_for_node.get(destination_node_id) != origin_component:
                continue
            if route_strategy == "Avoid mapped inundation first":
                path_weight = lambda start, end, attributes: (
                    hazard_edge_exposure.get(frozenset((start, end)), 0.0) * exposure_priority
                    + float(attributes.get("free_flow_min", 0.0)) / float(speed_scale)
                )
            else:
                path_weight = "free_flow_min"
            max_alternatives = max(1, int(route_alternative_count)) if spread_groups_across_routes else 1
            try:
                candidate_paths = nx.shortest_simple_paths(
                    routing_graph, origin_node_id, destination_node_id, weight=path_weight
                )
                for path_index, path_nodes in enumerate(candidate_paths):
                    if path_index >= max_alternatives:
                        break
                    path_length = sum(
                        float(routing_graph[a][b].get("length_m", 0.0))
                        for a, b in zip(path_nodes, path_nodes[1:])
                    )
                    path_time = sum(
                        float(routing_graph[a][b].get("free_flow_min", 0.0))
                        for a, b in zip(path_nodes, path_nodes[1:])
                    ) / float(speed_scale)
                    path_exposure_m = sum(
                        hazard_edge_exposure.get(frozenset((a, b)), 0.0)
                        for a, b in zip(path_nodes, path_nodes[1:])
                    ) if hazard_edge_exposure else None
                    options.append((path_time, path_length, destination_node_id, path_nodes, path_exposure_m))
            except nx.NetworkXNoPath:
                continue
        destination_path_options[str(origin["zone_id"])] = options
    return destination_path_options


def polygon_parts(geometry):
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return geometry["coordinates"]
    return []


def point_in_ring(lon, lat, ring):
    """Ray-casting point-in-ring check for the local EPSG:4326 hazard overlay."""
    inside = False
    if not ring:
        return False
    x1, y1 = ring[-1][0], ring[-1][1]
    for point in ring:
        x2, y2 = point[0], point[1]
        crosses = (y1 > lat) != (y2 > lat)
        if crosses:
            crossing_lon = (x2 - x1) * (lat - y1) / (y2 - y1) + x1
            if lon < crossing_lon:
                inside = not inside
        x1, y1 = x2, y2
    return inside


def point_in_polygon(lon, lat, rings):
    """Return whether a point lies in a polygon, excluding its interior holes."""
    if not rings or not point_in_ring(lon, lat, rings[0]):
        return False
    return not any(point_in_ring(lon, lat, hole) for hole in rings[1:])


def route_hazard_overlap(route_nodes, routing_graph, node_lookup, hazard_features, sample_spacing_m=5.0):
    """Estimate route length within the static maximum-inundation polygons by sampling."""
    hazard_polygons = []
    for feature in hazard_features:
        depth_class = str(feature.get("properties", {}).get("Inun_depth", "Unclassified"))
        for rings in polygon_parts(feature["geometry"]):
            if not rings or not rings[0]:
                continue
            outer = rings[0]
            bounds = (
                min(point[0] for point in outer), min(point[1] for point in outer),
                max(point[0] for point in outer), max(point[1] for point in outer),
            )
            hazard_polygons.append((depth_class, rings, bounds))

    distance_by_class = {}
    for start_node, end_node in zip(route_nodes, route_nodes[1:]):
        start = node_lookup.loc[start_node]
        end = node_lookup.loc[end_node]
        lon1, lat1 = float(start["lon"]), float(start["lat"])
        lon2, lat2 = float(end["lon"]), float(end["lat"])
        edge_length_m = float(routing_graph[start_node][end_node].get("length_m", 0.0))
        if edge_length_m <= 0:
            continue
        edge_bounds = (min(lon1, lon2), min(lat1, lat2), max(lon1, lon2), max(lat1, lat2))
        candidates = [
            polygon for polygon in hazard_polygons
            if polygon[2][0] <= edge_bounds[2] and polygon[2][2] >= edge_bounds[0]
            and polygon[2][1] <= edge_bounds[3] and polygon[2][3] >= edge_bounds[1]
        ]
        if not candidates:
            continue
        samples = max(1, math.ceil(edge_length_m / sample_spacing_m))
        counts = {}
        for index in range(samples + 1):
            fraction = index / samples
            lon = lon1 + (lon2 - lon1) * fraction
            lat = lat1 + (lat2 - lat1) * fraction
            classes_here = {
                depth_class for depth_class, rings, bounds in candidates
                if bounds[0] <= lon <= bounds[2] and bounds[1] <= lat <= bounds[3]
                and point_in_polygon(lon, lat, rings)
            }
            for depth_class in classes_here:
                counts[depth_class] = counts.get(depth_class, 0) + 1
        for depth_class, count in counts.items():
            distance_by_class[depth_class] = distance_by_class.get(depth_class, 0.0) + edge_length_m * count / (samples + 1)
    return distance_by_class


def prepare_hazard_edge_costs(routing_graph, node_lookup, hazard_features):
    """Estimate how much of each graph edge lies in any mapped inundation polygon.

    Three evenly spaced samples per edge are used for path selection. This is a
    static screening heuristic; the route report separately computes a finer
    sampled depth-class overlap for the chosen paths.
    """
    hazard_polygons = []
    for feature in hazard_features:
        for rings in polygon_parts(feature["geometry"]):
            if not rings or not rings[0]:
                continue
            outer = rings[0]
            bounds = (
                min(point[0] for point in outer), min(point[1] for point in outer),
                max(point[0] for point in outer), max(point[1] for point in outer),
            )
            hazard_polygons.append((rings, bounds))

    exposure_by_edge = {}
    for start_node, end_node, attributes in routing_graph.edges(data=True):
        start = node_lookup.loc[start_node]
        end = node_lookup.loc[end_node]
        lon1, lat1 = float(start["lon"]), float(start["lat"])
        lon2, lat2 = float(end["lon"]), float(end["lat"])
        edge_length_m = float(attributes.get("length_m", 0.0))
        if edge_length_m <= 0:
            exposure_by_edge[frozenset((start_node, end_node))] = 0.0
            continue
        edge_bounds = (min(lon1, lon2), min(lat1, lat2), max(lon1, lon2), max(lat1, lat2))
        candidates = [
            (rings, bounds) for rings, bounds in hazard_polygons
            if bounds[0] <= edge_bounds[2] and bounds[2] >= edge_bounds[0]
            and bounds[1] <= edge_bounds[3] and bounds[3] >= edge_bounds[1]
        ]
        exposed_samples = 0
        if candidates:
            for fraction in (0.25, 0.5, 0.75):
                lon = lon1 + (lon2 - lon1) * fraction
                lat = lat1 + (lat2 - lat1) * fraction
                if any(
                    bounds[0] <= lon <= bounds[2] and bounds[1] <= lat <= bounds[3]
                    and point_in_polygon(lon, lat, rings)
                    for rings, bounds in candidates
                ):
                    exposed_samples += 1
        exposure_by_edge[frozenset((start_node, end_node))] = edge_length_m * exposed_samples / 3.0
    return exposure_by_edge


def closest_nodes_between_components(source_component, destination_components, component_nodes, node_lookup):
    """Find the closest mapped-node pair across disconnected routing components for review only."""
    source_nodes = component_nodes.get(source_component, set())
    target_nodes = set().union(*(component_nodes.get(component, set()) for component in destination_components))
    if not source_nodes or not target_nodes:
        return None
    latitude_reference = float(node_lookup.loc[list(source_nodes | target_nodes), "lat"].mean())
    lon_scale = 111_320.0 * math.cos(math.radians(latitude_reference))
    lat_scale = 111_320.0
    source_ids = list(source_nodes)
    target_ids = list(target_nodes)
    source_xy = np.array([
        [float(node_lookup.loc[node_id, "lon"]) * lon_scale,
         float(node_lookup.loc[node_id, "lat"]) * lat_scale]
        for node_id in source_ids
    ])
    target_xy = np.array([
        [float(node_lookup.loc[node_id, "lon"]) * lon_scale,
         float(node_lookup.loc[node_id, "lat"]) * lat_scale]
        for node_id in target_ids
    ])
    best = None
    for offset in range(0, len(source_ids), 128):
        chunk = source_xy[offset:offset + 128]
        squared_distances = (
            (chunk[:, None, 0] - target_xy[None, :, 0]) ** 2
            + (chunk[:, None, 1] - target_xy[None, :, 1]) ** 2
        )
        flat_index = int(np.argmin(squared_distances))
        row_index, target_index = np.unravel_index(flat_index, squared_distances.shape)
        distance = math.sqrt(float(squared_distances[row_index, target_index]))
        if best is None or distance < best["gap_m"]:
            best = {
                "gap_m": distance,
                "source_node": source_ids[offset + int(row_index)],
                "target_node": target_ids[int(target_index)],
            }
    return best


def add_polygon_layer(
    fig, features, fill_color, line_color, name, show_legend=False,
    fill_opacity=0.35, visible=True,
):
    first = True
    trace_indices = []
    for feature in features:
        for polygon in polygon_parts(feature["geometry"]):
            if not polygon:
                continue
            ring = polygon[0]
            trace_indices.append(len(fig.data))
            fig.add_trace(go.Scattermapbox(
                lon=[point[0] for point in ring],
                lat=[point[1] for point in ring],
                mode="lines",
                fill="toself",
                fillcolor=fill_color,
                opacity=fill_opacity,
                line={"color": line_color, "width": 1.5},
                name=name,
                legendgroup=name,
                showlegend=show_legend and first,
                visible=visible,
                hoverinfo="skip",
            ))
            first = False
    return trace_indices


def add_evacuation_movement_animation(
    fig, group_routes, node_lookup, graph, destination_node_ids, speed_mps
):
    """Animate anonymous groups along assigned candidate road-graph paths."""
    if not group_routes or speed_mps <= 0:
        return 0

    # Moving groups use a dedicated high-visibility palette with a white halo,
    # separate from the destination-colored route lines underneath them.
    colors = ["#FDE047"]
    pin_index_by_node = {str(node_id): index for index, node_id in enumerate(destination_node_ids)}
    trace_indices_by_pin = {}
    for pin_index, node_id in enumerate(destination_node_ids):
        trace_indices_by_pin[str(node_id)] = [len(fig.data), len(fig.data) + 1]
        fig.add_trace(go.Scattermapbox(
            lon=[], lat=[], mode="markers",
            marker={"size": [], "color": "#ffffff", "opacity": 1.0},
            customdata=[],
            name="Moving-group halo",
            showlegend=False,
            hoverinfo="skip",
        ))
        fig.add_trace(go.Scattermapbox(
            lon=[], lat=[], mode="markers",
            marker={"size": [], "color": colors[0], "opacity": 1.0},
            customdata=[],
            name=f"Moving evacuee groups · Pin {pin_index + 1}",
            hovertemplate=(
                "%{customdata[0]}<br>Synthetic group size: %{customdata[1]} people<br>"
                "Moving to Pin %{customdata[2]}"
                "<extra></extra>"
            ),
        ))

    prepared = []
    path_cache = {}
    for group in group_routes:
        node_ids = [str(node_id) for node_id in group["nodes"]]
        if len(node_ids) < 2 or str(group["destination_node_id"]) not in trace_indices_by_pin:
            continue
        path_key = (str(group["destination_node_id"]), tuple(node_ids))
        if path_key not in path_cache:
            coordinates = [
                (float(node_lookup.loc[node_id, "lon"]), float(node_lookup.loc[node_id, "lat"]))
                for node_id in node_ids
            ]
            cumulative_m = [0.0]
            for left, right in zip(node_ids, node_ids[1:]):
                cumulative_m.append(
                    cumulative_m[-1] + float(graph[left][right].get("length_m", 0.0))
                )
            path_cache[path_key] = (
                node_ids, coordinates, np.asarray(cumulative_m, dtype=float)
            )
        shared_node_ids, coordinates, cumulative_m = path_cache[path_key]
        route_length_m = cumulative_m[-1]
        if route_length_m <= 0:
            continue
        travel_min = route_length_m / speed_mps / 60.0
        prepared.append({
            **group,
            # Many synthetic groups share an origin-to-pin path. Keep one
            # immutable node/coordinate sequence per unique path instead of
            # duplicating thousands of node IDs for every group.
            "node_ids": shared_node_ids,
            "coordinates": coordinates,
            "cumulative_m": cumulative_m,
            "route_length_m": route_length_m,
            "travel_min": travel_min,
        })

    if not prepared:
        return 0

    end_min = max(float(group["departure_min"]) + group["travel_min"] for group in prepared)
    frame_count = min(24, max(8, math.ceil(end_min / 0.5)))
    step_min = end_min / frame_count if end_min > 0 else 1.0
    times = [index * step_min for index in range(frame_count + 1)]
    frame_names = [f"evacuation-{index:03d}" for index in range(len(times))]
    moving_trace_indices = [trace_index for node_id in destination_node_ids for trace_index in trace_indices_by_pin[str(node_id)]]
    frames = []

    for frame_index, minute in enumerate(times):
        pin_positions = {str(node_id): {"lon": [], "lat": [], "sizes": [], "customdata": []}
                         for node_id in destination_node_ids}
        for group in prepared:
            elapsed = minute - float(group["departure_min"])
            if elapsed < 0 or elapsed >= group["travel_min"]:
                continue
            distance_m = min(elapsed * speed_mps * 60.0, group["route_length_m"])
            cumulative = group["cumulative_m"]
            segment = int(np.searchsorted(cumulative, distance_m, side="right") - 1)
            segment = max(0, min(segment, len(cumulative) - 2))
            segment_length = cumulative[segment + 1] - cumulative[segment]
            fraction = (distance_m - cumulative[segment]) / segment_length if segment_length else 0.0
            start_lon, start_lat = group["coordinates"][segment]
            finish_lon, finish_lat = group["coordinates"][segment + 1]
            lon = start_lon + (finish_lon - start_lon) * fraction
            lat = start_lat + (finish_lat - start_lat) * fraction
            destination = str(group["destination_node_id"])
            slot = pin_positions[destination]
            slot["lon"].append(lon)
            slot["lat"].append(lat)
            slot["sizes"].append(min(24, 12 + 1.5 * math.sqrt(int(group["group_size"]))))
            slot["customdata"].append([
                str(group["origin"]), int(group["group_size"]), pin_index_by_node[destination] + 1,
            ])
        frame_data = []
        for node_id in destination_node_ids:
            slot = pin_positions[str(node_id)]
            frame_data.extend((
                go.Scattermapbox(
                    lon=slot["lon"], lat=slot["lat"],
                    marker={"size": [size + 10 for size in slot["sizes"]], "color": "#ffffff"},
                    customdata=slot["customdata"],
                ),
                go.Scattermapbox(
                    lon=slot["lon"], lat=slot["lat"],
                    marker={"size": slot["sizes"], "color": colors[0]},
                    customdata=slot["customdata"],
                ),
            ))
        frames.append(go.Frame(
            name=frame_names[frame_index], data=frame_data, traces=moving_trace_indices,
        ))

    fig.frames += tuple(frames)
    fig.update_layout(
        height=550,
        margin={"l": 0, "r": 0, "t": 0, "b": 10},
        mapbox={**fig.layout.mapbox.to_plotly_json(), "domain": {"x": [0, 1], "y": [0.23, 1]}},
        updatemenus=[{
            "type": "buttons", "direction": "left", "showactive": False,
            "x": 0.01, "y": 0.02, "xanchor": "left", "yanchor": "bottom",
            "pad": {"r": 8, "t": 0},
            "buttons": [
                {"label": "▶ Play movement", "method": "animate",
                 "args": [frame_names, {"frame": {"duration": 450, "redraw": True},
                                          "transition": {"duration": 0}, "fromcurrent": True,
                                          "mode": "immediate"}]},
                {"label": "Ⅱ Pause", "method": "animate",
                 "args": [[None], {"frame": {"duration": 0, "redraw": False},
                                     "mode": "immediate", "transition": {"duration": 0}}]},
                {"label": "↺ Restart", "method": "animate",
                 "args": [[frame_names[0]], {"frame": {"duration": 0, "redraw": True},
                                               "mode": "immediate", "transition": {"duration": 0}}]},
            ],
        }],
        sliders=[{
            "active": 0, "x": 0.28, "y": 0.045, "len": 0.70,
            "currentvalue": {"prefix": "Evacuation minute ", "visible": True},
            "steps": [
                {"label": f"{minute:.1f}", "method": "animate",
                 "args": [[frame_name], {"frame": {"duration": 0, "redraw": True},
                                            "mode": "immediate", "transition": {"duration": 0}}]}
                for minute, frame_name in zip(times, frame_names)
            ],
        }],
    )
    return len(prepared)


def add_boundary_layer(fig, features, color, name):
    first = True
    for feature in features:
        geometry = feature["geometry"]
        for polygon in polygon_parts(geometry):
            for ring in polygon:
                fig.add_trace(go.Scattermapbox(
                    lon=[point[0] for point in ring],
                    lat=[point[1] for point in ring],
                    mode="lines",
                    line={"color": color, "width": 2.5},
                    name=name,
                    showlegend=first,
                    hoverinfo="skip",
                ))
                first = False


def road_bbox_for_extent(extent):
    return {
        "Gubat": (122.957, 14.104, 122.991, 14.133),
        "Daet": (122.887, 14.065, 123.005, 14.155),
        "Daet–Basud": (122.887, 13.918, 123.058, 14.148),
    }[extent]


def add_road_layer(fig, road_edges, road_nodes, bounds):
    min_lon, min_lat, max_lon, max_lat = bounds
    nodes = {
        str(row.node_id): (float(row.lon), float(row.lat))
        for row in road_nodes.itertuples(index=False)
    }
    edges = road_edges.loc[road_edges["edge_id"].astype(str).str.endswith("_F")]
    edges = edges.loc[edges["highway"].isin([
        "primary", "secondary", "tertiary", "trunk", "residential", "unclassified",
        "service", "track", "path", "footway", "construction", "trunk_link",
    ])]
    colors = {
        "primary": "#c2410c", "secondary": "#ea580c", "tertiary": "#f59e0b",
        "trunk": "#9f1239", "residential": "#2563eb", "unclassified": "#64748b",
        "service": "#94a3b8", "track": "#65a30d", "path": "#16a34a",
        "footway": "#0d9488", "construction": "#dc2626", "trunk_link": "#be123c",
    }
    widths = {
        "trunk": 3.2, "primary": 2.8, "secondary": 2.3, "tertiary": 1.9,
        "residential": 1.5, "unclassified": 1.4, "service": 1.2,
        "footway": 1.4, "path": 1.4, "track": 1.3, "construction": 1.8, "trunk_link": 2.0,
    }
    for highway, group in edges.groupby("highway", sort=False):
        lons, lats = [], []
        for row in group.itertuples(index=False):
            a = nodes.get(str(row.from_node))
            b = nodes.get(str(row.to_node))
            if not a or not b:
                continue
            if max(a[0], b[0]) < min_lon or min(a[0], b[0]) > max_lon or max(a[1], b[1]) < min_lat or min(a[1], b[1]) > max_lat:
                continue
            lons.extend((a[0], b[0], None))
            lats.extend((a[1], b[1], None))
        if lons:
            fig.add_trace(go.Scattermapbox(
                lon=lons, lat=lats, mode="lines",
                line={"color": colors.get(highway, "#64748b"), "width": widths.get(highway, 1.4)},
                name=f"Road · {highway}", hoverinfo="skip",
            ))


def geometry_coordinate_pairs(value):
    """Yield coordinate pairs from a GeoJSON geometry coordinate tree."""
    if isinstance(value, (list, tuple)):
        if len(value) >= 2 and isinstance(value[0], (int, float)) and isinstance(value[1], (int, float)):
            yield float(value[0]), float(value[1])
        else:
            for child in value:
                yield from geometry_coordinate_pairs(child)


def nearest_road_node_for_pin(lon, lat, road_nodes):
    """Snap a building/place pin to a graph node for route calculation only."""
    lat_scale = 111_320.0
    lon_scale = 111_320.0 * math.cos(math.radians(float(lat)))
    dx = (road_nodes["lon"].astype(float) - float(lon)) * lon_scale
    dy = (road_nodes["lat"].astype(float) - float(lat)) * lat_scale
    distances = np.hypot(dx, dy)
    nearest_index = distances.idxmin()
    row = road_nodes.loc[nearest_index]
    node_id = row.get("node_id", nearest_index)
    return str(node_id), float(distances.loc[nearest_index])


def clear_map_search_selection():
    st.session_state["map_search_selected"] = None
    st.session_state.pop("map_search_related_query", None)
    st.session_state.pop("map_search_related_area", None)
    st.session_state.pop("map_search_lookup_error", None)


def apply_population_reference():
    """Set the run cap from a CBMS preset and distribute it across active origins."""
    selected_id = str(st.session_state.get(population_reference_widget_key, "GUBAT"))
    if selected_id == "CUSTOM":
        st.session_state[population_reference_key] = "CUSTOM"
        return
    total = int(population_reference_totals.get(selected_id, gubat_population_total))
    st.session_state[population_reference_key] = selected_id
    st.session_state[scenario_people_limit_key] = total
    st.session_state["scenario_people_limit_widget"] = total
    active_origins = [
        str(zone_id) for zone_id in st.session_state.get(origin_widget_key, [])
        if str(zone_id) in origin_labels
    ]
    if active_origins:
        base_count, remainder = divmod(total, len(active_origins))
        for index, zone_id in enumerate(active_origins):
            people = base_count + (1 if index < remainder else 0)
            st.session_state[f"origin_people_cap_{zone_id}"] = people
            st.session_state[f"origin_people_cap_widget_{zone_id}"] = people


def persist_scenario_people_limit():
    """Persist a manually edited run cap and mark the population preset as custom."""
    total = int(st.session_state.get("scenario_people_limit_widget", gubat_population_total))
    st.session_state[scenario_people_limit_key] = total
    selected_id = str(st.session_state.get(population_reference_widget_key, "GUBAT"))
    if selected_id != "CUSTOM" and total != population_reference_totals.get(selected_id):
        st.session_state[population_reference_key] = "CUSTOM"
        st.session_state[population_reference_widget_key] = "CUSTOM"


def commit_people_step(next_step):
    """Commit people/origin form values only when the user leaves this step."""
    previous_origins = list(st.session_state.get("committed_population_origin_ids", []))
    st.session_state[origin_widget_key] = list(st.session_state.get(origin_widget_key, []))
    selected_reference = str(st.session_state.get(population_reference_widget_key, "GUBAT"))
    origins_changed = st.session_state[origin_widget_key] != previous_origins
    if selected_reference == "CUSTOM":
        st.session_state[population_reference_key] = "CUSTOM"
    elif origins_changed or selected_reference != str(st.session_state.get(population_reference_key, "GUBAT")):
        apply_population_reference()
    else:
        st.session_state[population_reference_key] = selected_reference
    st.session_state["committed_population_origin_ids"] = list(st.session_state[origin_widget_key])
    persist_scenario_people_limit()
    for zone_id in st.session_state[origin_widget_key]:
        widget_key = f"origin_people_cap_widget_{zone_id}"
        value_key = f"origin_people_cap_{zone_id}"
        if widget_key in st.session_state:
            st.session_state[value_key] = int(st.session_state[widget_key])
    for widget_key, value_key in (
        ("small_party_share_pct_widget", "small_party_share_pct"),
        ("departure_window_min_widget", "departure_window_min"),
        ("random_seed_widget", "random_seed"),
    ):
        if widget_key in st.session_state:
            st.session_state[value_key] = st.session_state[widget_key]
    if int(next_step) == 3 and not st.session_state[origin_widget_key]:
        st.session_state["scenario_wizard_step"] = 2
        st.session_state["wizard_validation_message"] = "Select at least one origin area before continuing."
    else:
        st.session_state["scenario_wizard_step"] = int(next_step)
        st.session_state.pop("wizard_validation_message", None)


def commit_allocation_step(next_step):
    """Commit pin capacities and origin shares on the allocation step action."""
    for node_id in scenario_destination_ids:
        widget_key = f"receiving_capacity_widget_{node_id}"
        if widget_key in st.session_state:
            st.session_state[f"receiving_capacity_{node_id}"] = int(st.session_state[widget_key])
    for zone_id in st.session_state.get(origin_widget_key, []):
        for node_id in scenario_destination_ids:
            share_key = f"origin_pin_share_{zone_id}_{node_id}"
            mode_key = f"{share_key}_mode"
            mode = str(st.session_state.get(mode_key, "0%"))
            if mode == "Custom…":
                custom_key = f"{share_key}_widget"
                share = int(st.session_state.get(custom_key, st.session_state.get(share_key, 0)))
            else:
                share = int(mode.removesuffix("%"))
            st.session_state[share_key] = max(0, min(100, share))
    share_totals = [
        sum(int(st.session_state.get(f"origin_pin_share_{zone_id}_{node_id}", 0)) for node_id in scenario_destination_ids)
        for zone_id in st.session_state.get(origin_widget_key, [])
    ]
    if int(next_step) == 4 and (
        not st.session_state.get(origin_widget_key)
        or not scenario_destination_ids
        or not any(share_totals)
        or any(total > 100 for total in share_totals)
    ):
        st.session_state["scenario_wizard_step"] = 3
        st.session_state["wizard_validation_message"] = "Set at least one positive origin-to-pin share, keep each origin at 100% or below, and confirm the pins before continuing."
    else:
        st.session_state["scenario_wizard_step"] = int(next_step)
        st.session_state.pop("wizard_validation_message", None)


def commit_run_settings(next_step, start_simulation=False):
    """Commit movement and road-capacity settings when the run step is submitted."""
    route_widget_values = (
        ("route_strategy_widget", "route_strategy"),
        ("speed_scale_widget", "speed_scale"),
        ("departure_delay_widget", "departure_delay"),
        ("planning_window_widget", "planning_window"),
        ("spread_groups_across_routes_widget", "spread_groups_across_routes"),
        ("route_alternative_count_widget", "route_alternative_count"),
        ("route_load_penalty_min_widget", "route_load_penalty_min"),
        ("road_capacity_flow_rate_widget", "road_capacity_flow_rate"),
        *((f"road_capacity_width_{capacity_class}_widget", f"road_capacity_width_{capacity_class}")
          for capacity_class in ROAD_CAPACITY_CLASSES),
        ("evacuation_movement_enabled_v2_widget", "evacuation_movement_enabled_v2"),
    )
    for widget_key, value_key in route_widget_values:
        if widget_key in st.session_state:
            st.session_state[value_key] = st.session_state[widget_key]
    st.session_state["scenario_wizard_step"] = int(next_step)
    if start_simulation:
        st.session_state["start_simulation_after_refresh"] = True
        st.session_state["evacuation_movement_enabled_v2"] = True
        st.session_state["evacuation_movement_enabled_v2_widget"] = True


def apply_map_search_selection():
    selected_label = st.session_state.get("map_search_selected")
    selected = next((item for item in map_search_catalog if item["label"] == selected_label), None)
    if selected:
        lon, lat = selected["lon"], selected["lat"]
        if 122.957 <= lon <= 122.991 and 14.104 <= lat <= 14.133:
            st.session_state["map_extent"] = "Gubat"
        elif 122.887 <= lon <= 123.005 and 14.065 <= lat <= 14.155:
            st.session_state["map_extent"] = "Daet"
        else:
            st.session_state["map_extent"] = "Daet–Basud"


@st.cache_data(ttl=24 * 60 * 60, show_spinner=False)
def search_locality_with_nominatim(query: str):
    """Resolve one explicitly submitted locality query, then cache its result for a day."""
    global _nominatim_last_request
    clean_query = " ".join(str(query).split())
    if len(clean_query) < 3:
        return []
    base_url = os.environ.get("NOMINATIM_BASE_URL", "https://nominatim.openstreetmap.org").rstrip("/")
    params = urlencode({
        "q": f"{clean_query}, Daet, Camarines Norte, Philippines",
        "format": "jsonv2",
        "limit": 1,
        "countrycodes": "ph",
        "addressdetails": 1,
        "viewbox": "122.80,14.25,123.15,13.85",
        "bounded": 1,
    })
    request = Request(
        f"{base_url}/search?{params}",
        headers={
            "User-Agent": "TsunamiEvacuationScenarioExplorer/1.0 (locality search)",
            "Accept": "application/json",
        },
    )
    with _nominatim_rate_lock:
        delay = 1.0 - (time.monotonic() - _nominatim_last_request)
        if delay > 0:
            time.sleep(delay)
        try:
            with urlopen(request, timeout=6) as response:
                results = json.loads(response.read().decode("utf-8"))
        except (OSError, URLError, ValueError, TimeoutError):
            return []
        finally:
            _nominatim_last_request = time.monotonic()
    if not results:
        return []
    place = results[0]
    return [{
        "name": str(place.get("name") or place.get("display_name") or clean_query),
        "display_name": str(place.get("display_name") or clean_query),
        "lat": float(place["lat"]),
        "lon": float(place["lon"]),
    }]


def lookup_map_search_area():
    """Resolve a locality from a button callback before the search widget rerenders."""
    query = str(st.session_state.get("map_search_query", "")).strip()
    locality_results = search_locality_with_nominatim(query)
    if locality_results:
        st.session_state["map_search_related_query"] = query.casefold()
        st.session_state["map_search_related_area"] = locality_results[0]
        st.session_state["map_search_selected"] = None
        st.session_state.pop("map_search_lookup_error", None)
    else:
        st.session_state["map_search_lookup_error"] = (
            "That area could not be located in the project area. Try a longer name or select a point manually."
        )


@st.cache_resource(show_spinner=False)
def load_map_search_catalog(base_dir: str, graph_revision: tuple[int, int], _map_data):
    """Build local name search entries from the packaged OSM project layers."""
    base = Path(base_dir)
    nodes = _map_data["road_nodes"].assign(
        node_id=lambda frame: frame["node_id"].astype(str)
    ).set_index("node_id")
    edges = _map_data["road_edges"]
    forward_edges = edges.loc[edges["edge_id"].astype(str).str.endswith("_F")]
    entries = []

    for _, road in forward_edges.iterrows():
        name = str(road.get("name", "")).strip()
        if not name or name.lower() == "nan":
            name = str(road.get("ref", "")).strip()
        if name and name.lower() != "nan":
            entries.append((name, str(road.get("highway", "road")), str(road["from_node"]), str(road["to_node"])))

    road_search_rows = {}
    for name, road_type, from_node, to_node in entries:
        key = (name, road_type)
        road_search_rows.setdefault(key, set()).update((from_node, to_node))
    catalog = []
    for (name, road_type), node_ids in road_search_rows.items():
        valid_nodes = [node_id for node_id in node_ids if node_id in nodes.index]
        if not valid_nodes:
            continue
        subset = nodes.loc[valid_nodes]
        representative_lat = float(subset["lat"].mean())
        representative_lon = float(subset["lon"].mean())
        representative_road_node, representative_offset_m = nearest_road_node_for_pin(
            representative_lon, representative_lat, subset
        )
        catalog.append({
            "label": f"Road · {name} ({road_type})",
            "search_text": f"{name} {road_type} road street",
            "kind": "Road",
            "name": name,
            "lat": representative_lat,
            "lon": representative_lon,
            "road_node_id": representative_road_node,
            "snap_distance_m": representative_offset_m,
        })

    for feature in read_gpkg_features(base / "data" / "raw" / "osm_daet_buildings.gpkg"):
        properties = feature["properties"]
        name = next((str(properties.get(field, "")).strip() for field in
                     ("name", "name:en", "official_name", "short_name", "addr:housename", "brand")
                     if properties.get(field) and str(properties.get(field)).strip().lower() != "nan"), "")
        if not name:
            continue
        coordinates = list(geometry_coordinate_pairs(feature["geometry"].get("coordinates", [])))
        if not coordinates:
            continue
        min_lon = min(point[0] for point in coordinates)
        max_lon = max(point[0] for point in coordinates)
        min_lat = min(point[1] for point in coordinates)
        max_lat = max(point[1] for point in coordinates)
        category = next((str(properties.get(field, "")).strip() for field in
                         ("amenity", "shop", "office", "building", "tourism")
                         if properties.get(field) and str(properties.get(field)).strip().lower() != "nan"), "building")
        catalog.append({
            "label": f"Building/place · {name} ({category})",
            "search_text": f"{name} {category} building place",
            "kind": "Building/place",
            "name": name,
            "lat": (min_lat + max_lat) / 2,
            "lon": (min_lon + max_lon) / 2,
        })

    candidates = pd.read_csv(base / "data" / "origin_zone_candidates.csv")
    for row in candidates.itertuples(index=False):
        catalog.append({
            "label": f"Named area · {row.zone_name}",
            "search_text": f"{row.zone_name} {row.map_label} {row.locality_type}",
            "kind": "Named area",
            "name": str(row.zone_name),
            "lat": float(row.latitude),
            "lon": float(row.longitude),
        })
    catalog.sort(key=lambda item: (item["kind"], item["name"].casefold(), item["label"]))
    label_counts = {}
    for item in catalog:
        base_label = item["label"]
        label_counts[base_label] = label_counts.get(base_label, 0) + 1
        if label_counts[base_label] > 1:
            item["label"] = f"{base_label} · result {label_counts[base_label]}"
    return catalog


def remember_map_point_selection():
    """Save a clicked graph node as a staged origin anchor or receiving pin."""
    event = st.session_state.get("scenario_geographic_map", {})
    selection = event.get("selection", {}) if hasattr(event, "get") else {}
    points = selection.get("points", []) if hasattr(selection, "get") else []
    for point in points:
        custom = point.get("customdata")
        if isinstance(custom, (list, tuple)) and len(custom) >= 2:
            if custom[0] == "CANDIDATE_DESTINATION_NODE":
                st.session_state["candidate_destination_node_id"] = str(custom[1])
                st.session_state.pop("candidate_destination_pin_detail", None)
                st.session_state["pick_destination_on_map"] = False
                return
            if custom[0] == "CANDIDATE_ORIGIN_NODE":
                st.session_state["pending_origin_node_id"] = str(custom[1])
                st.session_state["pick_destination_on_map"] = False
                return


try:
    graph_paths = (
        Path(project_dir) / "data" / "daet_basud_network_nodes.csv",
        Path(project_dir) / "data" / "daet_basud_network_edges.csv",
    )
    graph_revision = tuple(path.stat().st_mtime_ns for path in graph_paths)
    map_data = load_interactive_map_data(str(project_dir), graph_revision)
    (
        routing_graph, component_for_node, component_size_for_node,
        route_component_for_node, route_component_size, route_component_nodes,
        node_road_names, road_node_lookup,
    ) = load_routing_graphs(str(project_dir), graph_revision)
    active_extent = st.session_state.get("map_extent", "Daet")
    active_hazard_features = (
        map_data["hazard"] if active_extent == "Gubat" else map_data["daet_hazard"]
    )
    map_search_catalog = load_map_search_catalog(str(project_dir), graph_revision, map_data)
    zone_anchors = scenario_generation.load_named_zone_anchors(
        Path(project_dir) / "data" / "origin_zone_candidates.csv",
        map_data["gubat_boundary"],
    )
    access_candidates = pd.read_csv(Path(project_dir) / "data" / "origin_access_candidates.csv")
    # Keep the QGIS-reviewed road-node candidates as the explicit graph entry
    # points for aggregate scenario groups. These are not confirmed entrances.
    access_columns = ["zone_id", "candidate_node_id", "candidate_lon", "candidate_lat", "distance_m", "status"]
    access_for_zones = access_candidates[access_columns].rename(columns={
        "candidate_node_id": "road_node_id",
        "candidate_lon": "road_lon",
        "candidate_lat": "road_lat",
        "distance_m": "anchor_to_road_m",
        "status": "road_access_status",
    })
    access_for_zones["candidate_road_name"] = access_for_zones["road_node_id"].map(
        lambda node_id: "; ".join(sorted(
            name for name in node_road_names.get(str(node_id), set()) if name and name.lower() != "nan"
        )) or "Unnamed OSM road/path"
    )
    zone_anchors = zone_anchors.merge(access_for_zones, on="zone_id", how="left", validate="one_to_one")
    if zone_anchors["road_node_id"].isna().any():
        missing_access = zone_anchors.loc[zone_anchors["road_node_id"].isna(), "zone_name"].tolist()
        raise ValueError(f"No candidate road-node connection is recorded for: {missing_access}")
    custom_anchor_rows = []
    for custom_origin in custom_origins:
        custom_node_id = str(custom_origin["road_node_id"])
        if custom_node_id not in road_node_lookup.index:
            continue
        selected_node = road_node_lookup.loc[custom_node_id]
        row = zone_anchors.iloc[0].to_dict()
        row.update({
            "zone_id": str(custom_origin["zone_id"]),
            "zone_name": str(custom_origin["zone_name"]),
            "map_label": str(custom_origin.get("map_label", custom_origin["zone_name"])),
            "locality_type": "user-defined aggregate origin",
            "lon": float(selected_node["lon"]),
            "lat": float(selected_node["lat"]),
            "road_node_id": custom_node_id,
            "road_lon": float(selected_node["lon"]),
            "road_lat": float(selected_node["lat"]),
            "anchor_to_road_m": 0.0,
            "candidate_road_name": "; ".join(sorted(
                name for name in node_road_names.get(custom_node_id, set()) if name and name.lower() != "nan"
            )) or "Unnamed OSM road/path",
            "road_access_status": "USER_SELECTED_REPRESENTATIVE_NODE_NOT_FIELD_VERIFIED",
            "notes": "User-defined aggregate scenario origin placed at an existing road graph node; not a household point or official zone boundary.",
        })
        custom_anchor_rows.append(row)
    if custom_anchor_rows:
        zone_anchors = pd.concat([zone_anchors, pd.DataFrame(custom_anchor_rows)], ignore_index=True)
    # Candidate and pedestrian graphs plus their connectivity indexes are
    # cached by source data revision and walking speed.
    candidate_zone_component = {
        str(row.road_node_id): (component_for_node.get(str(row.road_node_id)), component_size_for_node.get(str(row.road_node_id), 0))
        for row in zone_anchors.itertuples(index=False)
    }
    zone_component_ids = {
        str(row.zone_id): candidate_zone_component[str(row.road_node_id)][0]
        for row in zone_anchors.itertuples(index=False)
    }
    selected_zone_anchors = zone_anchors.loc[zone_anchors["zone_id"].astype(str).isin(selected_origin_ids)].copy()
    groups_by_area = []
    for area_index, origin in enumerate(selected_zone_anchors.to_dict("records")):
        people_cap = int(origin_people_caps.get(str(origin["zone_id"]), 0))
        if people_cap <= 0:
            continue
        area_groups = scenario_generation.generate_synthetic_groups(
            total_people=people_cap,
            small_party_share=small_party_share_pct / 100.0,
            departure_window_min=departure_window_min,
            seed=int(random_seed) + area_index * 10_007,
        )
        area_groups["group_id"] = [f"{origin['zone_id']}-{group_id}" for group_id in area_groups["group_id"]]
        area_groups["zone_id"] = str(origin["zone_id"])
        area_groups["zone"] = str(origin["zone_name"])
        groups_by_area.append(area_groups)
    if groups_by_area:
        synthetic_groups = pd.concat(groups_by_area, ignore_index=True).sort_values(
            ["departure_min", "group_id"], ignore_index=True
        )
    else:
        synthetic_groups = pd.DataFrame(columns=[
            "group_id", "group_size", "departure_min", "party_type", "zone_id", "zone",
        ])
        synthetic_groups["group_size"] = pd.to_numeric(synthetic_groups["group_size"], errors="coerce").astype(int)
    zone_people = synthetic_groups.groupby("zone_id", as_index=False).agg(
        groups=("group_id", "count"), people=("group_size", "sum")
    )
    zone_summary = zone_anchors.merge(zone_people, on="zone_id", how="left").fillna({"groups": 0, "people": 0})
    zone_summary["groups"] = zone_summary["groups"].astype(int)
    zone_summary["people"] = zone_summary["people"].astype(int)
    scenario_people_total = max(int(synthetic_groups["group_size"].sum()), 1)
    zone_summary["simulated_share_pct"] = (zone_summary["people"] / scenario_people_total * 100).round(1)
    zone_access = zone_anchors.set_index("zone_id")
    synthetic_groups["road_node_id"] = synthetic_groups["zone_id"].map(zone_access["road_node_id"])
    zone_summary["graph_component_vertices"] = zone_summary["road_node_id"].map(
        lambda node_id: component_size_for_node.get(str(node_id), 0)
    )
    zone_summary["shares_candidate_component_with"] = zone_summary.apply(
        lambda row: ", ".join(
            str(other.zone_name) for other in zone_anchors.itertuples(index=False)
            if str(other.zone_id) != str(row.zone_id)
            and zone_component_ids[str(other.zone_id)] == zone_component_ids[str(row.zone_id)]
        ) or "No other included origin candidate",
        axis=1,
    )
except Exception as exc:
    scenario_loading_placeholder.empty()
    st.error(f"Could not prepare the synthetic origin zones: {exc}")
    st.stop()

map_node_lookup = road_node_lookup
destination_node_ids = list(dict.fromkeys(
    str(node_id) for node_id in st.session_state.get("candidate_destination_node_ids", [])
    if str(node_id) in map_node_lookup.index
))
destination_pin_colors = ["#9B4DFF", "#FF4F00", "#00B8F0", "#FF1744", "#00C853", "#FFD600"]
destination_capacity_remaining = {
    node_id: int(st.session_state.get(f"receiving_capacity_{node_id}", 0))
    for node_id in destination_node_ids
}
hazard_edge_exposure = {}
if route_strategy == "Avoid mapped inundation first":
    exposure_cache_key = f"hazard_edge_exposure::{active_extent}::{graph_revision}"
    if exposure_cache_key not in st.session_state:
        with st.spinner("Scoring road segments against the static inundation map…"):
            st.session_state[exposure_cache_key] = prepare_hazard_edge_costs(
                routing_graph, map_node_lookup, active_hazard_features
            )
    hazard_edge_exposure = st.session_state[exposure_cache_key]
# This bound makes the weighted shortest-path cost lexicographic: one extra
# estimated exposure meter outweighs any possible simple-path time difference.
exposure_priority = sum(
    float(attributes.get("free_flow_min", 0.0)) / float(speed_scale)
    for _, _, attributes in routing_graph.edges(data=True)
) + 1.0
active_path_origins = zone_summary.loc[zone_summary["people"] > 0].to_dict("records")
path_options_signature = (
    graph_revision,
    active_extent if route_strategy == "Avoid mapped inundation first" else None,
    route_strategy, float(speed_scale), bool(spread_groups_across_routes),
    int(route_alternative_count),
    tuple((str(origin["zone_id"]), str(origin["road_node_id"])) for origin in active_path_origins),
    tuple(destination_node_ids),
)
cached_path_options = st.session_state.get("destination_path_options_cache")
if cached_path_options and cached_path_options[0] == path_options_signature:
    destination_path_options = cached_path_options[1]
else:
    with st.spinner("Finding candidate routes between origins and receiving pins…"):
        destination_path_options = compute_destination_path_options(
            routing_graph, active_path_origins, destination_node_ids,
            route_component_for_node, route_strategy, spread_groups_across_routes,
            hazard_edge_exposure, exposure_priority, float(speed_scale), route_alternative_count,
        )
    st.session_state["destination_path_options_cache"] = (
        path_options_signature, destination_path_options
    )

route_assignments = []
group_route_assignments = []
assigned_people_by_road_edge = {}
assigned_groups_by_road_edge = {}
road_edge_next_service_minute = {}
road_edge_queue_max_min = {}
road_edge_capacity_people_per_min = {}
unassigned_by_origin = {}
route_summary = {}
origin_assignment_totals = {}
origin_assignment_by_pin = {}

def assumed_edge_capacity_people_per_min(start_node, end_node):
    """Return scenario capacity from an editable effective-width assumption."""
    edge = routing_graph[start_node][end_node]
    highway = str(edge.get("highway", "")).strip().lower()
    capacity_class = next(
        (key for key, details in ROAD_CAPACITY_CLASSES.items() if highway in details["highways"]),
        "local",
    )
    effective_width_m = float(road_capacity_widths[capacity_class])
    return max(effective_width_m * road_capacity_flow_rate, 0.1)


def estimate_group_path_timing(path_nodes, group_size, departure_minute, *, reserve=False):
    """Queue groups FIFO at shared road-segment capacity, then add walk time."""
    current_minute = float(departure_minute)
    total_queue_min = 0.0
    edge_updates = []
    for start_node, end_node in zip(path_nodes, path_nodes[1:]):
        edge_key = frozenset((start_node, end_node))
        capacity = assumed_edge_capacity_people_per_min(start_node, end_node)
        service_start = max(current_minute, road_edge_next_service_minute.get(edge_key, current_minute))
        queue_min = max(service_start - current_minute, 0.0)
        service_min = float(group_size) / capacity
        edge = routing_graph[start_node][end_node]
        walk_min = float(edge.get("length_m", 0.0)) / (1.15 * 60.0 * float(speed_scale))
        service_end = service_start + service_min
        current_minute = service_end + walk_min
        total_queue_min += queue_min
        edge_updates.append((edge_key, service_end, queue_min, capacity))
    if reserve:
        for edge_key, service_end, queue_min, capacity in edge_updates:
            road_edge_next_service_minute[edge_key] = service_end
            road_edge_queue_max_min[edge_key] = max(road_edge_queue_max_min.get(edge_key, 0.0), queue_min)
            road_edge_capacity_people_per_min[edge_key] = capacity
    return max(current_minute - float(departure_minute), 0.0), total_queue_min


for group in synthetic_groups.sort_values(["departure_min", "group_id"]).to_dict("records"):
    zone_id = str(group["zone_id"])
    options = destination_path_options.get(zone_id, [])
    shares = origin_pin_shares.get(zone_id, {})
    share_total = sum(int(share) for share in shares.values())
    reachable_destination_ids = {item[2] for item in options}
    unreachable_share_pct = sum(
        int(shares.get(destination_id, 0))
        for destination_id in destination_node_ids
        if int(shares.get(destination_id, 0)) > 0 and destination_id not in reachable_destination_ids
    )
    origin_total = int(zone_summary.loc[zone_summary["zone_id"].astype(str) == zone_id, "people"].iloc[0])
    origin_assignment_totals.setdefault(zone_id, 0)
    origin_assignment_by_pin.setdefault(zone_id, {})
    unassigned_by_origin.setdefault(zone_id, {"network": 0, "capacity": 0, "allocation": 0, "invalid": 0, "groups": 0})
    group_size = int(group["group_size"])
    if share_total > 100:
        unassigned_by_origin[zone_id]["invalid"] += group_size
        unassigned_by_origin[zone_id]["groups"] += 1
        continue
    target_total = int(round(origin_total * share_total / 100.0))
    if share_total <= 0 or origin_assignment_totals[zone_id] >= target_total:
        unassigned_by_origin[zone_id]["allocation"] += group_size
        unassigned_by_origin[zone_id]["groups"] += 1
        continue
    configured_options = [item for item in options if int(shares.get(item[2], 0)) > 0]
    if not configured_options:
        unassigned_by_origin[zone_id]["network"] += group_size
        unassigned_by_origin[zone_id]["groups"] += 1
        continue
    if origin_assignment_totals[zone_id] + group_size > target_total:
        unassigned_by_origin[zone_id]["allocation"] += group_size
        unassigned_by_origin[zone_id]["groups"] += 1
        continue
    fitting_options = [
        item for item in configured_options
        if destination_capacity_remaining.get(item[2], 0) >= group_size
        and origin_assignment_by_pin[zone_id].get(item[2], 0) < origin_total * int(shares[item[2]]) / 100.0
    ]
    if not fitting_options:
        capacity_fits = [item for item in configured_options if destination_capacity_remaining.get(item[2], 0) >= group_size]
        reason = "network" if capacity_fits and unreachable_share_pct > 0 else "allocation" if capacity_fits else "capacity"
        unassigned_by_origin[zone_id][reason] += group_size
        unassigned_by_origin[zone_id]["groups"] += 1
        continue
    group_departure_min = float(group["departure_min"]) + float(departure_delay)

    def route_choice_score(item):
        path_time, _, _, path_nodes, path_exposure_m = item
        edge_keys = [frozenset((start, end)) for start, end in zip(path_nodes, path_nodes[1:])]
        average_prior_people = (
            sum(assigned_people_by_road_edge.get(edge_key, 0) for edge_key in edge_keys) / len(edge_keys)
            if edge_keys else 0
        )
        capacity_travel_min, capacity_queue_min = estimate_group_path_timing(
            path_nodes, group_size, group_departure_min
        )
        route_spread_score = (
            route_load_penalty_min * average_prior_people / 100.0
            if spread_groups_across_routes else 0.0
        )
        hazard_score = -float(path_exposure_m or 0.0) if route_strategy == "Avoid mapped inundation first" else 0.0
        return (
            origin_total * int(shares[item[2]]) / 100.0 - origin_assignment_by_pin[zone_id].get(item[2], 0),
            hazard_score,
            -(capacity_travel_min + route_spread_score),
            -capacity_queue_min,
            -path_time,
        )

    path_time, path_length, destination_node_id, path_nodes, path_exposure_m = max(
        fitting_options,
        key=route_choice_score,
    )
    destination_capacity_remaining[destination_node_id] -= group_size
    origin_assignment_totals[zone_id] += group_size
    origin_assignment_by_pin[zone_id][destination_node_id] = origin_assignment_by_pin[zone_id].get(destination_node_id, 0) + group_size
    for start, end in zip(path_nodes, path_nodes[1:]):
        road_edge_key = frozenset((start, end))
        assigned_people_by_road_edge[road_edge_key] = assigned_people_by_road_edge.get(road_edge_key, 0) + group_size
        assigned_groups_by_road_edge[road_edge_key] = assigned_groups_by_road_edge.get(road_edge_key, 0) + 1
    group_travel_min, group_queue_min = estimate_group_path_timing(
        path_nodes, group_size, group_departure_min, reserve=True
    )
    group_route_assignments.append({
        "group_id": str(group["group_id"]),
        "zone_id": zone_id,
        "origin": str(group["zone"]),
        "group_size": group_size,
        "departure_min": group_departure_min,
        "travel_min": group_travel_min,
        "queue_min": group_queue_min,
        "arrival_min": group_departure_min + group_travel_min,
        "destination_node_id": destination_node_id,
        "nodes": path_nodes,
        "mapped_exposure_m": path_exposure_m,
    })
    assignment_key = (zone_id, destination_node_id, tuple(path_nodes))
    route_summary.setdefault(assignment_key, {
        "zone_id": zone_id,
        "origin": str(group["zone"]),
        "destination_node_id": destination_node_id,
        "nodes": path_nodes,
        "time_min": path_time,
        "queue_min": group_queue_min,
        "length_m": path_length,
        "mapped_exposure_m": path_exposure_m,
        "people": 0,
        "groups": 0,
    })
    route_summary[assignment_key]["people"] += group_size
    route_summary[assignment_key]["groups"] += 1
    route_summary[assignment_key]["time_min"] = max(route_summary[assignment_key]["time_min"], group_travel_min)
    route_summary[assignment_key]["queue_min"] = max(route_summary[assignment_key]["queue_min"], group_queue_min)

for assignment in route_summary.values():
    path_nodes = assignment["nodes"]
    assignment["hazard_overlap_m_by_class"] = route_hazard_overlap(
        path_nodes, routing_graph, map_node_lookup, active_hazard_features
    )
    if assignment["mapped_exposure_m"] is None:
        assignment["mapped_exposure_m"] = sum(assignment["hazard_overlap_m_by_class"].values())
    assignment["named_roads"] = list(dict.fromkeys(
        str(routing_graph[a][b].get("name", "")).strip()
        for a, b in zip(path_nodes, path_nodes[1:])
        if str(routing_graph[a][b].get("name", "")).strip()
        and str(routing_graph[a][b].get("name", "")).strip().lower() != "nan"
    ))
    route_assignments.append(assignment)


def simulate_counterfactual_route(zone_id, destination_node_id, alternate_nodes):
    """Re-run assigned groups with one origin-to-pin flow forced onto a candidate path."""
    edge_next_service = {}
    target_arrivals = []
    target_max_queue = 0.0
    target_people = 0
    target_groups = 0
    for group in sorted(group_route_assignments, key=lambda row: (row["departure_min"], row["group_id"])):
        is_target = (
            str(group["zone_id"]) == str(zone_id)
            and str(group["destination_node_id"]) == str(destination_node_id)
        )
        path_nodes = alternate_nodes if is_target else group["nodes"]
        current_minute = float(group["departure_min"])
        group_queue = 0.0
        for start_node, end_node in zip(path_nodes, path_nodes[1:]):
            edge_key = frozenset((start_node, end_node))
            capacity = assumed_edge_capacity_people_per_min(start_node, end_node)
            service_start = max(current_minute, edge_next_service.get(edge_key, current_minute))
            queue_min = max(service_start - current_minute, 0.0)
            service_min = int(group["group_size"]) / capacity
            edge = routing_graph[start_node][end_node]
            walk_min = float(edge.get("length_m", 0.0)) / (1.15 * 60.0 * float(speed_scale))
            service_end = service_start + service_min
            current_minute = service_end + walk_min
            group_queue += queue_min
            edge_next_service[edge_key] = service_end
        if is_target:
            target_people += int(group["group_size"])
            target_groups += 1
            target_arrivals.append(current_minute)
            target_max_queue = max(target_max_queue, group_queue)
    return {
        "people": target_people,
        "groups": target_groups,
        "last_arrival_min": max(target_arrivals, default=None),
        "max_queue_min": target_max_queue,
    }


route_comparison_cache_key = (scenario_signature, graph_revision, int(route_alternative_count))
cached_route_comparison = st.session_state.get("alternate_route_comparison_cache")
if cached_route_comparison and cached_route_comparison[0] == route_comparison_cache_key:
    route_comparison_rows = cached_route_comparison[1]
else:
    route_comparison_rows = []
    selected_flow_by_path = {}
    for assignment in route_assignments:
        selected_key = (
            str(assignment["zone_id"]), str(assignment["destination_node_id"]), tuple(assignment["nodes"])
        )
        selected_flow_by_path[selected_key] = {
            "people": int(assignment["people"]), "groups": int(assignment["groups"])
        }
    assigned_pairs = sorted({
        (str(group["zone_id"]), str(group["destination_node_id"]))
        for group in group_route_assignments
    })
    for zone_id, destination_node_id in assigned_pairs:
        candidates = [
            option for option in destination_path_options.get(zone_id, [])
            if str(option[2]) == destination_node_id
        ][:max(1, int(route_alternative_count))]
        pair_rows = []
        current_pair_last_arrival = max(
            (
                float(group["arrival_min"])
                for group in group_route_assignments
                if str(group["zone_id"]) == zone_id
                and str(group["destination_node_id"]) == destination_node_id
            ),
            default=None,
        )
        for candidate_index, option in enumerate(candidates, start=1):
            free_flow_min, length_m, _, nodes, _ = option
            estimate = simulate_counterfactual_route(zone_id, destination_node_id, nodes)
            route_key = (zone_id, destination_node_id, tuple(nodes))
            selected_flow = selected_flow_by_path.get(route_key, {"people": 0, "groups": 0})
            road_names = list(dict.fromkeys(
                str(routing_graph[a][b].get("name", "")).strip()
                for a, b in zip(nodes, nodes[1:])
                if str(routing_graph[a][b].get("name", "")).strip()
                and str(routing_graph[a][b].get("name", "")).strip().lower() != "nan"
            ))
            pair_rows.append({
                "Origin area": next((str(group["origin"]) for group in group_route_assignments if str(group["zone_id"]) == zone_id), zone_id),
                "Pin": destination_node_ids.index(destination_node_id) + 1,
                "Candidate route": candidate_index,
                "Roads on candidate": "; ".join(road_names[:5]) or "Unnamed mapped roads/paths",
                "Length (km)": round(float(length_m) / 1000, 2),
                "Free-flow time (min)": round(float(free_flow_min), 1),
                "Projected last arrival (min)": round(float(estimate["last_arrival_min"]), 1) if estimate["last_arrival_min"] is not None else None,
                "Difference vs current plan (min)": (
                    round(float(estimate["last_arrival_min"]) - current_pair_last_arrival, 1)
                    if estimate["last_arrival_min"] is not None and current_pair_last_arrival is not None else None
                ),
                "Maximum modeled queue (min)": round(float(estimate["max_queue_min"]), 1),
                "Currently assigned people": int(selected_flow["people"]),
                "Currently assigned groups": int(selected_flow["groups"]),
                "Path nodes": tuple(nodes),
            })
        fastest_estimate = min(
            (row["Projected last arrival (min)"] for row in pair_rows if row["Projected last arrival (min)"] is not None),
            default=None,
        )
        for row in pair_rows:
            row["Difference vs fastest (min)"] = (
                round(float(row["Projected last arrival (min)"]) - float(fastest_estimate), 1)
                if fastest_estimate is not None and row["Projected last arrival (min)"] is not None else None
            )
            row["Currently used"] = "Yes" if row["Currently assigned groups"] else "No"
            route_comparison_rows.append(row)
    st.session_state["alternate_route_comparison_cache"] = (
        route_comparison_cache_key, route_comparison_rows
    )

road_usage_by_way = {}
for edge_key, people_on_segment in assigned_people_by_road_edge.items():
    start_node, end_node = tuple(edge_key)
    attributes = routing_graph[start_node][end_node]
    osm_way_id = str(attributes.get("osm_id", "unknown"))
    row = road_usage_by_way.setdefault(osm_way_id, {
        "OSM way ID": osm_way_id,
        "Road name": str(attributes.get("name", "")).strip() or "Unnamed road/path",
        "OSM road type": str(attributes.get("highway", "unknown")),
        "Mapped length (km)": 0.0,
        "Mapped segments": 0,
        "Assumed capacity (people/min)": road_edge_capacity_people_per_min.get(edge_key, 0.0),
        "Maximum modeled queue (min)": 0.0,
        "People assigned through busiest segment (full run)": 0,
        "Groups using busiest segment (full run)": 0,
    })
    row["Assumed capacity (people/min)"] = min(
        float(row["Assumed capacity (people/min)"]),
        road_edge_capacity_people_per_min.get(edge_key, float(row["Assumed capacity (people/min)"])),
    )
    row["Maximum modeled queue (min)"] = max(
        float(row["Maximum modeled queue (min)" ]), road_edge_queue_max_min.get(edge_key, 0.0)
    )
    row["Mapped length (km)"] += float(attributes.get("length_m", 0.0)) / 1000.0
    row["Mapped segments"] += 1
    row["People assigned through busiest segment (full run)"] = max(
        int(row["People assigned through busiest segment (full run)"]), int(people_on_segment)
    )
    row["Groups using busiest segment (full run)"] = max(
        int(row["Groups using busiest segment (full run)"]),
        int(assigned_groups_by_road_edge.get(edge_key, 0)),
    )
road_usage_rows = sorted(
    road_usage_by_way.values(),
    key=lambda row: row["People assigned through busiest segment (full run)"],
    reverse=True,
)

unrouted_origins = []
active_origin_lookup = zone_summary.set_index("zone_id")
for zone_id, counts in unassigned_by_origin.items():
    if counts["network"] + counts["capacity"] + counts["allocation"] + counts["invalid"] == 0:
        continue
    origin = active_origin_lookup.loc[zone_id]
    origin_node_id = str(origin["road_node_id"])
    origin_component = route_component_for_node.get(origin_node_id)
    target_components = {
        route_component_for_node.get(destination_id)
        for destination_id in destination_node_ids
        if int(origin_pin_shares.get(zone_id, {}).get(destination_id, 0)) > 0
        and route_component_for_node.get(destination_id) is not None
        and route_component_for_node.get(destination_id) != origin_component
    }
    gap = closest_nodes_between_components(
        origin_component, target_components, route_component_nodes, map_node_lookup
    ) if counts["network"] and origin_component is not None and target_components else None
    reason_parts = []
    if counts["network"]:
        reason_parts.append("No connected selected pin for the configured shares")
    if counts["capacity"]:
        reason_parts.append("Pin headcount limit reached")
    if counts["allocation"]:
        reason_parts.append("No share allocated or configured share already reached")
    if counts["invalid"]:
        reason_parts.append("Origin-to-pin percentages exceed 100%")
    unrouted_origins.append({
        "Origin area": origin["zone_name"],
        "People not assigned": counts["network"] + counts["capacity"] + counts["allocation"] + counts["invalid"],
        "Groups not assigned": counts["groups"],
        "Reason": "; ".join(reason_parts),
        "No connected pin": counts["network"],
        "Pin capacity reached": counts["capacity"],
        "Share target reached": counts["allocation"],
        "Invalid shares": counts["invalid"],
        "Origin component": origin_component if origin_component is not None else "Missing",
        "Component nodes": route_component_size.get(origin_node_id, 0),
        "Closest unconnected node gap (m)": round(gap["gap_m"], 1) if gap else None,
        "Gap endpoint node IDs": f"{gap['source_node']} ↔ {gap['target_node']}" if gap else "",
    })

destination_capacity_summary = [
    {
        "Candidate pin": index + 1,
        "Road node": node_id,
        "Planned demand": round(sum(
            int(origin_people_caps.get(zone_id, 0))
            * int(origin_pin_shares.get(zone_id, {}).get(node_id, 0)) / 100.0
            for zone_id in selected_origin_ids
        )),
        "Capacity entered": int(st.session_state.get(f"receiving_capacity_{node_id}", 0)),
        "Planned shortfall": max(
            0,
            math.ceil(sum(
                int(origin_people_caps.get(zone_id, 0))
                * int(origin_pin_shares.get(zone_id, {}).get(node_id, 0)) / 100.0
                for zone_id in selected_origin_ids
            ) - int(st.session_state.get(f"receiving_capacity_{node_id}", 0))),
        ),
        "People assigned": int(st.session_state.get(f"receiving_capacity_{node_id}", 0)) - destination_capacity_remaining[node_id],
        "Capacity remaining": destination_capacity_remaining[node_id],
        "Capacity used (%)": round(
            (int(st.session_state.get(f"receiving_capacity_{node_id}", 0)) - destination_capacity_remaining[node_id])
            / max(int(st.session_state.get(f"receiving_capacity_{node_id}", 0)), 1) * 100,
            1,
        ),
    }
    for index, node_id in enumerate(destination_node_ids)
]

pin_pair_routes = []
for left_index, left_node_id in enumerate(destination_node_ids):
    for right_index in range(left_index + 1, len(destination_node_ids)):
        right_node_id = destination_node_ids[right_index]
        connected = (
            left_node_id in routing_graph
            and right_node_id in routing_graph
            and nx.has_path(routing_graph, left_node_id, right_node_id)
        )
        if connected:
            pair_nodes = nx.shortest_path(
                routing_graph, left_node_id, right_node_id, weight="free_flow_min"
            )
            pair_length_m = sum(
                float(routing_graph[a][b].get("length_m", 0.0))
                for a, b in zip(pair_nodes, pair_nodes[1:])
            )
            pair_time_min = sum(
                float(routing_graph[a][b].get("free_flow_min", 0.0))
                for a, b in zip(pair_nodes, pair_nodes[1:])
            ) / float(speed_scale)
        else:
            pair_nodes = []
            pair_length_m = None
            pair_time_min = None
        pin_pair_routes.append({
            "Pin pair": f"Pin {left_index + 1} ↔ Pin {right_index + 1}",
            "Filtered graph connection": "Connected" if connected else "Not connected",
            "Road path (km)": round(pair_length_m / 1000, 2) if pair_length_m is not None else None,
            "Modeled walk time (min)": round(pair_time_min, 1) if pair_time_min is not None else None,
            "nodes": pair_nodes,
        })

# Make origin-to-pin reachability visible before users interpret allocation
# totals. A high pin share can remain unassigned when its road node is in a
# different filtered graph component from the origin's representative node.
origin_pin_connectivity_rows = []
component_gap_cache = {}
for origin in zone_summary.loc[zone_summary["people"] > 0].to_dict("records"):
    zone_id = str(origin["zone_id"])
    origin_node_id = str(origin["road_node_id"])
    origin_component = route_component_for_node.get(origin_node_id)
    options_by_destination = {
        item[2]: item for item in destination_path_options.get(zone_id, [])
    }
    for pin_index, destination_node_id in enumerate(destination_node_ids, start=1):
        destination_component = route_component_for_node.get(destination_node_id)
        configured_share = int(origin_pin_shares.get(zone_id, {}).get(destination_node_id, 0))
        path = options_by_destination.get(destination_node_id)
        row = {
            "Origin area": str(origin["zone_name"]),
            "Candidate pin": pin_index,
            "Planned share (%)": configured_share,
            "Connectivity": "Connected in filtered graph" if path else "Not connected in filtered graph",
            "Origin component": origin_component if origin_component is not None else "Missing",
            "Pin component": destination_component if destination_component is not None else "Missing",
            "Shortest path (km)": round(path[1] / 1000, 2) if path else None,
            "Modeled walk time (min)": round(path[0], 1) if path else None,
            "Closest graph-node gap (m)": None,
            "Closest origin-side node ID": None,
            "Closest origin-side node": None,
            "Origin-side mapped road(s)": None,
            "Closest pin-side node ID": None,
            "Closest pin-side node": None,
            "Pin-side mapped road(s)": None,
        }
        if origin_component is not None and destination_component is not None and origin_component != destination_component:
            component_pair = (origin_component, destination_component)
            if component_pair not in component_gap_cache:
                component_gap_cache[component_pair] = closest_nodes_between_components(
                    origin_component, {destination_component}, route_component_nodes, map_node_lookup
                )
            gap = component_gap_cache[component_pair]
            row["Closest graph-node gap (m)"] = round(gap["gap_m"], 1) if gap else None
            if gap:
                origin_gap_node = str(gap["source_node"])
                pin_gap_node = str(gap["target_node"])
                origin_gap_location = map_node_lookup.loc[origin_gap_node]
                pin_gap_location = map_node_lookup.loc[pin_gap_node]
                row["Closest origin-side node ID"] = origin_gap_node
                row["Closest origin-side node"] = (
                    f"{float(origin_gap_location['lat']):.5f}, {float(origin_gap_location['lon']):.5f}"
                )
                row["Origin-side mapped road(s)"] = "; ".join(sorted(node_road_names.get(origin_gap_node, set()))) or "Unnamed mapped road/path"
                row["Closest pin-side node ID"] = pin_gap_node
                row["Closest pin-side node"] = (
                    f"{float(pin_gap_location['lat']):.5f}, {float(pin_gap_location['lon']):.5f}"
                )
                row["Pin-side mapped road(s)"] = "; ".join(sorted(node_road_names.get(pin_gap_node, set()))) or "Unnamed mapped road/path"
        origin_pin_connectivity_rows.append(row)

departure_counts = (
    synthetic_groups.assign(departure_minute=synthetic_groups["departure_min"].astype(int))
    .groupby("departure_minute", as_index=False)["group_size"].sum()
    .rename(columns={"group_size": "people_departing"})
)
departure_counts = departure_counts.set_index("departure_minute").reindex(
    range(departure_window_min + 1), fill_value=0
).rename_axis("departure_minute").reset_index()

simulation_setup_issues = []
active_scenario_origins = [
    str(zone_id) for zone_id in selected_origin_ids
    if int(origin_people_caps.get(zone_id, 0)) > 0
]
if not active_scenario_origins:
    simulation_setup_issues.append("set a positive evacuee amount for at least one origin")
if not any(
    int(st.session_state.get(f"receiving_capacity_{node_id}", 0)) > 0
    for node_id in destination_node_ids
):
    simulation_setup_issues.append("add a receiving pin with positive scenario capacity")
active_share_totals = [
    sum(int(value) for value in origin_pin_shares.get(zone_id, {}).values())
    for zone_id in active_scenario_origins
]
if not active_share_totals or not any(total > 0 for total in active_share_totals):
    simulation_setup_issues.append("assign a positive origin share to at least one pin")
if any(total > 100 for total in active_share_totals):
    simulation_setup_issues.append("keep each origin's configured pin shares at or below 100%")
if not route_assignments:
    simulation_setup_issues.append("ensure at least one group has a connected route to a pin")

map_col, results_col = st.columns([3.55, 1.25], gap="small")
with map_col:
    with st.container(height=760, key="map_stage"):
        st.markdown("### Tsunami Evacuation Scenario Explorer")
        st.caption("Build and run a scenario from the fixed Map controls dock. Use its Next buttons to move through each setup step.")
        st.session_state.setdefault("map_search_query", "")
        st.session_state.setdefault("map_search_selected", None)
        st.session_state.setdefault("map_extent", "Daet")
        st.session_state.setdefault("show_roads", True)
        st.session_state.setdefault("show_hazard_v2", False)
        st.session_state.setdefault("show_boundaries_v2", False)
        st.session_state.setdefault("show_origins_v2", False)
        st.session_state.setdefault("map_point_type", "Receiving pin")
        st.session_state.setdefault("pick_destination_on_map", False)
        st.session_state.setdefault("map_controls_open", False)
        map_search_query = str(st.session_state.get("map_search_query", ""))
        local_search_matches = [
            item for item in map_search_catalog
            if len(map_search_query.strip()) >= 2
            and map_search_query.strip().casefold() in item["search_text"].casefold()
        ]
        search_matches = local_search_matches[:100]
        map_search_catalog = list(map_search_catalog)
        related_feature_count = 0
        related_query = str(st.session_state.get("map_search_related_query", "")).strip().casefold()
        related_area = st.session_state.get("map_search_related_area")
        if (
            related_area
            and len(map_search_query.strip()) >= 2
            and related_query == map_search_query.strip().casefold()
        ):
            area_lat = float(related_area["lat"])
            area_lon = float(related_area["lon"])
            latitude_scale = 111_320.0
            longitude_scale = latitude_scale * math.cos(math.radians(area_lat))
            nearby_features = []
            for item in map_search_catalog:
                if item.get("kind") not in {"Road", "Building/place"}:
                    continue
                distance_m = math.hypot(
                    (float(item["lon"]) - area_lon) * longitude_scale,
                    (float(item["lat"]) - area_lat) * latitude_scale,
                )
                if distance_m <= 750:
                    nearby_features.append((distance_m, item))
            nearby_features.sort(key=lambda pair: pair[0])
            area_item = {
                "label": f"Area · {related_area['display_name']}",
                "search_text": map_search_query,
                "kind": "Named area",
                "name": str(related_area["name"]),
                "lat": area_lat,
                "lon": area_lon,
            }
            related_items = [{
                **item,
                "label": f"Near {related_area['name']} · {item['label']} · {distance_m:.0f} m",
                "search_text": f"{map_search_query} {item['search_text']}",
                "nearby_distance_m": distance_m,
            } for distance_m, item in nearby_features[:60]]
            related_feature_count = len(related_items)
            map_search_catalog.extend([area_item, *related_items])
            search_matches.extend([area_item, *related_items])
            search_matches = search_matches[:100]
        search_labels = [item["label"] for item in search_matches]
        search_selection = st.session_state.get("map_search_selected")
        if search_selection not in search_labels:
            search_selection = None
            st.session_state["map_search_selected"] = None
        selected_map_search = next(
            (item for item in map_search_catalog if item["label"] == search_selection), None
        )
        map_extent = st.session_state["map_extent"]
        show_roads = bool(st.session_state["show_roads"])
        show_hazard = bool(st.session_state["show_hazard_v2"])
        st.session_state.setdefault("evacuation_movement_enabled_v2", True)
        animate_evacuation_groups = bool(
            st.session_state.get("simulation_started", False)
            and st.session_state.get("evacuation_movement_enabled_v2", True)
            and group_route_assignments
        )
        show_boundaries = bool(st.session_state["show_boundaries_v2"])
        show_synthetic_zones = bool(st.session_state["show_origins_v2"])
        map_selection_mode = st.session_state["map_point_type"]
        pick_destination_on_map = bool(st.session_state["pick_destination_on_map"])
        staged_destination = st.session_state.get("candidate_destination_node_id")
        selected_destination_node_id = st.session_state.get("candidate_destination_node_id")
        destination_pin_details = st.session_state.get("candidate_destination_pin_details", {})

        try:
            fig = go.Figure()
            if show_hazard:
                depth_colors = {
                    "< 1 meter": ("#d6b76c", "#8f7842"),
                    "1 to 1.99 meters": ("#df263e", "#922032"),
                    "2 to 2.99 meters": ("#20a6dc", "#116184"),
                    "3 to 3.99 meters": ("#7dbd59", "#426b32"),
                    "4 to 4.99 meters": ("#47d49a", "#1a805a"),
                    "5 to 6 meters": ("#d76bd8", "#813c83"),
                }
                for feature in active_hazard_features:
                    depth = feature["properties"].get("Inun_depth", "Depth not classified")
                    fill, outline = depth_colors.get(depth, ("#7c3aed", "#4c1d95"))
                    add_polygon_layer(
                        fig, [feature], fill, outline, f"Mapped depth · {depth}",
                        True, 0.45,
                    )
            if show_roads:
                add_road_layer(fig, map_data["road_edges"], map_data["road_nodes"], road_bbox_for_extent(map_extent))
            if show_boundaries:
                if map_extent == "Gubat":
                    add_boundary_layer(fig, map_data["gubat_boundary"], "#111827", "Gubat boundary")
                else:
                    add_boundary_layer(fig, map_data["daet_boundary"], "#334155", "Daet boundary")
                    if map_extent == "Daet–Basud":
                        add_boundary_layer(fig, map_data["regional_boundary"], "#0f172a", "Daet–Basud extent")
                    else:
                        add_boundary_layer(fig, map_data["gubat_boundary"], "#111827", "Gubat boundary")
            routed_pin_indices = set()
            for assignment in route_assignments:
                route_node_coordinates = [map_node_lookup.loc[node_id] for node_id in assignment["nodes"]]
                pin_index = destination_node_ids.index(assignment["destination_node_id"]) + 1
                routed_pin_indices.add(pin_index)
                pin_color = destination_pin_colors[(pin_index - 1) % len(destination_pin_colors)]
                fig.add_trace(go.Scattermapbox(
                    lon=[float(row["lon"]) for row in route_node_coordinates],
                    lat=[float(row["lat"]) for row in route_node_coordinates],
                    mode="lines",
                    line={"color": pin_color, "width": min(10, 3 + math.sqrt(int(assignment["people"])) / 4)},
                    name=f"Candidate route · {assignment['origin']} → Pin {pin_index}",
                    hovertemplate=(
                        f"Candidate route · {assignment['origin']} → Pin {pin_index}<br>"
                        f"Scenario people assigned to this path: {int(assignment['people']):,}<br>"
                        f"Synthetic groups on this path: {int(assignment['groups']):,}<br>"
                        f"Estimated walk + queue time: {assignment['time_min']:.1f} min<br>"
                        f"Maximum estimated queue: {assignment['queue_min']:.1f} min<br>"
                        f"Estimated mapped inundation exposure: {assignment['mapped_exposure_m']:.0f} m"
                        "<br>Screening estimate · not confirmed safe<extra></extra>"
                    ),
                ))
            for pair in pin_pair_routes:
                if not pair["nodes"]:
                    continue
                pair_coordinates = [map_node_lookup.loc[node_id] for node_id in pair["nodes"]]
                pair_lon = [float(row["lon"]) for row in pair_coordinates]
                pair_lat = [float(row["lat"]) for row in pair_coordinates]
                # Layer a white casing under the teal road path so the pin link
                # stays visible over roads, route lines, and depth polygons.
                fig.add_trace(go.Scattermapbox(
                    lon=pair_lon, lat=pair_lat, mode="lines",
                    line={"color": "#ffffff", "width": 12},
                    name=f"Pin connection outline · {pair['Pin pair']}",
                    hoverinfo="skip",
                ))
                fig.add_trace(go.Scattermapbox(
                    lon=pair_lon, lat=pair_lat, mode="lines",
                    line={"color": "#00a6a6", "width": 7},
                    name=f"Connected road path · {pair['Pin pair']}",
                    hovertemplate=(
                        f"{pair['Pin pair']} · connected in filtered road graph<br>"
                        f"{pair['Road path (km)']} km · {pair['Modeled walk time (min)']} min"
                        "<extra></extra>"
                    ),
                ))
            if pick_destination_on_map:
                min_lon, min_lat, max_lon, max_lat = road_bbox_for_extent(map_extent)
                selectable_nodes = map_data["road_nodes"].loc[
                    (map_data["road_nodes"]["lon"] >= min_lon)
                    & (map_data["road_nodes"]["lon"] <= max_lon)
                    & (map_data["road_nodes"]["lat"] >= min_lat)
                    & (map_data["road_nodes"]["lat"] <= max_lat)
                ].copy()
                selectable_nodes["node_id"] = selectable_nodes["node_id"].astype(str)
                selectable_nodes["component_vertices"] = selectable_nodes["node_id"].map(
                    lambda node: component_size_for_node.get(node, 0)
                )
                selection_kind = "CANDIDATE_ORIGIN_NODE" if map_selection_mode == "Origin area" else "CANDIDATE_DESTINATION_NODE"
                selection_label = "origin-area representative node" if map_selection_mode == "Origin area" else "candidate receiving pin"
                fig.add_trace(go.Scattermapbox(
                    lon=selectable_nodes["lon"],
                    lat=selectable_nodes["lat"],
                    mode="markers",
                    marker={"size": 7, "color": "#0f766e", "opacity": 0.35},
                    customdata=[[selection_kind, row.node_id, row.component_vertices]
                                for row in selectable_nodes.itertuples(index=False)],
                    name=f"Click a road node to set {selection_label}",
                    hovertemplate=("Candidate road node<br>ID: %{customdata[1]}<br>"
                                   "Raw component vertices: %{customdata[2]}<br>"
                                   f"Click to select as a scenario {selection_label}<extra></extra>"),
                    selected={"marker": {"color": "#0f766e", "opacity": 1, "size": 12}},
                    unselected={"marker": {"opacity": 0.25}},
                ))
            if destination_node_ids:
                committed_destination_rows = [map_node_lookup.loc[node_id] for node_id in destination_node_ids]
                committed_pin_coordinates = [
                    destination_pin_details.get(node_id, {
                        "lon": float(row["lon"]), "lat": float(row["lat"]), "name": "Road-node pin",
                        "snap_distance_m": 0.0,
                    })
                    for node_id, row in zip(destination_node_ids, committed_destination_rows)
                ]
                for node_id, row, pin_detail in zip(destination_node_ids, committed_destination_rows, committed_pin_coordinates):
                    if pin_detail.get("snap_distance_m", 0) > 1:
                        fig.add_trace(go.Scattermapbox(
                            lon=[float(row["lon"]), float(pin_detail["lon"])],
                            lat=[float(row["lat"]), float(pin_detail["lat"])],
                            mode="lines", line={"color": "#475467", "width": 2},
                            name="Pin-to-road snap offset (not a route)", hoverinfo="skip", showlegend=False,
                        ))
                fig.add_trace(go.Scattermapbox(
                    lon=[float(detail["lon"]) for detail in committed_pin_coordinates],
                    lat=[float(detail["lat"]) for detail in committed_pin_coordinates],
                    mode="markers",
                    marker={"size": 28, "color": "#ffffff", "opacity": 0.98, "symbol": "circle"},
                    name="Receiving pin highlight",
                    hoverinfo="skip",
                ))
                for pin_index, node_id in enumerate(destination_node_ids, start=1):
                    pin_row = map_node_lookup.loc[node_id]
                    pin_detail = destination_pin_details.get(node_id, {})
                    pin_lon = float(pin_detail.get("lon", pin_row["lon"]))
                    pin_lat = float(pin_detail.get("lat", pin_row["lat"]))
                    pin_place = str(pin_detail.get("name", "Road node"))
                    pin_color = destination_pin_colors[(pin_index - 1) % len(destination_pin_colors)]
                    fig.add_trace(go.Scattermapbox(
                        lon=[pin_lon],
                        lat=[pin_lat],
                        mode="markers+text",
                        text=[f"Pin {pin_index}"],
                        textposition="top center",
                        marker={"size": 20, "color": pin_color, "symbol": "circle"},
                        name=f"Candidate receiving pin {pin_index}",
                        customdata=[[node_id]],
                        hovertemplate=(
                            f"Pin {pin_index} · {pin_place}<br>Road graph node: %{{customdata[0]}}<br>"
                            f"Approximate snap offset: {float(pin_detail.get('snap_distance_m', 0)):.1f} m<br>"
                            "Not a verified safe site<extra></extra>"
                        ),
                    ))
            pending_origin_node_id = st.session_state.get("pending_origin_node_id")
            if pending_origin_node_id in map_node_lookup.index:
                pending_origin = map_node_lookup.loc[pending_origin_node_id]
                fig.add_trace(go.Scattermapbox(
                    lon=[float(pending_origin["lon"])], lat=[float(pending_origin["lat"])],
                    mode="markers+text", text=["New origin anchor"], textposition="bottom center",
                    marker={"size": 15, "color": "#9333ea", "symbol": "circle"},
                    name="User-selected origin road node",
                    customdata=[[pending_origin_node_id]],
                    hovertemplate="User-selected candidate origin node<br>%{customdata[0]}<br>Not a mapped neighborhood boundary<extra></extra>",
                ))
            if show_synthetic_zones and not active_zone_summary.empty:
                if map_extent == "Daet–Basud" and show_boundaries:
                    add_boundary_layer(fig, map_data["gubat_boundary"], "#111827", "Gubat boundary")
                active_zone_summary = zone_summary.loc[zone_summary["people"] > 0].copy()
                max_zone_people = max(int(active_zone_summary["people"].max()), 1)
                fig.add_trace(go.Scattermapbox(
                    lon=[coordinate for pair in zip(active_zone_summary["lon"], active_zone_summary["road_lon"]) for coordinate in (pair[0], pair[1], None)],
                    lat=[coordinate for pair in zip(active_zone_summary["lat"], active_zone_summary["road_lat"]) for coordinate in (pair[0], pair[1], None)],
                    mode="lines", line={"color": "#2563eb", "width": 1},
                    name="Anchor offset · not a route", hoverinfo="skip",
                ))
                fig.add_trace(go.Scattermapbox(
                    lon=active_zone_summary["lon"], lat=active_zone_summary["lat"], mode="markers+text",
                    text=active_zone_summary["map_label"], textposition="top center",
                    marker={"size": [12 + 18 * int(value) / max_zone_people for value in active_zone_summary["people"]], "color": "#f59e0b", "opacity": 0.9, "symbol": "circle"},
                    name="Named-area origin anchors",
                    customdata=active_zone_summary[["zone_id", "zone_name", "people", "groups", "simulated_share_pct"]].to_numpy(),
                    hovertemplate=("%{customdata[1]}<br>Origin ID: %{customdata[0]}<br>"
                                   "Synthetic people: %{customdata[2]}<br>Synthetic groups: %{customdata[3]}<br>"
                                   "Scenario share: %{customdata[4]}%<br>Named-place anchor; no household locations<extra></extra>"),
                ))
                fig.add_trace(go.Scattermapbox(
                    lon=active_zone_summary["road_lon"], lat=active_zone_summary["road_lat"], mode="markers",
                    marker={"size": [10 + 14 * int(value) / max_zone_people for value in active_zone_summary["people"]], "color": "#2563eb", "symbol": "circle", "opacity": 0.95},
                    name="Scenario groups · candidate road nodes",
                    customdata=active_zone_summary[["zone_name", "candidate_road_name", "road_node_id", "people", "groups", "anchor_to_road_m", "road_access_status"]].to_numpy(),
                    hovertemplate=("%{customdata[0]}<br>Mapped road/path: %{customdata[1]}<br>Candidate graph node: %{customdata[2]}<br>"
                                   "Synthetic people: %{customdata[3]}<br>Synthetic groups: %{customdata[4]}<br>"
                                   "Anchor offset: %{customdata[5]} m<br>%{customdata[6]}<extra></extra>"),
                ))
            if selected_map_search:
                fig.add_trace(go.Scattermapbox(
                    lon=[selected_map_search["lon"]],
                    lat=[selected_map_search["lat"]],
                    mode="markers+text",
                    text=[selected_map_search["name"]],
                    textposition="top center",
                    marker={"size": 18, "color": "#7c3aed", "symbol": "circle"},
                    name="Search result",
                    customdata=[[selected_map_search["kind"], selected_map_search["name"]]],
                    hovertemplate="%{customdata[0]} · %{customdata[1]}<br>Approximate search location<extra></extra>",
                ))
            centers = {
                "Gubat": {"lon": 122.975, "lat": 14.118},
                # Start on the Daet urban area and nearby residential roads,
                # matching the useful working scale shown in the client view.
                "Daet": {"lon": 122.950, "lat": 14.108},
                "Daet–Basud": {"lon": 122.973, "lat": 14.025},
            }
            zoom_levels = {"Gubat": 13.0, "Daet": 13.0, "Daet–Basud": 9.2}
            map_center = (
                {"lon": selected_map_search["lon"], "lat": selected_map_search["lat"]}
                if selected_map_search else centers[map_extent]
            )
            map_zoom = 16.0 if selected_map_search else zoom_levels[map_extent]
            fig.update_layout(
                height=480, margin={"l": 0, "r": 0, "t": 0, "b": 0}, showlegend=False,
                mapbox={
                    "style": "open-street-map", "center": map_center, "zoom": map_zoom,
                    # Preserve the user's current pan/zoom as the selectable-node
                    # trace is added and removed during pin selection.
                    "uirevision": f"scenario-map-{map_extent}-{selected_map_search['label'] if selected_map_search else 'default'}",
                },
                clickmode="event+select",
                uirevision=f"scenario-map-{map_extent}-{selected_map_search['label'] if selected_map_search else 'default'}",
            )
            animated_group_count = 0
            if animate_evacuation_groups:
                animated_group_count = add_evacuation_movement_animation(
                    fig, group_route_assignments, map_node_lookup, routing_graph,
                    destination_node_ids, 1.15 * float(speed_scale),
                )
            st.plotly_chart(
                fig,
                use_container_width=True,
                config={"scrollZoom": True},
                key="scenario_geographic_map",
                on_select=remember_map_point_selection,
                selection_mode="points",
            )
            legend_items = []
            if show_hazard:
                for label, (fill, _) in depth_colors.items():
                    legend_items.append(f'<span class="map-legend-item"><i class="map-legend-swatch" style="background:{fill}"></i>Inundation · {label}</span>')
            if show_roads:
                road_legend = [
                    ("#9f1239", "trunk · major road"), ("#be123c", "trunk_link · ramp"),
                    ("#c2410c", "primary · main road"),
                    ("#ea580c", "secondary"), ("#f59e0b", "tertiary"),
                    ("#2563eb", "residential · local street"), ("#64748b", "unclassified"),
                    ("#94a3b8", "service"), ("#0d9488", "footway"), ("#65a30d", "track"),
                ]
                legend_items.extend(f'<span class="map-legend-item"><i class="map-legend-line" style="border-color:{color}"></i>Road · {label}</span>' for color, label in road_legend)
            if show_boundaries:
                legend_items.append('<span class="map-legend-item"><i class="map-legend-line" style="border-color:#111827;border-top-width:3px"></i>Boundary</span>')
            if route_assignments:
                legend_items.append('<span class="map-legend-item"><i class="map-legend-line" style="border-color:#475569;border-top-width:5px"></i>Thicker route = more scenario people assigned</span>')
                for pin_index in sorted(routed_pin_indices):
                    pin_color = destination_pin_colors[(pin_index - 1) % len(destination_pin_colors)]
                    legend_items.append(
                        f'<span class="map-legend-item"><i class="map-legend-line" style="border-color:{pin_color};border-top-width:4px"></i>Routes to pin {pin_index} · unverified</span>'
                    )
            if any(pair["nodes"] for pair in pin_pair_routes):
                legend_items.append('<span class="map-legend-item"><i class="map-legend-line" style="border-color:#00a6a6;border-top-width:5px"></i>Connected road path between pins · graph screen</span>')
            if pick_destination_on_map:
                selectable_label = "Selectable origin road node" if map_selection_mode == "Origin area" else "Selectable receiving-point node"
                legend_items.append(f'<span class="map-legend-item"><i class="map-legend-dot" style="background:#0f766e"></i>{selectable_label}</span>')
            if destination_node_ids:
                for pin_index, _ in enumerate(destination_node_ids, start=1):
                    pin_color = destination_pin_colors[(pin_index - 1) % len(destination_pin_colors)]
                    legend_items.append(
                        f'<span class="map-legend-item"><i class="map-legend-dot" style="background:{pin_color}"></i>Receiving pin {pin_index}</span>'
                    )
                if any(float(detail.get("snap_distance_m", 0)) > 1 for detail in destination_pin_details.values()):
                    legend_items.append('<span class="map-legend-item"><i class="map-legend-line" style="border-color:#475467"></i>Building-to-road graph offset · not a route</span>')
            if st.session_state.get("pending_origin_node_id"):
                legend_items.append('<span class="map-legend-item"><i class="map-legend-dot" style="background:#9333ea"></i>Staged origin anchor</span>')
            if show_synthetic_zones:
                legend_items.extend([
                    '<span class="map-legend-item"><i class="map-legend-line" style="border-color:#2563eb"></i>Anchor offset · not a route</span>',
                    '<span class="map-legend-item"><i class="map-legend-dot" style="background:#f59e0b"></i>Named-area origin anchor</span>',
                    '<span class="map-legend-item"><i class="map-legend-dot" style="background:#2563eb"></i>Candidate road node · size shows group total</span>',
                ])
            if animate_evacuation_groups and animated_group_count:
                legend_items.append(
                    '<span class="map-legend-item"><i class="map-legend-dot" style="background:#FDE047;border:3px solid #fff;box-shadow:0 0 0 1px #475569"></i>Moving synthetic group · yellow marker with white halo</span>'
                )
            with st.expander("Map legend", expanded=False):
                st.markdown('<div class="map-legend">' + ''.join(legend_items) + '</div>', unsafe_allow_html=True)
            if not group_route_assignments:
                st.caption("Add connected receiving pins, positive pin limits, and origin-to-pin shares to create assigned groups for playback.")
            elif animate_evacuation_groups:
                st.caption(
                    f"Evacuation movement preview · {animated_group_count:,} of {len(synthetic_groups):,} generated groups have assigned paths. "
                    "Dots start at representative origin road nodes; size represents group size and color matches the receiving pin. "
                    "Playback includes simplified queue delays using Step 4's editable road-capacity assumptions. It does not model household locations, crossing delays, opposing pedestrian flows, verified road safety, or tsunami arrival. Unassigned groups do not move."
                )
            elif not st.session_state.get("simulation_started", False):
                st.caption("Route estimates are prepared. Continue to Step 4 in Map controls and press **Start simulation** to enable group-movement playback.")
            shared_component_zones = max(len(zone_summary) - zone_summary["shares_candidate_component_with"].eq("No other included origin candidate").sum(), 0)
            st.caption(
                f"OSM © OpenStreetMap contributors · pan/zoom enabled · raw graph screen: {shared_component_zones}/{len(zone_summary)} "
                f"origin candidates share a geometry component. A plotted shortest-distance path uses a uniform assumed walking speed and unreviewed graph geometry; it is not a safe-route recommendation."
            )
            scenario_loading_placeholder.empty()
        except Exception as exc:
            scenario_loading_placeholder.empty()
            st.error(f"Could not load the geographic map layers: {exc}")

        dock_key = "map_controls_dock_open" if st.session_state.get("map_controls_open", False) else "map_controls_dock_closed"
        with st.container(border=True, key=dock_key):
            if st.session_state.get("map_controls_open", False):
                dock_head = st.columns([5, 1])
                dock_head[0].markdown("**Simulation controls** · follow the steps to set up and run a scenario")
                toggle_controls = dock_head[1].button(
                    "Hide ↑", key="toggle_map_controls_dock", help="Hide simulation controls",
                    use_container_width=True,
                )
            else:
                toggle_controls = st.button(
                    "Open Simulation Controls", key="toggle_map_controls_dock",
                    help="Open the step-by-step scenario setup and simulation controls",
                    type="primary", use_container_width=True,
                )
            if toggle_controls:
                st.session_state["map_controls_open"] = not st.session_state.get("map_controls_open", False)
                st.rerun()
            with st.container(key="map_controls_body"):
                with st.expander("Map search and display", expanded=False):
                    control_cols = st.columns([2.0, 4.0])
                    control_cols[0].radio("Map area", ["Gubat", "Daet", "Daet–Basud"], horizontal=True, key="map_extent")
                    with control_cols[1].expander("Map layers", expanded=False):
                        layer_cols = st.columns(4)
                        layer_cols[0].checkbox("OSM roads", key="show_roads")
                        layer_cols[1].checkbox("Depth zones", key="show_hazard_v2")
                        layer_cols[2].checkbox("Boundaries", key="show_boundaries_v2")
                        layer_cols[3].checkbox("Named origins", key="show_origins_v2")
                step = int(st.session_state.get("scenario_wizard_step", 1))
                st.markdown(f"#### Step {step} of 4 · {['Map pins', 'People and origins', 'Allocation and limits', 'Run simulation'][max(0, min(step - 1, 3))]}")
                if step == 1:
                    st.selectbox("Point to add", ["Receiving pin", "Origin area"], key="map_point_type")
                    if map_selection_mode == "Receiving pin":
                        search_cols = st.columns([2.1, 3.9])
                        search_cols[0].text_input(
                            "Find a building, road, or street",
                            key="map_search_query",
                            placeholder="Type a building or street name",
                            on_change=clear_map_search_selection,
                        )
                        search_cols[1].selectbox(
                            "Search results",
                            options=search_labels,
                            index=None,
                            placeholder="Choose a building, road, or area",
                            key="map_search_selected",
                            disabled=not search_matches,
                            on_change=apply_map_search_selection,
                            help="Search local named features first. If an area name is not indexed, use the one-time area lookup to list nearby local roads and buildings.",
                        )
                        has_local_feature_match = any(
                            item.get("kind") in {"Road", "Building/place"}
                            for item in local_search_matches
                        )
                        has_related_area = bool(
                            related_area
                            and related_query == map_search_query.strip().casefold()
                        )
                        if len(map_search_query.strip()) >= 3 and not has_local_feature_match and not has_related_area:
                            search_cols[1].caption("No local road or building name matches. Search the area name to find nearby map features.")
                            st.button(
                                "Find this area and list nearby roads/buildings",
                                key="search_locality_for_map_features",
                                on_click=lookup_map_search_area,
                            )
                            if st.session_state.get("map_search_lookup_error"):
                                st.warning(st.session_state["map_search_lookup_error"])
                            st.caption(
                                "Area lookup: OpenStreetMap Nominatim · results are cached for 24 hours · "
                                "© OpenStreetMap contributors · [usage policy](https://operations.osmfoundation.org/policies/nominatim/)."
                            )
                        elif has_related_area:
                            st.caption(
                                f"Showing {related_feature_count} nearby named roads/buildings within 750 m of "
                                f"{related_area['display_name']}. Review the map before adding a pin."
                            )
                            st.caption(
                                "Area lookup: © OpenStreetMap contributors · "
                                "[usage policy](https://operations.osmfoundation.org/policies/nominatim/)."
                            )
                        staged_building = st.session_state.get("candidate_destination_pin_detail")
                        if staged_destination:
                            stage_name = staged_building.get("name", "Building/place") if staged_building else "Road node"
                            st.success(f"Selected receiving location: {stage_name} · route endpoint {staged_destination}")
                            if staged_building:
                                feature_kind = str(staged_building.get("kind", "Building/place")).lower()
                                st.caption(
                                    f"Nearest road-graph node is {float(staged_building.get('snap_distance_m', 0)):.1f} m from this {feature_kind}. "
                                    "The map match does not verify an entrance or walkable access."
                                )
                                if float(staged_building.get("snap_distance_m", 0)) > 100:
                                    st.warning("The nearest mapped road node is over 100 m away. Review this location before using it in a scenario.")
                            if st.button("Confirm", key="confirm_candidate_destination", type="primary"):
                                pins = list(st.session_state.get("candidate_destination_node_ids", []))
                                if staged_destination in pins:
                                    st.warning("This location uses a road graph node that is already assigned to a receiving pin.")
                                else:
                                    pins.append(staged_destination)
                                    st.session_state["candidate_destination_node_ids"] = pins
                                    if staged_building:
                                        pin_details = dict(st.session_state.get("candidate_destination_pin_details", {}))
                                        pin_details[staged_destination] = dict(staged_building)
                                        st.session_state["candidate_destination_pin_details"] = pin_details
                                    st.session_state.pop("candidate_destination_node_id", None)
                                    st.session_state.pop("candidate_destination_pin_detail", None)
                                    st.rerun()
                        elif selected_map_search and selected_map_search.get("kind") in {"Building/place", "Road"}:
                            feature_kind = str(selected_map_search["kind"])
                            st.caption(f"Selected {feature_kind.lower()}: {selected_map_search['name']}")
                            if feature_kind == "Road":
                                building_snap_node = str(selected_map_search["road_node_id"])
                                building_snap_distance = float(selected_map_search["snap_distance_m"])
                            else:
                                building_snap_node, building_snap_distance = nearest_road_node_for_pin(
                                    selected_map_search["lon"], selected_map_search["lat"], map_data["road_nodes"]
                                )
                            st.caption(f"Nearest road-graph node: {building_snap_distance:.1f} m away. Confirm the map match before using it.")
                            if st.button("Add Receiving Pin", key="start_named_feature_receiving_pin", type="primary"):
                                st.session_state["candidate_destination_node_id"] = building_snap_node
                                st.session_state["candidate_destination_pin_detail"] = {
                                    "name": str(selected_map_search["name"]),
                                    "kind": feature_kind,
                                    "lon": float(selected_map_search["lon"]),
                                    "lat": float(selected_map_search["lat"]),
                                    "snap_distance_m": float(building_snap_distance),
                                }
                                st.session_state["pick_destination_on_map"] = False
                                st.rerun()
                        else:
                            if selected_map_search and selected_map_search.get("kind") == "Named area":
                                st.info("Named-area results help locate the map. Search for a building or road to add a receiving pin, or use manual road-node selection.")
                            if st.button("Add Receiving Pin", key="start_receiving_pin_selection", type="primary"):
                                st.session_state["pick_destination_on_map"] = True
                                st.rerun()
                            st.caption("After clicking Add Receiving Pin, select a teal road node on the map. Your selection will appear here for confirmation.")
                        st.caption(f"Receiving pins added: {len(scenario_destination_ids)}")
                    else:
                        pending_node = st.session_state.get("pending_origin_node_id")
                        if pending_node:
                            st.success(f"Selected origin road node: {pending_node}")
                            st.text_input("Name this origin area", key="new_origin_name", placeholder="For example: Roadside residents")
                            if st.button("Confirm", key="confirm_custom_origin", type="primary", disabled=not str(st.session_state.get("new_origin_name", "")).strip()):
                                custom_id = f"CUSTOM_{len(custom_origins) + 1}_{abs(hash(str(pending_node))) % 100000}"
                                new_name = str(st.session_state["new_origin_name"]).strip()
                                custom_origins.append({"zone_id": custom_id, "zone_name": new_name, "map_label": new_name, "road_node_id": str(pending_node)})
                                st.session_state["scenario_custom_origins"] = custom_origins
                                selected = list(st.session_state.get(origin_widget_key, []))
                                selected.append(custom_id)
                                st.session_state[origin_widget_key] = selected
                                st.session_state.pop("pending_origin_node_id", None)
                                st.session_state["new_origin_name"] = ""
                                st.rerun()
                        else:
                            if st.button("Add Origin Area", key="start_origin_area_selection", type="primary"):
                                st.session_state["pick_destination_on_map"] = True
                                st.rerun()
                            st.caption("After clicking Add Origin Area, select a teal road node on the map. Your selection will appear here so you can name and confirm it.")
                    pin_cols = st.columns(2)
                    pin_cols[0].caption("Pins and origins are user-selected scenario inputs, not verified safe or available sites.")
                    if pin_cols[1].button("Clear receiving pins", key="clear_candidate_destinations"):
                        st.session_state["candidate_destination_node_ids"] = []
                        st.session_state["candidate_destination_pin_details"] = {}
                        st.session_state.pop("candidate_destination_node_id", None)
                        st.rerun()
                    if st.button("Next: people and origins →", key="wizard_next_pins", type="primary", disabled=not scenario_destination_ids):
                        st.session_state["scenario_wizard_step"] = 2
                        st.rerun()
                elif step == 2:
                    st.caption("Set the population and group assumptions here. Changes are applied only when you press Apply or Next.")
                    if st.session_state.get("wizard_validation_message"):
                        st.warning(st.session_state["wizard_validation_message"])
                    with st.form("people_and_origins_form"):
                        st.multiselect(
                            "1 · Select origin areas", options=all_origin_ids, key=origin_widget_key,
                            format_func=lambda zone_id: origin_labels.get(str(zone_id), str(zone_id)),
                            help="Choose every named area that contributes people to this run.",
                        )
                        st.selectbox(
                            "Population reference · 2024 CBMS",
                            options=population_reference_options,
                            key=population_reference_widget_key,
                            format_func=lambda area_id: (
                                "Custom amount · edit the run cap below" if area_id == "CUSTOM"
                                else f"{population_reference_labels.get(area_id, area_id)} · {population_reference_totals.get(area_id, 0):,}"
                            ),
                            help="Choose a barangay total or whole Daet. The preset is applied when you press Apply or Next.",
                        )
                        st.number_input(
                            "Maximum people in this run", min_value=1, max_value=MAX_SCENARIO_PEOPLE, step=100,
                            key="scenario_people_limit_widget",
                            help="This is the run-wide cap. Edit it directly to use a custom population amount.",
                        )
                        selected_population_reference = str(st.session_state.get(population_reference_widget_key, "GUBAT"))
                        if selected_population_reference == "DAET_TOTAL":
                            st.caption("The whole-Daet total is split across selected origins as a starting assumption. It does not create household locations.")
                        elif selected_population_reference not in {"GUBAT", "CUSTOM"}:
                            selected_population_name = population_reference_labels.get(selected_population_reference, selected_population_reference)
                            st.caption(f"The {selected_population_name} total is split across selected origins as a starting assumption.")
                        elif selected_population_reference == "GUBAT":
                            st.caption("The Gubat total is the default population reference. Per-area amounts remain editable after applying the origin selection.")
                        else:
                            st.caption("Custom run cap. Per-area amounts should sum to the population you intend to model.")
                        for zone_id in selected_origin_ids:
                            people_key = f"origin_people_cap_{zone_id}"
                            people_widget_key = f"origin_people_cap_widget_{zone_id}"
                            st.session_state[people_widget_key] = int(st.session_state.get(people_key, 0))
                            st.number_input(
                                f"People · {origin_labels.get(zone_id, zone_id)}", min_value=0,
                                max_value=int(scenario_people_limit), step=50, key=people_widget_key,
                            )
                        assumption_cols = st.columns(3)
                        for widget_key, value_key in (
                            ("small_party_share_pct_widget", "small_party_share_pct"),
                            ("departure_window_min_widget", "departure_window_min"),
                            ("random_seed_widget", "random_seed"),
                        ):
                            st.session_state[widget_key] = st.session_state[value_key]
                        assumption_cols[0].slider("Small-party share (%)", 0, 50, key="small_party_share_pct_widget")
                        assumption_cols[1].slider("Random departure window (min)", 0, 60, key="departure_window_min_widget")
                        assumption_cols[2].number_input("Repeatable random seed", min_value=0, max_value=999_999, key="random_seed_widget")
                        step_cols = st.columns(3)
                        step_cols[0].form_submit_button(
                            "← Back to map pins", on_click=commit_people_step, args=(1,),
                        )
                        step_cols[1].form_submit_button(
                            "Apply origins and population", on_click=commit_people_step, args=(2,),
                        )
                        step_cols[2].form_submit_button(
                            "Next: allocation and limits →", type="primary", on_click=commit_people_step, args=(3,),
                        )
                elif step == 3:
                    st.caption("Set a maximum for each receiving pin and divide each origin’s people among the pins. Apply or continue to save these values.")
                    if st.session_state.get("wizard_validation_message"):
                        st.warning(st.session_state["wizard_validation_message"])
                    with st.form("allocation_and_limits_form"):
                        for pin_index, node_id in enumerate(scenario_destination_ids, start=1):
                            capacity_key = f"receiving_capacity_{node_id}"
                            capacity_widget_key = f"receiving_capacity_widget_{node_id}"
                            capacity_value = max(0, min(
                                int(st.session_state.get(capacity_key, 0)), int(scenario_people_limit)
                            ))
                            st.session_state[capacity_widget_key] = capacity_value
                            st.number_input(
                                f"Pin {pin_index} · maximum evacuees",
                                min_value=0, max_value=int(scenario_people_limit), step=50,
                                key=capacity_widget_key,
                            )
                        for zone_id in selected_origin_ids:
                            st.markdown(f"**{origin_labels.get(zone_id, zone_id)}** · {origin_people_caps.get(zone_id, 0):,} people")
                            share_cols = st.columns(max(len(scenario_destination_ids), 1))
                            for pin_index, node_id in enumerate(scenario_destination_ids, start=1):
                                share_key = f"origin_pin_share_{zone_id}_{node_id}"
                                mode_key = f"{share_key}_mode"
                                current_share = int(st.session_state.get(share_key, 0))
                                default_mode = f"{current_share}%" if 0 <= current_share <= 100 and current_share % 5 == 0 else "Custom…"
                                st.session_state.setdefault(mode_key, default_mode)
                                share_col = share_cols[pin_index - 1]
                                share_col.selectbox(
                                    f"Pin {pin_index} share (%)",
                                    options=[f"{percent}%" for percent in range(0, 101, 5)] + ["Custom…"],
                                    key=mode_key,
                                    help="Choose a 5% preset or Custom… to enter any whole-number percentage.",
                                )
                                share_widget_key = f"{share_key}_widget"
                                st.session_state[share_widget_key] = int(st.session_state.get(share_key, 0))
                                share_col.number_input(
                                    f"Custom share for Pin {pin_index} (%)",
                                    min_value=0, max_value=100, step=1, key=share_widget_key,
                                    help="Used only when the dropdown is set to Custom…",
                                )
                        step_cols = st.columns(4)
                        step_cols[0].form_submit_button(
                            "← Back to people and origins", on_click=commit_allocation_step, args=(2,),
                        )
                        step_cols[2].form_submit_button(
                            "Apply allocation", on_click=commit_allocation_step, args=(3,),
                        )
                        step_cols[3].form_submit_button(
                            "Next: review and run →", type="primary", on_click=commit_allocation_step, args=(4,),
                        )
                    planned_demand_by_pin = {
                        node_id: sum(
                            int(origin_people_caps.get(zone_id, 0))
                            * int(st.session_state.get(f"origin_pin_share_{zone_id}_{node_id}", 0)) // 100
                            for zone_id in active_scenario_origins
                        )
                        for node_id in scenario_destination_ids
                    }
                    for pin_index, node_id in enumerate(scenario_destination_ids, start=1):
                        capacity = int(st.session_state.get(f"receiving_capacity_{node_id}", 0))
                        planned = planned_demand_by_pin[node_id]
                        if planned > capacity:
                            st.error(f"Pin {pin_index} is over its configured limit by about {planned-capacity:,} people ({planned:,} planned, {capacity:,} capacity). Press Apply allocation to refresh this check.")
                    capacity_total = sum(int(st.session_state.get(f"receiving_capacity_{node_id}", 0)) for node_id in scenario_destination_ids)
                    demand_total = sum(int(origin_people_caps.get(zone_id, 0)) for zone_id in active_scenario_origins)
                    if capacity_total < demand_total:
                        st.warning(f"Pin limits total {capacity_total:,}, below the {demand_total:,} people in this run. Some people may remain unassigned.")
                    else:
                        st.info(f"Combined pin limits: {capacity_total:,} for {demand_total:,} people in this run.")
                else:
                    st.caption("Review movement and road-capacity assumptions. Road queues are estimated from user-set pedestrian widths and flow rates; they are not field-measured capacities or verified evacuation times.")
                    route_widget_values = (
                        ("route_strategy_widget", "route_strategy"),
                        ("speed_scale_widget", "speed_scale"),
                        ("departure_delay_widget", "departure_delay"),
                        ("planning_window_widget", "planning_window"),
                        ("spread_groups_across_routes_widget", "spread_groups_across_routes"),
                        ("route_alternative_count_widget", "route_alternative_count"),
                        ("route_load_penalty_min_widget", "route_load_penalty_min"),
                        ("road_capacity_flow_rate_widget", "road_capacity_flow_rate"),
                        *((f"road_capacity_width_{capacity_class}_widget", f"road_capacity_width_{capacity_class}") for capacity_class in ROAD_CAPACITY_CLASSES),
                        ("evacuation_movement_enabled_v2_widget", "evacuation_movement_enabled_v2"),
                    )
                    for widget_key, value_key in route_widget_values:
                        st.session_state[widget_key] = st.session_state[value_key]
                    ready_to_run = not simulation_setup_issues
                    if simulation_setup_issues:
                        st.warning("Before starting: " + "; ".join(simulation_setup_issues) + ".")
                    with st.form("run_settings_form"):
                        route_cols = st.columns(2)
                        route_cols[0].selectbox(
                            "Geographic route objective",
                            ["Fastest estimated route", "Avoid mapped inundation first"],
                            key="route_strategy_widget",
                        )
                        route_cols[1].slider(
                            "Walking speed multiplier", 0.5, 1.5, step=0.05,
                            key="speed_scale_widget",
                            help="Scales the 1.15 m/s base pedestrian speed. It changes walking time only; it does not model vehicles or remove road queues.",
                        )
                        st.caption("At 1.50×, the assumed pedestrian speed is 1.73 m/s (about 6.2 km/h). This is still a pedestrian-only estimate; vehicle trips and panic behavior are not modeled.")
                        route_cols = st.columns(3)
                        route_cols[0].number_input("Departure delay (min)", min_value=0, max_value=120, key="departure_delay_widget")
                        route_cols[1].number_input("Arrival checkpoint (min)", min_value=1, max_value=240, key="planning_window_widget")
                        route_cols[2].toggle("Spread groups across alternate streets", key="spread_groups_across_routes_widget")
                        route_cols = st.columns(2)
                        route_cols[0].number_input(
                            "Candidate routes to compare per origin and pin",
                            min_value=1, max_value=12, step=1,
                            key="route_alternative_count_widget",
                            disabled=not spread_groups_across_routes,
                            help="The router searches this many shortest distinct graph paths. Larger values can take longer and do not guarantee every mapped street is included.",
                        )
                        route_cols[1].markdown("Each candidate is ranked using assumed walking time and modeled crowd loading. A road is eligible only if the pedestrian graph connects it to the origin and pin.")
                        st.slider(
                            "Alternate-route load preference", 0.0, 20.0, step=0.5,
                            key="route_load_penalty_min_widget", disabled=not spread_groups_across_routes,
                        )
                        with st.expander("Road capacity assumptions", expanded=False):
                            st.caption("The model estimates queues using effective pedestrian width × flow rate. These widths are assumptions by OSM road class, not measured sidewalk or carriageway widths.")
                            capacity_cols = st.columns(2)
                            for column_index, (capacity_class, details) in enumerate(ROAD_CAPACITY_CLASSES.items()):
                                widget_key = f"road_capacity_width_{capacity_class}_widget"
                                capacity_cols[column_index % 2].number_input(
                                    f"{details['label']} · assumed usable width (m)",
                                    min_value=0.2, max_value=12.0, step=0.1, key=widget_key,
                                    help="Effective width reserved for walking in this scenario. Confirm locally before interpreting capacity.",
                                )
                            st.number_input(
                                "Pedestrian flow benchmark (people/minute/metre)",
                                min_value=5.0, max_value=82.0, step=1.0,
                                key="road_capacity_flow_rate_widget",
                                help="Literature benchmark, not a Daet field measurement.",
                            )
                            st.caption("Assigned groups queue at shared segments. The simplified model does not account for crossings, opposing flows, vehicle conflicts, or dynamically closing roads.")
                            st.markdown("Flow-rate reference: [VicRoads path-design supplement](https://www.vicroads.vic.gov.au/-/media/files/technical-documents-new/supplements-to-the-austroads-guide-to-road-design/supplement-to-agrd-part-6a---paths-for-walking-and-cycling-version-3.ashx). Local widths and flow still need review.")
                        st.toggle(
                            "Animate assigned evacuation groups",
                            key="evacuation_movement_enabled_v2_widget",
                            disabled=not bool(group_route_assignments),
                        )
                        submit_cols = st.columns(4)
                        submit_cols[0].form_submit_button(
                            "← Edit allocation & pin limits", on_click=commit_run_settings, args=(3, False),
                        )
                        submit_cols[1].form_submit_button(
                            "Apply settings", on_click=commit_run_settings, args=(4, False),
                        )
                        submit_cols[2].form_submit_button(
                            "▶ Start simulation", type="primary", disabled=not ready_to_run,
                            on_click=commit_run_settings, args=(4, True),
                        )
                        if st.session_state.get("simulation_started", False):
                            submit_cols[3].success("Simulation ready · use the map timeline")
                    st.caption("Movement animation uses the selected walking speed without showing modeled queues as stops. Results include assumed queue delays; the static tsunami layer has no arrival timeline.")
                if pick_destination_on_map:
                    st.caption("Select a teal road node on the map. The controls stay open, and your selection will appear here.")
with st.sidebar:
    st.markdown("### Explore details")
    explore_section = st.selectbox(
        "Explore details",
        ["Start here", "People", "R1–R12 demo", "Data & limits", "Road coverage", "Printable map"],
        key="sidebar_explore_section",
    )
    if explore_section == 'Start here':
        st.markdown("### Start a scenario")
        st.caption("Follow these steps in order. The map remains the main workspace; use the right-side Results panel for the outcome.")
        st.markdown(
            "**1 · Map pins** — choose *Receiving pin* or *Origin area*, then search for a named building or road, or press the matching Add button and click a teal road node. The controls stay open so you can review the selection and press *Confirm*; name a new origin before confirming. Search matches snap to a nearby graph node, which does not verify a building entrance or walkable access.\n\n"
            "**2 · People and origins** — choose the areas and set the assumed people for this run.\n\n"
            "**3 · Allocation and limits** — enter a maximum headcount for every pin and choose how each origin's people are divided among them.\n\n"
            "**4 · Run simulation** — review movement assumptions, press *Start simulation*, then use the map timeline. Read arrival estimates, people left unassigned, and capacity shortfalls in *Results*."
        )
        st.warning("Population dropdown values come from the 2024 CBMS household-member totals for all 25 Daet barangays and whole Daet. They set a scenario count only; origin locations and per-area shares still need review.")
        st.caption("Candidate pins are scenario locations, not confirmed shelters or verified safe areas. The geographic road graph is still under review.")
        st.markdown("**Map key**")
        st.write("🟠 Named origin-area anchor · 🔵 candidate road access node · colored line: assigned route to a receiving pin")
        st.caption("The tsunami polygons are static depth classes. Water-arrival time is not available.")

    if explore_section == 'People':
        st.markdown("### People included in this scenario")
        st.warning(
            f"Scenario assumption: selected origin amounts total {scenario_people_total:,} people under the user-set run cap of {int(scenario_people_limit):,}. "
            f"Population presets use 2024 CBMS household-member totals; the selected count is distributed across the currently selected origin areas, not spatially assigned within the barangay. No household locations are generated."
        )
        st.metric("Groups generated", f"{len(synthetic_groups):,}")
        st.metric("People in this run", f"{int(synthetic_groups['group_size'].sum()):,}")
        st.metric("Origin areas with evacuees", f"{int((zone_summary['people'] > 0).sum()):,}")
        st.metric("Repeatable seed", f"{int(random_seed)}")
        st.caption(
            f"Departure draws: 0–{departure_window_min} minutes; typical groups 5–10; small-party assumption 2–3 "
            f"({small_party_share_pct}% of draws). Group sizes and departure times are synthetic assumptions."
        )
        st.bar_chart(departure_counts.set_index("departure_minute"), y="people_departing", height=180)
        st.markdown("**Scenario evacuees by selected origin area**")
        st.dataframe(zone_summary[["zone_name", "groups", "people", "simulated_share_pct"]], use_container_width=True, hide_index=True)
        st.markdown("**Candidate graph entry points**")
        st.dataframe(
            zone_summary[["zone_name", "candidate_road_name", "road_node_id", "anchor_to_road_m", "graph_component_vertices", "shares_candidate_component_with", "road_access_status"]],
            use_container_width=True, hide_index=True,
        )
        with st.expander("Preview anonymous groups"):
            st.dataframe(synthetic_groups.head(25), use_container_width=True, hide_index=True)
            st.caption("No household locations or individual map points are included.")
        st.download_button(
            "Download group run (CSV)", data=synthetic_groups.to_csv(index=False).encode("utf-8"),
            file_name=f"synthetic_scenario_groups_seed_{int(random_seed)}.csv", mime="text/csv",
        )

    if explore_section == 'R1–R12 demo':
        st.markdown("### Schematic route demo")
        st.warning("These outputs still come from the sample R1–R12 network, not the geographic roads on the map.")
        st.markdown("**Demo-only controls**")
        demo_cols = st.columns(3)
        demo_cols[0].slider("Demo population multiplier", 0.5, 2.0, step=0.1, key="demo_population_scale")
        demo_cols[1].slider("Demo path capacity multiplier", 0.5, 1.5, step=0.05, key="demo_capacity_scale")
        demo_cols[2].multiselect(
            "Close sample path segments", inputs["roads"]["edge_id"].astype(str).tolist(), key="demo_closed_edges",
            help="These closures affect only the schematic R1–R12 example, not the mapped geographic scenario.",
        )
        st.metric("Demo population", f"{result['total_population']:,}")
        st.metric("Demo completion estimate", f"{result['completion_min']:.1f} min")
        st.metric(f"Demo within {planning_window} min", f"{result['within_window']:,}")
        with st.expander("Show sample route graph"):
            st.caption("Illustrative node positions; not local streets or recommended routes.")
            coords = node_coordinate_lookup(inputs["nodes"])
            route_fig = go.Figure()
            for row in result["edges"].to_dict("records"):
                x1, y1 = coords[str(row["from_node"])]
                x2, y2 = coords[str(row["to_node"])]
                is_closed = row["closed"]
                load = float(row["load_ratio"])
                color = "#98a2b3" if is_closed else ("#dc2626" if load >= 1 else "#167d74")
                route_fig.add_trace(go.Scatter(
                    x=[x1, x2], y=[y1, y2], mode="lines",
                    line={"width": 2 + min(float(row["people"]) / 120, 7), "color": color, "dash": "dash" if is_closed else "solid"},
                    hovertemplate=(f"Sample segment {row['edge_id']}<br>Assigned: {row['people']} people<br>"
                                   f"Capacity: {row['capacity']:.0f} people/min<br>Estimated queue: {row['queue_min']:.1f} min<extra></extra>"),
                    showlegend=False,
                ))
            node_rows = inputs["nodes"].to_dict("records")
            route_fig.add_trace(go.Scatter(
                x=[float(row["x"]) for row in node_rows], y=[float(row["y"]) for row in node_rows],
                mode="markers+text", text=[str(row["name"]) for row in node_rows], textposition="top center",
                marker={"size": 10, "color": ["#2b6cb0" if str(row["node_id"]).startswith("O") else "#7c3aed" if str(row["node_id"]).startswith("S") else "#475467" for row in node_rows]},
                customdata=[str(row["node_id"]) for row in node_rows], hovertemplate="%{text}<br>ID: %{customdata}<extra></extra>",
                showlegend=False,
            ))
            route_fig.update_layout(height=300, margin={"l": 5, "r": 5, "t": 5, "b": 5}, xaxis={"visible": False}, yaxis={"visible": False, "scaleanchor": "x", "scaleratio": 1}, plot_bgcolor="#f6f8fa")
            st.plotly_chart(route_fig, use_container_width=True)
        st.markdown("**Route assignments**")
        st.dataframe(result["assignments"], use_container_width=True, hide_index=True)
        st.markdown("**Demo destination capacity**")
        st.dataframe(result["shelters"], use_container_width=True, hide_index=True)
        st.caption("Assignments use shortest free-flow paths in the sample graph; capacity figures are illustrative.")

    if explore_section == 'Data & limits':
        st.markdown("### Data sources")
        st.dataframe(inputs["data_sources"], use_container_width=True, hide_index=True)
        st.markdown("### Tsunami hazard layer used by the map")
        st.write(
            "Gubat uses `data/gubat_tsunami_clip_fixed.gpkg`, clipped to the traced Gubat boundary. "
            "Daet uses `data/daet_tsunami_inundation.gpkg`, converted from the complete bundled "
            "client shapefile `tsunamishp/tsunami.shp`. The Daet layer has six `Inun_depth` classes "
            "from < 1 meter through 5 to 6 meters in WGS 84 (EPSG:4326). The source polygons cover "
            "only part of Daet, mainly the coastal/eastern area; the map keeps the full Daet boundary "
            "visible, but does not paint inland areas outside the source polygons as inundated."
        )
        st.warning(
            "The shapefile's issuing organization, product date/version, and reuse terms are not "
            "recorded in the project metadata. Its full polygon bounds are approximately "
            "122.946085–122.997387° E and 14.079401–14.150687° N. These are static depth zones: "
            "they do not include shoreline arrival times or time frames. Start simulation remains "
            "unavailable until sourced, reviewed time-dependent model data and a playback engine are present."
        )
        st.markdown("### Interpretation limits")
        st.write(
            "Completion estimates are screening indicators, not predictions. The planning window is a scenario setting, "
            "not a confirmed warning time. The app does not model tsunami arrival or water movement."
        )
        st.write("Confirm warning and evacuation assumptions with PHIVOLCS and the local MDRRMO before interpreting outputs.")

    if explore_section == 'Road coverage':
        st.markdown("### Daet–Basud road review")
        st.caption("OSM road/path coverage for GIS screening. This is separate from the R1–R12 route demo.")
        st.info("The map now distinguishes major roads from local streets by OpenStreetMap road type (for example, primary, secondary, tertiary, and residential). This is different from ownership or jurisdiction: national, provincial, and municipal classifications require an authoritative road inventory.")
        st.warning("Mapped-route capacity and queues now use editable effective-width and pedestrian-flow assumptions by OSM road class. These are scenario estimates, not measured Daet road capacities; verify clear widths, pinch points, crossings, and flow assumptions locally. Pin limits remain total receiving headcounts.")
        st.warning("The image does not confirm pedestrian access, crossings, road condition, safety, or a receiving site in Basud.")
        st.info(
            "Bridge coverage check: the full regional OSM source contains Daet Bridge 1 (F. Pimentel Avenue; "
            "lanes=4, foot=yes, sidewalk=both on one source way), consistent with the user's report of the "
            "fourth-lane opening. The source tag does not independently confirm when it opened or its current "
            "condition. A separate candidate road layer now keeps the original Daet–Basud road geometries and "
            "adds mapped road extensions within 100 m of the unchanged administrative boundary. The bridge "
            "and its mapped approaches are included in the largest raw graph component. This is still an OSM "
            "geometry connection, not a field-verified pedestrian route; lane count does not determine "
            "pedestrian capacity."
        )
        st.markdown("### Gubat origin access screening")
        st.caption(
            "Compares each named-area anchor with nearby mapped road geometry and its recorded graph node. "
            "Straight-line proximity does not establish an entrance, walkable connector, or safe route."
        )
        if origin_access_review_csv.exists():
            access_review = pd.read_csv(origin_access_review_csv)
            access_columns = {
                "zone_name": "Origin area",
                "nearest_road_name_or_ref": "Nearest mapped road name",
                "nearest_road_highway": "OSM road class",
                "anchor_to_road_geometry_m": "Anchor to road line (m)",
                "anchor_to_candidate_node_m": "Anchor to candidate node (m)",
                "candidate_component_id": "Raw graph component",
                "candidate_component_vertices": "Component vertices",
                "other_candidate_origins_same_component": "Other origins in component",
                "review_status": "Review status",
            }
            st.dataframe(access_review[list(access_columns)].rename(columns=access_columns), use_container_width=True, hide_index=True)
            st.download_button(
                "Download origin access screen (CSV)",
                data=origin_access_review_csv.read_bytes(),
                file_name="origin_access_review.csv",
                mime="text/csv",
            )
        else:
            st.info("Origin access screening CSV has not been generated yet.")
        st.markdown("### Road-component proximity review")
        st.caption(
            "Ranked pairs of graph components with the closest mapped endpoints. Each gap is a straight-line "
            "measurement for manual review; it is not a road, connector, or recommended route. No links are "
            "added automatically."
        )
        if component_gap_review_csv.exists():
            gap_review = pd.read_csv(component_gap_review_csv).head(10)
            gap_columns = {
                "review_rank": "Rank",
                "component_a": "Component A",
                "component_a_vertices": "A nodes",
                "component_b": "Component B",
                "component_b_vertices": "B nodes",
                "gap_distance_m": "Endpoint gap (m)",
                "node_a_mapped_roads": "Roads near A",
                "node_b_mapped_roads": "Roads near B",
                "node_a_osm_way_ids": "OSM way IDs near A",
                "node_b_osm_way_ids": "OSM way IDs near B",
                "review_status": "Review status",
            }
            st.dataframe(gap_review[list(gap_columns)].rename(columns=gap_columns), use_container_width=True, hide_index=True)
            gap_downloads = st.columns(2)
            with gap_downloads[0]:
                st.download_button(
                    "Download full component review (CSV)",
                    data=component_gap_review_csv.read_bytes(),
                    file_name="daet_basud_component_gap_review.csv",
                    mime="text/csv",
                )
            with gap_downloads[1]:
                if component_gap_review_geojson.exists():
                    st.download_button(
                        "Download visual review leads (GeoJSON)",
                        data=component_gap_review_geojson.read_bytes(),
                        file_name="daet_basud_component_gap_review.geojson",
                        mime="application/geo+json",
                    )
        else:
            st.info("Component-gap review has not been generated yet.")
        st.metric("Road/path features in context layer", "2,018")
        st.metric("Raw candidate-graph components", "37")
        st.caption(
            "Counts describe the current OSM context layer and graph build. Components are review aids, "
            "not proof of disconnected real-world roads; all suggested links still need manual review."
        )
        road_edges = map_data["road_edges"]
        bridge_fields = {"bridge", "bridge_name", "lanes", "sidewalk"}
        if bridge_fields.issubset(road_edges.columns):
            bridge_rows = road_edges.loc[
                road_edges["edge_id"].astype(str).str.endswith("_F")
                & (
                    road_edges["bridge"].fillna("").astype(str).ne("")
                    | road_edges["bridge_name"].fillna("").astype(str).ne("")
                )
            ].drop_duplicates("osm_id")
            if not bridge_rows.empty:
                st.markdown("### Bridges and crossing tags")
                bridge_columns = {
                    "bridge_name": "Bridge name",
                    "name": "Road",
                    "highway": "OSM class",
                    "lanes": "Road lanes (OSM tag)",
                    "foot": "Foot access (OSM tag)",
                    "sidewalk": "Sidewalk (OSM tag)",
                    "layer": "Layer (grade separation)",
                    "osm_id": "OSM way ID",
                }
                for column in bridge_columns:
                    if column not in bridge_rows:
                        bridge_rows[column] = ""
                st.dataframe(
                    bridge_rows[list(bridge_columns)].rename(columns=bridge_columns),
                    use_container_width=True,
                    hide_index=True,
                )
                st.caption(
                    "These are source-map tags, not field confirmation. Lane count is not pedestrian capacity, "
                    "and a foot=yes tag does not verify safe crossing conditions or current bridge status."
                )
        if road_review_png.exists():
            st.image(road_review_png, caption="Daet–Basud OSM coverage · screening only", use_container_width=True)
        else:
            st.info("Regional road-review image is not available.")
        if road_review_pdf.exists():
            st.download_button(
                "Download road review (PDF)", data=road_review_pdf.read_bytes(),
                file_name="daet_basud_road_review.pdf", mime="application/pdf",
            )
        st.caption("© OpenStreetMap contributors. Road data are preliminary and not field-verified.")

    if explore_section == 'Printable map':
        st.markdown("### Static Gubat exposure map")
        st.caption("Printable QGIS layout export. The interactive map remains the main working view.")
        if map_preview_path.exists():
            st.image(map_preview_path, caption="Gubat tsunami exposure map", use_container_width=True)
        if map_pdf_path.exists():
            st.download_button(
                "Download Gubat exposure map (PDF)", data=map_pdf_path.read_bytes(),
                file_name="gubat_tsunami_exposure_map.pdf", mime="application/pdf",
            )

with results_col:
    with st.container(height=760, key="right_results_panel"):
        st.markdown("### Results")
        assigned_group_count = len(group_route_assignments)
        assigned_people_total = sum(int(group["group_size"]) for group in group_route_assignments)
        unassigned_group_count = sum(int(counts["groups"]) for counts in unassigned_by_origin.values())
        unassigned_people_total = sum(
            int(counts["network"] + counts["capacity"] + counts["allocation"] + counts["invalid"])
            for counts in unassigned_by_origin.values()
        )
        arrived_by_checkpoint = [
            group for group in group_route_assignments
            if float(group["arrival_min"]) <= float(planning_window)
        ]
        remaining_at_checkpoint = [
            group for group in group_route_assignments
            if float(group["arrival_min"]) > float(planning_window)
        ]
        checkpoint_people = sum(int(group["group_size"]) for group in arrived_by_checkpoint)
        remaining_checkpoint_people = sum(int(group["group_size"]) for group in remaining_at_checkpoint)
        last_assigned_arrival = max(
            (float(group["arrival_min"]) for group in group_route_assignments), default=None
        )
        st.markdown("#### Scenario completion summary")
        st.metric(
            f"Reached pins by {planning_window} min",
            f"{checkpoint_people:,} people",
            f"{len(arrived_by_checkpoint):,} of {len(synthetic_groups):,} groups",
        )
        st.metric(
            "Final arrival estimate",
            f"{last_assigned_arrival:.1f} min" if last_assigned_arrival is not None else "No route",
            f"{assigned_people_total:,} people · {assigned_group_count:,} groups assigned",
        )
        st.metric(
            f"Still en route at {planning_window} min",
            f"{remaining_checkpoint_people:,} people",
            f"{len(remaining_at_checkpoint):,} groups",
        )
        st.metric(
            "Unassigned",
            f"{unassigned_people_total:,} people",
            f"{unassigned_group_count:,} groups",
        )
        st.caption("Estimates use the selected routes, synthetic departures, and assumed walking speed. They are not confirmed safe evacuations or compared with tsunami arrival time.")
        if route_comparison_rows:
            with st.expander("Compare available road routes", expanded=False):
                st.caption(
                    "Each row forces the assigned groups for one origin–pin pair onto that candidate path, then replays the run while other groups keep their current paths. This compares modeled arrival and queue estimates under the same assumptions; it does not change the active simulation."
                )
                comparison_columns = [
                    "Origin area", "Pin", "Candidate route", "Roads on candidate", "Length (km)",
                    "Free-flow time (min)", "Projected last arrival (min)", "Difference vs current plan (min)",
                    "Maximum modeled queue (min)", "Difference vs fastest (min)",
                    "Currently used", "Currently assigned people", "Currently assigned groups",
                ]
                route_comparison_table = pd.DataFrame(route_comparison_rows)
                st.dataframe(
                    route_comparison_table[comparison_columns],
                    use_container_width=True, hide_index=True,
                )
                st.caption(
                    f"The route search considers up to {route_alternative_count} shortest distinct graph paths per connected origin–pin pair when alternate streets are enabled. Only roads tagged as walk-accessible and connected in the filtered OpenStreetMap pedestrian graph are eligible. Private/restricted, construction, motorway, or disconnected links can be excluded."
                )
        if group_route_assignments:
            arrival_events = pd.DataFrame([
                {
                    "minute": max(0, math.ceil(float(group["arrival_min"]))),
                    "people": int(group["group_size"]),
                }
                for group in group_route_assignments
            ]).groupby("minute", as_index=True)["people"].sum()
            chart_end_minute = max(int(arrival_events.index.max()), int(planning_window))
            arrival_curve = arrival_events.reindex(range(chart_end_minute + 1), fill_value=0).cumsum()
            with st.expander("Estimated arrivals over time", expanded=False):
                st.area_chart(arrival_curve, height=180)
                st.caption("Cumulative people by whole model minute. This chart shows route-model estimates, not tsunami timing or safety.")
        if destination_node_ids:
            st.write(f"Selected candidate receiving points: **{len(destination_node_ids)}**")
            st.caption("Pin headcount limits and origin shares are configured in **Map controls → Step 3**. These are scenario assumptions; pins are not confirmed shelters or approved safe areas.")
            st.dataframe(pd.DataFrame([
                    {"Candidate pin": index,
                     "Location": str(destination_pin_details.get(node_id, {}).get("name", "Selected road node")),
                     "Road graph node": node_id,
                     "Snap offset (m)": round(float(destination_pin_details.get(node_id, {}).get("snap_distance_m", 0)), 1),
                     "Maximum evacuees": int(st.session_state.get(f"receiving_capacity_{node_id}", 0))}
                for index, node_id in enumerate(destination_node_ids, start=1)
            ]), use_container_width=True, hide_index=True)
            st.markdown("**Capacity used in this scenario**")
            planned_capacity_rows = [
                row for row in destination_capacity_summary if row["Planned demand"] > 0
            ]
            planned_shortfall_total = sum(row["Planned shortfall"] for row in planned_capacity_rows)
            if planned_shortfall_total:
                demand_details = "; ".join(
                    f"Pin {row['Candidate pin']}: {row['Planned demand']:,} planned vs {row['Capacity entered']:,} capacity"
                    for row in planned_capacity_rows if row["Planned shortfall"] > 0
                )
                st.error(
                    f"Not enough receiving capacity for the configured shares: approximately "
                    f"{planned_shortfall_total:,} people exceed pin limits. {demand_details}. "
                    "Those people will remain unassigned unless you raise the limits, add another pin, or change the origin shares/evacuee totals."
                )
            capacity_blocked_people = sum(int(counts["capacity"]) for counts in unassigned_by_origin.values())
            if capacity_blocked_people:
                st.warning(
                    f"{capacity_blocked_people:,} people in groups could not be assigned because the configured pin capacities were reached. "
                    "Whole-group sizes can make the final count differ slightly from the planned shortfall above."
                )
            st.dataframe(
                pd.DataFrame(destination_capacity_summary)[[
                    "Candidate pin", "Planned demand", "Capacity entered", "Planned shortfall", "People assigned",
                    "Capacity remaining", "Capacity used (%)",
                ]],
                use_container_width=True,
                hide_index=True,
            )
            if pin_pair_routes:
                st.markdown("**Pin-to-pin road connection**")
                st.dataframe(
                    pd.DataFrame(pin_pair_routes)[[
                        "Pin pair", "Filtered graph connection", "Road path (km)", "Modeled walk time (min)"
                    ]],
                    use_container_width=True,
                    hide_index=True,
                )
                if any(pair["nodes"] for pair in pin_pair_routes):
                    st.caption(
                        "The teal line follows the shortest-distance path in the filtered OSM graph. "
                        "All links use one uniform assumed walking speed, so the speed control changes the time estimate, not the chosen path. "
                        "Missing access tags are treated as candidate links. Connectivity is not a reviewed or safe route."
                    )
                else:
                    st.warning("No selected pins are connected in the current filtered road graph, so no connecting line is drawn.")
            if origin_pin_connectivity_rows:
                st.markdown("**Origin-to-pin connectivity and planned shares**")
                st.dataframe(
                    pd.DataFrame(origin_pin_connectivity_rows)[[
                        "Origin area", "Candidate pin", "Planned share (%)", "Connectivity",
                    ]],
                    use_container_width=True,
                    hide_index=True,
                )
                disconnected_rows = [
                    row for row in origin_pin_connectivity_rows
                    if row["Connectivity"] == "Not connected in filtered graph"
                    and row["Closest graph-node gap (m)"] is not None
                ]
                if disconnected_rows:
                    st.markdown("**Disconnected pairs · nearest mapped endpoints for review**")
                    st.dataframe(pd.DataFrame(disconnected_rows)[[
                        "Origin area", "Candidate pin", "Closest graph-node gap (m)",
                        "Closest origin-side node ID", "Closest origin-side node", "Origin-side mapped road(s)",
                        "Closest pin-side node ID", "Closest pin-side node", "Pin-side mapped road(s)",
                    ]], use_container_width=True, hide_index=True)
                st.caption(
                    "A planned share is only allocatable when the origin and pin are connected in the filtered graph. "
                    "Nearest endpoints and gaps are screening diagnostics to locate a review area; they do not establish a real-world road connection or route safety."
                )
            if route_assignments:
                assigned_people = sum(item["people"] for item in route_assignments)
                assigned_groups = sum(item["groups"] for item in route_assignments)
                st.success(f"Assigned {assigned_people:,} people in {assigned_groups:,} groups across the candidate paths.")
                route_table = pd.DataFrame([{
                    "Origin area": item["origin"],
                    "People assigned": item["people"],
                    "Groups": item["groups"],
                    "Assigned candidate pin": destination_node_ids.index(item["destination_node_id"]) + 1,
                    "OSM road types": ", ".join(sorted({
                        str(routing_graph[a][b].get("highway", "unknown"))
                        for a, b in zip(item["nodes"], item["nodes"][1:])
                    })),
                    "Configured origin share (%)": int(origin_pin_shares.get(item["zone_id"], {}).get(item["destination_node_id"], 0)),
                    "Actual origin share (%)": round(item["people"] / max(int(zone_summary.loc[zone_summary["zone_id"].astype(str) == item["zone_id"], "people"].iloc[0]), 1) * 100, 1),
                    "Estimated walk + queue time (min)": round(item["time_min"], 1),
                    "Maximum estimated queue (min)": round(item["queue_min"], 1),
                    "Path length (km)": round(item["length_m"] / 1000, 2),
                    "Estimated mapped exposure (m)": round(item["mapped_exposure_m"], 1),
                    "OSM road names": "; ".join(item["named_roads"]) or "No names recorded",
                } for item in route_assignments])
                st.dataframe(route_table, use_container_width=True, hide_index=True)
                st.markdown("**Road use in this run**")
                st.caption(
                    "Routes can favor paths with less modeled queueing when alternate streets are enabled. Capacity uses the assumed effective width and pedestrian flow rate from Step 4; replace these assumptions with measured local widths and bottlenecks before operational use."
                )
                if road_usage_rows:
                    road_usage_table = pd.DataFrame(road_usage_rows).head(20)
                    road_usage_table["Mapped length (km)"] = road_usage_table["Mapped length (km)"].round(2)
                    road_usage_table["Assumed capacity (people/min)"] = road_usage_table["Assumed capacity (people/min)"].round(1)
                    road_usage_table["Maximum modeled queue (min)"] = road_usage_table["Maximum modeled queue (min)"].round(1)
                    st.dataframe(road_usage_table, use_container_width=True, hide_index=True)
                hazard_rows = [
                    {"Origin area": item["origin"], "Candidate pin": destination_node_ids.index(item["destination_node_id"]) + 1,
                     "Static depth class": depth_class, "Sampled path length in polygon (m)": round(distance_m, 1)}
                    for item in route_assignments
                    for depth_class, distance_m in sorted(item["hazard_overlap_m_by_class"].items())
                ]
                st.markdown("**Approximate overlap with static inundation classes**")
                if hazard_rows:
                    st.dataframe(pd.DataFrame(hazard_rows), use_container_width=True, hide_index=True)
                else:
                    st.info("No sampled overlap with the available static inundation polygons was found on these paths.")
            if unrouted_origins:
                st.warning("Some synthetic groups remain unassigned. The breakdown below separates graph disconnection, pin capacity, planned-share limits, and invalid shares.")
                st.dataframe(
                    pd.DataFrame(unrouted_origins)[[
                        "Origin area", "People not assigned", "No connected pin",
                        "Pin capacity reached", "Share target reached", "Invalid shares",
                    ]],
                    use_container_width=True,
                    hide_index=True,
                )
                st.caption("Component IDs, node counts, and closest node gaps describe the exported graph only. They are review leads and do not identify a safe shortcut or justify drawing a connector.")
            if selected_destination_node_id and selected_destination_node_id not in destination_node_ids:
                st.caption("A road node is staged on the map but has not been added to the receiving-points list yet.")
            st.caption(
                "Pin limits are total receiving headcounts. Road people-per-minute capacity and queueing are estimated from editable effective-width and pedestrian-flow assumptions, not field-measured conditions. The static hazard overlay has no water-arrival times, so these are not confirmed safe evacuations."
            )
