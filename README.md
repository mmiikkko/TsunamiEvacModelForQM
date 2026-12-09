# Tsunami evacuation planning prototype

An early, local web prototype for comparing evacuation scenarios. It is designed so the model and interface can be started with synthetic example data, then updated as verified Barangay Gubat data becomes available.

See [ROADMAP.md](ROADMAP.md) for the agreed study extent, pending data decisions, implementation stages, and next actions.
The staged plan for a coupled tsunami-and-evacuation replay is in [TSUNAMI_SIMULATION_PLAN.md](TSUNAMI_SIMULATION_PLAN.md). Evacuation group playback is enabled by default when groups have assigned paths. Tsunami depth polygons remain static because the bundled client layer has no time steps or shoreline arrival times; a real coupled replay requires sourced, time-dependent model output.
Use [`data/tsunami_time_series_data_contract.md`](data/tsunami_time_series_data_contract.md) and [`data/tsunami_scenario_manifest_template.csv`](data/tsunami_scenario_manifest_template.csv) to prepare and review incoming time-dependent model output.
[`data/tsunami_time_series_request_template.md`](data/tsunami_time_series_request_template.md) contains an unsent request draft for the needed source data.
`tsunami_scenarios.py` checks manifest metadata and time-frame GeoPackages before scenarios appear in the app; this is a structural intake check, not scientific validation.

## Current geographic-data milestone

The project includes a preliminary Daet boundary and OSM road/path clip: `data/daet_barangays.gpkg` (25 barangays), `data/daet_boundary.gpkg` (one dissolved outline), and `data/daet_roads.gpkg` (1,102 features). A broader screening extent is also available in `data/daet_basud_barangays.gpkg` (25 Daet + 29 Basud barangays), `data/daet_basud_boundary.gpkg` (one dissolved outline), and `data/daet_basud_roads.gpkg` (1,551 features). For graph preparation, `data/daet_basud_roads_context_100m.gpkg` preserves the original 1,551 clipped geometries and adds mapped road extensions within a 100 m buffer around the unchanged Daet–Basud boundary (2,018 features total). These are road-context geometries, not boundary changes or a validated evacuation corridor, and do not imply that a Basud shelter has been confirmed. Attribute coverage and source limitations are documented in [`data/daet_roads_audit.md`](data/daet_roads_audit.md); the updated vertex-connectivity screen is in [`data/daet_basud_connectivity_audit.md`](data/daet_basud_connectivity_audit.md). The current graph has 37 raw vertex-connected components; the refreshed QGIS navigation index is `data/daet_basud_component_review.csv`, and nearest inter-component review candidates are listed in `data/daet_basud_component_gap_review.csv` with the closest 100 indicators in the GeoJSON of the same name. All 37 components and all gap candidates remain unreviewed. The overview map is `output/daet_basud_road_review.png` and [QGIS review steps](data/daet_basud_review_instructions.md) explain how to inspect the lines without treating components or proximity indicators as approved routes.

The interactive GIS map in `app.py` reads the Gubat hazard/boundary GeoPackages and the Daet–Basud candidate road graph, with selectable extents, layer visibility, origin anchors, and a map-pin route-screening workflow. The separate R1–R12 demo tables still use a schematic network, and their node coordinates are not real Gubat locations. The QGIS export `gubat_tsunami_exposure_map_preview.png` with PDF `gubat_tsunami_exposure_map.pdf` remains a printable/downloadable reference.

A preliminary vertex-based graph has now been exported from `data/daet_basud_roads_context_100m.gpkg` to `data/daet_basud_network_nodes.csv` and `data/daet_basud_network_edges.csv` using `data/build_osm_road_graph.py`. It preserves OSM names/refs and access/bridge tags where present and creates walking links in both directions. This is a candidate graph for review, not a validated connected route network: it currently has 13,319 vertices, 14,061 physical vertex-to-vertex segments, and 37 geometry-connected components. Daet Bridge 1 and its mapped approaches are in the largest raw component; the Gubat named-origin candidates also fall in that component after the context extension. Road crossings, pedestrian access, barriers, grade separation, and local continuity still need review. The graph has not replaced the separate schematic R1–R12 demo calculations. The client says there is no definite official evacuation location; schools, SM, or other client-suggested places may be assessed as **candidate receiving areas** for scenario comparisons, but permission/use, access, and usable capacity must be recorded as confirmed, provisional, or unknown. They must not be described as official shelters or verified safe sites without evidence. Any assumed capacities must be clearly labeled.

The app also includes a separate Daet–Basud road-coverage review panel using `output/daet_basud_road_review.png` and its PDF download. That map is for visual screening only; it is not the routing network used in the calculations. The app continues to use synthetic scenario inputs until routing, georeferenced population origins, candidate receiving-area locations and access, capacity evidence or labeled assumptions, and local review work are completed.

The Gubat origin anchors also have a reproducible proximity/component screen generated by `data/audit_origin_access.py` and saved as `data/origin_access_review.csv`. It reports anchor-to-road-line distance separately from anchor-to-candidate-node distance, OSM feature tags, and raw graph components. With the new 100 m road context, Roseville is 65.8 m from its nearest mapped road geometry and 163.0 m from its selected graph node; Cleofe Ecology Village is 13.4 m from a mapped line (38.3 m from its selected graph node); Mandulongan is 24.6 m from a mapped line (25.1 m from its selected node). All three nodes are in component C001 (12,714 vertices). Every row remains `REVIEW_REQUIRED`: these straight-line measurements do not confirm an entrance, usable pedestrian connector, crossing, or route. The app's Road coverage panel shows and offers this report for download.

The current walking-route assumptions and OSM tag coverage are documented in [`data/route_model_assumptions.md`](data/route_model_assumptions.md). Routes minimize distance because every included link uses one uniform assumed walking speed (1.15 m/s multiplied by the user setting); changing that speed changes modeled times but not the selected path. Access-tag exclusions and unknown-tag handling are screening rules, not proof of pedestrian access.

## Important scope note

The included network and population are **synthetic demonstration data**, not measurements or official recommendations for Barangay Gubat. The prototype models movement over a sample road graph. Gubat uses its clipped tsunami depth layer; the Daet map extent uses the broader original client layer and shows the full Daet boundary, with inundation marked only where the source has polygons. It does not simulate tsunami generation, wave propagation, timed inundation, warning issuance, or real-time navigation. Do not use its sample outputs for emergency decisions. Confirm the hazard source and review assumptions with the Barangay and Daet MDRRMO before interpreting results.

## Client-provided GIS and planning inputs

- `tsunamishp/tsunami.*` is a polygon shapefile bundle with six inundation-depth classes and a WGS 84 / EPSG:4326 coordinate reference system. The client defines inundation depth as the vertical distance from ground surface to the top of accumulated water. Treat this as a static hazard extent/depth layer, not a time series or wave-motion simulation. Overlay it with verified roads, house points, and candidate destinations; exclude mapped inundated segments/sites only according to the scenario and an authorized hazard interpretation.
- The client clarified that “length of the tsunami” means its **inundation distance/extent**. That layer supports hazard-zone and route screening. It does not provide wave-arrival time or hazard duration; do not use it to claim a timed “beat the wave” result.
- Population privacy: do not collect or model person counts at individual household/building points. The project-provided `2024 CBMS Total Population.xlsx` contains a Gubat barangay aggregate (6,502 household members and 1,680 responding households); it is recorded in `data/origin_zones.csv` for planning-level use only. Confirm the table's reference period, definitions, and permitted use with the provider. If a finer origin breakdown is later approved, use safely aggregated zones (for example, sufficiently large purok/grid areas) and suppress small cells; never back-allocate totals to identifiable houses. A barangay total alone cannot identify each resident's starting point, so use one clearly labeled representative zone/access point until a vetted aggregate is available.
- OpenStreetMap can provide a starting pedestrian and road network. Verify connectivity, pedestrian access, road width, sidewalks, gates, and closures with field observation and local officials; OSM coverage is community mapped and should not be presented as exact without validation. Attribute “© OpenStreetMap contributors” and follow the ODbL terms when using its data.

## Evacuation-network study extent

The client recommends evaluating evacuation movement beyond Barangay Gubat, toward southern Daet and potentially Basud. The exposure map may remain focused on Gubat, while the evacuation-network analysis should cover the connected road corridors and candidate receiving areas. The client has clarified there is no definite official evacuation location; schools or SM are examples of places that could be considered during or after a disaster. Treat specific sites as scenario candidates only, and show their intended use, access, safety basis, and capacity as unknown unless a responsible source confirms them. A Camarines Norte OpenStreetMap roads GeoPackage is available at `data/raw/osm_camarines_norte_roads.gpkg` (5,276 line features, EPSG:4326; dataset metadata timestamp 2026-10-16). It is a preliminary network source, not an authoritative or field-verified route inventory.

## Provisional client assumptions to review

These are scenario inputs pending confirmation, not validated local measurements:

- Household size: test a 5-10 person range using MPDO/PSA aggregate distributions when available. Do not infer exact household sizes from the barangay total.
- Vehicle access: the one-vehicle-per-family statement is an assumption to check. Ask for aggregate vehicle ownership/availability, driver availability, vehicle seats, and pickup/boarding arrangements before modeling vehicle evacuation.
- Shelter space: the Sphere Handbook 2018 shelter guidance states a minimum 3.5 m² living space per person in the relevant warm-climate guidance, excluding cooking, bathing, and sanitation areas. The client's 2.5 m²/person assumption is different and must not be labelled the Sphere minimum. Keep both as clearly named scenarios only if advisers and responsible local authorities approve the comparison. At 3.5 m²/person, 50 people require 175 m² of usable covered living area; at 2.5 m²/person, 50 require 125 m². Actual safe capacity must also account for usable area, facility condition, access/egress, and applicable local requirements. A blanket “50 people per room” assumption needs room-by-room confirmation.

The geographic scenario setup follows one guided sequence in the fixed **Map controls** dock:

1. **Map pins:** add receiving pins from road nodes or named building/place search. You may also add named origin-area anchors in this step; use **Next** when at least one receiving pin is set.
2. **People and origins:** choose named areas, set the run-wide cap and each area's assumed evacuee count, then set group-size and departure randomness.
3. **Allocation and limits:** set each pin's maximum headcount, then assign each origin's population share across pins. Combined pin limits below total demand produce an explicit shortfall warning; leftover shares remain unassigned.
4. **Run simulation:** review route and timing assumptions, then press **Start simulation**. Use the map's playback timeline to view synthetic group movement and read estimated arrivals, capacity limits, and unassigned people in the **right-side Results** panel.

The source population aggregate currently available is Gubat (6,502, subject to confirmation of workbook definitions/reference period). Daet, Basud, roadside, and finer-area counts are user assumptions until approved aggregates are supplied. Synthetic groups do not represent household locations. Candidate pins are not verified shelters or safe areas. Pin limits are receiving headcounts, not road throughput; the app does not compute people-per-minute road capacity or queues. Static inundation polygons have no water-arrival timing, so route arrivals are not confirmed safe evacuations.

## Start locally

Requires Python 3.10 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

The app opens in a browser on the same computer. The sample scenario is ready to explore. You can edit the CSV files in `data/` and reload the page.

## Data files

Two large GIS inputs are intentionally kept outside version control to stay within GitHub's per-file size limit: `Geottaged Population of Gubat_modified.tif` in the project root and the `data/raw/elum2025_cmn_r05.*` shapefile bundle. They remain on the original workstation but must be obtained separately and placed at those paths when setting up a fresh clone. The rest of the project files do not include those datasets.

- `data/nodes.csv`: graph nodes with a stable `node_id`, display name, and local `x`,`y` coordinates. Coordinates are schematic in the sample. For real GIS data use longitude/latitude and choose one consistent coordinate reference system; the present graph display only uses relative positions.
- `data/roads.csv`: directed road/path segments (`from_node`, `to_node`) with length in meters, width in meters, and pedestrian capacity in people per minute. Add a reverse row if movement is allowed both ways.
- `data/daet_basud_roads_context_100m.gpkg`: separate road-only 100 m context around the unchanged Daet–Basud boundary; it keeps the original clipped lines and adds regional OSM line extensions. The app graph uses this layer.
- `data/daet_basud_network_nodes.csv` and `data/daet_basud_network_edges.csv`: preliminary vertex graph generated from the road-context GeoPackage. Edge records retain OSM way IDs, name/ref (when available), road class, access tags, bridge name/type, layer, lane count, sidewalk, construction, and length; walking edges are represented in both directions. Lane count is road metadata, not pedestrian capacity. The graph is still unreviewed for real crossings, pedestrian access, barriers, grade separation, or route safety; it is not the R1–R12 demo calculation network.
- `data/origins.csv`: currently synthetic origin node, estimated population, group label, and free-flow walking speed in meters per second. It still drives the schematic demo calculations. `data/origin_zones.csv` records the provisional Gubat barangay aggregate used as the upper bound for the app's scenario-wide evacuee cap. Use aggregate zones with representative access nodes only, and never include person-level counts tied to household/building locations.
- `data/origin_zone_candidates.csv`: public named-place anchors for candidate Gubat residential origins, with Del Rosario marked out of scope for the Gubat total. The app's area caps are user-entered assumptions, not observed area counts.
- `scenario_generation.py`: creates reproducible anonymous group-size and departure-time draws. The app creates groups separately for each selected origin's user-entered amount, attaches them to that origin's candidate road-graph node, and assigns whole groups toward user-configured origin-to-pin shares subject to connectivity and entered pin headcount limits. Ties among eligible pins favor the faster free-flow path. It does not model destination service rates, road queues, or balanced/fair allocation. Anchors are not household locations, official boundaries, observed population density, or validated access points.
- `data/shelters.csv`: destination node and estimated capacity in people.
- `data/scenario.csv`: scenario label and departure delay in minutes. Additional scenario controls are available in the app.

Every ID in roads, origins, and shelters must match an ID in `nodes.csv`. Values must be nonnegative; road length, width, capacity, speed, and shelter capacity must be positive. Keep a record of each data source, geographic coverage, resolution, confidence, license, and usage restrictions in `data/data_sources.csv`.

## Current model behavior

The geographic scenario assigns anonymous synthetic groups to user-selected candidate receiving pins along shortest free-flow paths in the current unreviewed OSM graph. After the user presses **Start simulation**, the default-enabled map playback animates those groups along the assigned paths using the configured uniform assumed walking speed and sampled departure times; the user then presses Play on the map timeline. It is a screening visualization: groups are aggregate synthetic units, not actual people; it does not model congestion, group interaction, crossings, road safety, tsunami arrival, or changing inundation. Groups that could not be assigned to a path do not move. The separate R1–R12 demonstration still drives its own schematic route tables and queue estimates.

## Suggested next improvements

1. Clip and inspect the available road network for the Gubat–southern Daet–potential Basud corridor; verify pedestrian access, connectivity, bridges, sidewalks, closures, and candidate receiving sites with the client and local authorities.
2. Ask the client and relevant local offices which candidate receiving areas (for example, named schools or SM sites) should be compared in scenarios. Verify location, access, permission/intended use, and any usable-capacity evidence; preserve unknowns and do not label candidates as official shelters. Confirm local evacuation plans and official hazard interpretations with the Barangay, Daet MDRRMO, Basud representatives as relevant, and PHIVOLCS.
3. Replace the schematic network and synthetic populations, keeping an untouched copy of every source dataset.
4. Add validated assumptions and uncertainty ranges for walking speeds, departure delay, assistance, road capacity, and warning time.
5. Compare baseline routes and carefully defined alternatives; ask local officials to review the assumptions and outputs.
6. If traffic interactions become essential, evaluate adding SUMO. Display supplied inundation polygons as a separate sourced hazard layer rather than implying this evacuation model generated them.

## Geographic road-load spreading

The geographic route planner can compare up to three mapped OSM paths for each origin/pin pair. With **Spread groups across alternate roads** enabled, it assigns groups in departure order and gives later groups a tunable preference for paths that share fewer previously assigned people. Mapped residential streets, service roads, footways, paths, and other pedestrian-allowed OSM classes can be used when they connect the selected points. Route lines get thicker as more scenario people are assigned to that path; the **Results → Road use in this run** table lists mapped ways with the busiest per-segment total.

This is a route-spreading heuristic. The score weight is not a people-per-minute measurement, the road-use totals cover the full scenario rather than simultaneous traffic, and the travel-time estimates remain free-flow. No `width` values are tagged in the current road extract, so the app cannot yet enforce a measured maximum flow, predict queues, or certify that a narrow lane can carry its assigned groups. Those limits need field-reviewed usable widths/bottlenecks and locally agreed flow assumptions.

## Project layout

- `app.py`: Streamlit interface and interactive scenario controls
- `simulation.py`: routing and simplified evacuation calculations
- `data/`: replaceable CSV inputs; sample values are synthetic
- `requirements.txt`: Python dependencies

## Fixed map controls

The left sidebar contains **Explore details**, selected from its menu (Start here, People, R1–R12 demo, Data & limits, Road coverage, and Printable map). Simulation output stays in the dedicated **right-side Results** panel. The fixed, collapsible **Map controls** dock holds the full four-step scenario workflow as well as map search and layer controls. Follow its **Next** buttons in order: add receiving pins and origin anchors, set people/origins, set capacities and origin shares, then review assumptions and press **Start simulation**. For a road-node pin, choose *Receiving pin* then press **Add Receiving Pin**; the dock closes for map selection. Click a teal road node, reopen the dock, and press **Confirm**. To add a new origin, choose *Origin area*, press **Add Origin Area**, click a teal node, name the area, and press **Confirm**. For a building pin, search for a named building/place, select its result, and press **Add Receiving Pin** to stage it. Reopen the dock and press **Confirm**. The marker is placed on the building while routing uses the nearest graph node; its straight-line offset is not a verified entrance or route. During playback the map timeline remains visible; close the dock to see more of the map.
