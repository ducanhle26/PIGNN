"""
PMU Grid Topology Module
=========================
Builds, persists, and queries a NetworkX graph of the SPP power grid
from the PMUs sheet of "AI SUSTEIN PMU Data Supplement.xlsx".

Nodes = substations, edges = transmission lines/connections.
Two edge-inference methods: shared SectionID and terminal naming patterns.

Usage:
    # Build from scratch
    G = build_topology("AI SUSTEIN PMU Data Supplement.xlsx")
    save_topology(G, ".")

    # Load from disk
    G = load_topology(".")

    # Query
    neighbors = get_neighbors(G, "Woodward EHV", n_hops=2)
    term_ids = get_disturbance_terminals(G, section_id=1620)
"""

import json
import math
import os
import pickle
import re
from collections import defaultdict

import networkx as nx
import openpyxl


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_EXCEL_DEFAULT = "AI SUSTEIN PMU Data Supplement.xlsx"
_PKL_FILE = "topology.pkl"
_GML_FILE = "topology.graphml"
_SECTIONS_FILE = "topology_sections.json"
_TERMINALS_FILE = "topology_terminals.json"

# Data-quality fixes
_KETCH_FIX = {"lat": 35.7, "lon": -97.5}  # swap correction
_BUS_NAME_FIXES = {
    "Russet": "Russett",
    "FIve Tribes": "Five Tribes",
}

# Terminal-name → substation-name aliases (for names that differ in terminal
# naming convention vs. the Substation column)
_SUB_NAME_ALIASES = {
    "38th Street": "38th St",
    "38th": "38th St",
    "South 4th Street": "South 4th",
    "South 4th St": "South 4th",
    "HLS": "Horseshoe Lake",
    "Forest Hill": "Forest Hills",
    "Pennsylvania": "Penn",
    "SouthGate": "Southgate",
    "Mcclain": "McClain",
    "SE15": "Tinker 5",  # Draper-SE15/Tinker 5
    "CWC": "Cow Creek",  # Northwest-CWC/Ketch
    "Ft Gibson": "Fort Smith",  # nearest major substation
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two points in km."""
    R = 6371.0
    lat1, lon1, lat2, lon2 = (math.radians(v) for v in (lat1, lon1, lat2, lon2))
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return R * 2 * math.asin(math.sqrt(a))


def _strip_terminal_suffix(name):
    """Remove trailing line/circuit/unit descriptors from a substation name."""
    name = re.sub(
        r"\s+(Line|Ckt|Circuit|Xfmr|Transformer|Cap|Bank|Unit|Tap|Int|Interconnect|SS)\s*[#]?\d*\s*$",
        "", name, flags=re.IGNORECASE
    ).strip()
    # Strip trailing bare numbers (" 1", " 2") but NOT if the whole name is numeric-ish
    name = re.sub(r"\s+\d+$", "", name).strip()
    # Strip trailing asterisks (e.g., "Thunder Ranch Wind*")
    name = name.rstrip("*").strip()
    return name


def _parse_terminal_endpoints(terminal_name):
    """Extract remote substation names from a terminal name.

    Handles patterns:
        "SubA-SubB"              → [SubB]
        "SubA-SubB Line 1"      → [SubB]
        "SubA-SubB/SubC"         → [SubB, SubC]  (T-tapped line)
        "SubA Unit 1"            → []  (generator/transformer, no link)
        "SubA Transformer 5"     → []

    Returns list of remote substation name strings (raw, before alias resolution).
    """
    if "-" not in terminal_name:
        return []
    # Ignore names that look like transformers with voltage specs
    if re.search(r"\(\d+.*kV\)", terminal_name):
        return []
    # Split on the first " - " or "-" (but " - " with spaces is a cause separator,
    # here terminal names use "-" without surrounding spaces usually, but "Draper - SE15"
    # exists). Use first dash.
    parts = terminal_name.split("-", 1)
    if len(parts) != 2:
        return []
    remainder = parts[1].strip()
    remainder = _strip_terminal_suffix(remainder)
    if not remainder:
        return []
    # Handle T-tap: "SubB/SubC" — split on /
    remotes = [r.strip() for r in remainder.split("/") if r.strip()]
    # Apply suffix stripping to each remote name individually
    remotes = [_strip_terminal_suffix(r) for r in remotes]
    return [r for r in remotes if r]


def _safe_float(val):
    """Convert to float, return None on failure."""
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _safe_int(val):
    """Convert to int, return None on failure."""
    if val is None:
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None


def _fix_coords(substation, lat, lon):
    """Apply known coordinate fixes."""
    if substation == "Ketch" and lat is not None and lon is not None:
        # Ketch has lat/lon swapped in source data
        if lat < 0:  # longitude was put in lat field
            return _KETCH_FIX["lat"], _KETCH_FIX["lon"]
    return lat, lon


def _fix_bus_name(name):
    """Normalize known SPP Bus Name typos."""
    if name is None:
        return None
    name = str(name).strip()
    return _BUS_NAME_FIXES.get(name, name)


# ---------------------------------------------------------------------------
# Core: parse Excel → raw records
# ---------------------------------------------------------------------------

def _parse_pmu_sheet(excel_path):
    """Parse PMUs sheet into list of dicts (one per valid row)."""
    wb = openpyxl.load_workbook(excel_path, read_only=True, data_only=True)
    ws = wb["PMUs"]

    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    # First row is header
    header = [str(h).strip() if h else f"col_{i}" for i, h in enumerate(rows[0])]

    records = []
    for row in rows[1:]:
        # Skip empty/padding rows
        if not row or row[0] is None:
            continue
        rec = dict(zip(header, row))

        term_id = _safe_int(rec.get("TermID"))
        if term_id is None:
            continue

        section_id = _safe_int(rec.get("SectionID"))
        lat = _safe_float(rec.get("Latitude"))
        lon = _safe_float(rec.get("Longitude"))
        voltage_raw = _safe_float(rec.get("Voltage"))
        # Excel stores voltage in Volts (e.g. 345000); convert to kV
        voltage = voltage_raw / 1000.0 if voltage_raw and voltage_raw >= 1000 else voltage_raw
        substation = str(rec.get("Substation", "")).strip()
        terminal = str(rec.get("Terminal", "")).strip()
        pmu_type = str(rec.get("PMU Type", "")).strip() if rec.get("PMU Type") else None
        bus_name = _fix_bus_name(rec.get("SPP Bus Name"))
        bus_number = _safe_int(rec.get("SPP Bus Number"))

        lat, lon = _fix_coords(substation, lat, lon)

        records.append({
            "term_id": term_id,
            "terminal": terminal,
            "substation": substation,
            "section_id": section_id,
            "voltage": voltage,
            "lat": lat,
            "lon": lon,
            "pmu_type": pmu_type,
            "bus_name": bus_name,
            "bus_number": bus_number,
        })

    return records


# ---------------------------------------------------------------------------
# Core: build graph
# ---------------------------------------------------------------------------

def build_topology(excel_path=None):
    """Build the substation topology graph from the PMUs Excel sheet.

    Parameters
    ----------
    excel_path : str or path-like
        Path to "AI SUSTEIN PMU Data Supplement.xlsx".
        Defaults to the file in the same directory as this module.

    Returns
    -------
    nx.Graph with substation nodes and transmission-line edges, plus
    graph-level 'section_index' and 'terminal_index' attributes.
    """
    if excel_path is None:
        excel_path = os.path.join(os.path.dirname(__file__) or ".", _EXCEL_DEFAULT)

    records = _parse_pmu_sheet(excel_path)

    # ------------------------------------------------------------------
    # 1. Aggregate by substation (→ nodes)
    # ------------------------------------------------------------------
    sub_data = defaultdict(lambda: {
        "lats": [], "lons": [],
        "voltage_levels": set(),
        "terminal_ids": [],
        "terminals": [],
        "section_ids": set(),
        "pmu_types": set(),
        "bus_names": set(),
        "bus_numbers": set(),
    })

    for r in records:
        s = sub_data[r["substation"]]
        if r["lat"] is not None:
            s["lats"].append(r["lat"])
        if r["lon"] is not None:
            s["lons"].append(r["lon"])
        if r["voltage"] is not None and r["voltage"] > 0:
            s["voltage_levels"].add(int(r["voltage"]))
        s["terminal_ids"].append(r["term_id"])
        s["terminals"].append(r["terminal"])
        if r["section_id"] is not None:
            s["section_ids"].add(r["section_id"])
        if r["pmu_type"]:
            s["pmu_types"].add(r["pmu_type"])
        if r["bus_name"]:
            s["bus_names"].add(r["bus_name"])
        if r["bus_number"] is not None:
            s["bus_numbers"].add(r["bus_number"])

    # ------------------------------------------------------------------
    # 2. Build section index: SectionID → {substations, terminals, ...}
    # ------------------------------------------------------------------
    section_index = defaultdict(lambda: {
        "substations": set(),
        "terminals": [],
        "terminal_ids": [],
        "voltage": set(),
    })
    for r in records:
        sid = r["section_id"]
        if sid is None:
            continue
        si = section_index[sid]
        si["substations"].add(r["substation"])
        si["terminals"].append(r["terminal"])
        si["terminal_ids"].append(r["term_id"])
        if r["voltage"] is not None and r["voltage"] > 0:
            si["voltage"].add(int(r["voltage"]))

    # ------------------------------------------------------------------
    # 3. Build terminal index: TermID → metadata
    # ------------------------------------------------------------------
    terminal_index = {}
    for r in records:
        terminal_index[r["term_id"]] = {
            "terminal_name": r["terminal"],
            "substation": r["substation"],
            "section_id": r["section_id"],
            "voltage": int(r["voltage"]) if r["voltage"] and r["voltage"] > 0 else None,
            "pmu_type": r["pmu_type"],
            "lat": r["lat"],
            "lon": r["lon"],
            "bus_name": r["bus_name"],
            "bus_number": r["bus_number"],
        }

    # ------------------------------------------------------------------
    # 4. Create graph, add nodes
    # ------------------------------------------------------------------
    G = nx.Graph()

    for sub_name, sd in sub_data.items():
        lat = sum(sd["lats"]) / len(sd["lats"]) if sd["lats"] else None
        lon = sum(sd["lons"]) / len(sd["lons"]) if sd["lons"] else None
        G.add_node(sub_name,
                    name=sub_name,
                    lat=lat,
                    lon=lon,
                    voltage_levels=sorted(sd["voltage_levels"]),
                    terminal_ids=sorted(sd["terminal_ids"]),
                    terminals=sd["terminals"],
                    section_ids=sorted(sd["section_ids"]),
                    pmu_types=sorted(sd["pmu_types"]),
                    bus_names=sorted(sd["bus_names"]),
                    bus_numbers=sorted(sd["bus_numbers"]),
                    num_terminals=len(sd["terminal_ids"]),
                    num_sections=len(sd["section_ids"]),
                    )

    # ------------------------------------------------------------------
    # 5. Infer edges — Method 1: shared SectionID
    # ------------------------------------------------------------------
    edges_shared = {}  # (subA, subB) → edge data
    for sid, si in section_index.items():
        if sid == 0:
            continue  # skip catch-all bucket
        subs = sorted(si["substations"])
        if len(subs) < 2:
            continue
        # Create edges for all pairs in this section
        for i in range(len(subs)):
            for j in range(i + 1, len(subs)):
                key = tuple(sorted((subs[i], subs[j])))
                if key not in edges_shared:
                    edges_shared[key] = {
                        "section_ids": set(),
                        "voltage_kv": set(),
                        "terminals": [],
                    }
                edges_shared[key]["section_ids"].add(sid)
                edges_shared[key]["voltage_kv"].update(si["voltage"])
                edges_shared[key]["terminals"].extend(si["terminals"])

    # ------------------------------------------------------------------
    # 6. Infer edges — Method 2: terminal naming
    # ------------------------------------------------------------------
    # Build a mapping of known substation names for matching
    known_subs = set(sub_data.keys())
    # Case-insensitive lookup
    sub_lower = {s.lower(): s for s in known_subs}
    # Add aliases
    for alias, canonical in _SUB_NAME_ALIASES.items():
        if canonical in known_subs:
            sub_lower[alias.lower()] = canonical

    def _resolve_sub_name(raw_name):
        """Resolve a raw substation name to a known substation, or None."""
        if raw_name in known_subs:
            return raw_name
        if raw_name.lower() in sub_lower:
            return sub_lower[raw_name.lower()]
        # Try prefix matching (e.g., "Woodward" matching "Woodward EHV")
        candidates = [s for s in known_subs if s.lower().startswith(raw_name.lower())
                      or raw_name.lower().startswith(s.lower())]
        if len(candidates) == 1:
            return candidates[0]
        return None

    edges_named = {}  # (subA, subB) → edge data
    for r in records:
        remotes = _parse_terminal_endpoints(r["terminal"])
        if not remotes:
            continue
        host_sub = r["substation"]

        for remote_raw in remotes:
            remote_sub = _resolve_sub_name(remote_raw)
            if remote_sub is None or remote_sub == host_sub:
                continue

            key = tuple(sorted((host_sub, remote_sub)))
            if key not in edges_named:
                edges_named[key] = {
                    "section_ids": set(),
                    "voltage_kv": set(),
                    "terminals": [],
                }
            if r["section_id"] is not None and r["section_id"] != 0:
                edges_named[key]["section_ids"].add(r["section_id"])
            if r["voltage"] is not None and r["voltage"] > 0:
                edges_named[key]["voltage_kv"].add(int(r["voltage"]))
            edges_named[key]["terminals"].append(r["terminal"])

    # ------------------------------------------------------------------
    # 7. Merge edges and add to graph
    # ------------------------------------------------------------------
    all_edge_keys = set(edges_shared.keys()) | set(edges_named.keys())

    for key in all_edge_keys:
        sub_a, sub_b = key
        in_shared = key in edges_shared
        in_named = key in edges_named

        if in_shared and in_named:
            source = "both"
        elif in_shared:
            source = "shared_section"
        else:
            source = "terminal_name"

        section_ids = set()
        voltage_kv = set()
        terminals = []

        if in_shared:
            section_ids |= edges_shared[key]["section_ids"]
            voltage_kv |= edges_shared[key]["voltage_kv"]
            terminals.extend(edges_shared[key]["terminals"])
        if in_named:
            section_ids |= edges_named[key]["section_ids"]
            voltage_kv |= edges_named[key]["voltage_kv"]
            terminals.extend(edges_named[key]["terminals"])

        # Deduplicate terminals list
        terminals = sorted(set(terminals))

        # Compute distance if coordinates available
        dist = None
        if sub_a in G.nodes and sub_b in G.nodes:
            lat_a = G.nodes[sub_a].get("lat")
            lon_a = G.nodes[sub_a].get("lon")
            lat_b = G.nodes[sub_b].get("lat")
            lon_b = G.nodes[sub_b].get("lon")
            if all(v is not None for v in (lat_a, lon_a, lat_b, lon_b)):
                dist = round(_haversine_km(lat_a, lon_a, lat_b, lon_b), 2)

        G.add_edge(sub_a, sub_b,
                    section_ids=sorted(section_ids),
                    voltage_kv=sorted(voltage_kv),
                    terminals=terminals,
                    distance_km=dist,
                    source=source,
                    )

    # ------------------------------------------------------------------
    # 8. Compute topology metrics as node attributes
    # ------------------------------------------------------------------
    deg = dict(G.degree())
    clust = nx.clustering(G)
    between = nx.betweenness_centrality(G)

    for node in G.nodes:
        G.nodes[node]["degree"] = deg[node]
        G.nodes[node]["clustering_coefficient"] = round(clust[node], 4)
        G.nodes[node]["betweenness_centrality"] = round(between[node], 6)

    # ------------------------------------------------------------------
    # 9. Store indices as graph-level attributes
    # ------------------------------------------------------------------
    # Convert sets to sorted lists for JSON serialization
    section_index_clean = {}
    for sid, si in section_index.items():
        section_index_clean[int(sid)] = {
            "substations": sorted(si["substations"]),
            "terminals": si["terminals"],
            "terminal_ids": si["terminal_ids"],
            "voltage": sorted(si["voltage"]),
        }

    G.graph["section_index"] = section_index_clean
    G.graph["terminal_index"] = terminal_index

    return G


# ---------------------------------------------------------------------------
# Save / Load
# ---------------------------------------------------------------------------

def save_topology(G, directory="."):
    """Save topology graph to disk in multiple formats.

    Produces:
        topology.pkl          — full NetworkX pickle (fast load, Python-only)
        topology.graphml      — portable graph (node/edge attrs as strings)
        topology_sections.json — section index
        topology_terminals.json — terminal index
    """
    os.makedirs(directory, exist_ok=True)

    # Pickle (preserves all Python objects)
    pkl_path = os.path.join(directory, _PKL_FILE)
    with open(pkl_path, "wb") as f:
        pickle.dump(G, f, protocol=pickle.HIGHEST_PROTOCOL)

    # GML / GraphML — need to flatten list/set attributes to strings
    G_gml = G.copy()
    # Remove graph-level dicts (not supported in GraphML)
    G_gml.graph.pop("section_index", None)
    G_gml.graph.pop("terminal_index", None)
    for node in G_gml.nodes:
        for attr in ["voltage_levels", "terminal_ids", "terminals", "section_ids",
                      "pmu_types", "bus_names", "bus_numbers"]:
            val = G_gml.nodes[node].get(attr)
            if val is not None:
                G_gml.nodes[node][attr] = json.dumps(val)
        # GraphML can't handle None
        for attr in ["lat", "lon"]:
            if G_gml.nodes[node].get(attr) is None:
                G_gml.nodes[node][attr] = ""
    for u, v in G_gml.edges:
        for attr in ["section_ids", "voltage_kv", "terminals"]:
            val = G_gml.edges[u, v].get(attr)
            if val is not None:
                G_gml.edges[u, v][attr] = json.dumps(val)
        if G_gml.edges[u, v].get("distance_km") is None:
            G_gml.edges[u, v]["distance_km"] = -1.0

    gml_path = os.path.join(directory, _GML_FILE)
    nx.write_graphml(G_gml, gml_path)

    # JSON indices
    sec_path = os.path.join(directory, _SECTIONS_FILE)
    with open(sec_path, "w") as f:
        json.dump(G.graph["section_index"], f, indent=2, default=str)

    term_path = os.path.join(directory, _TERMINALS_FILE)
    with open(term_path, "w") as f:
        json.dump(G.graph["terminal_index"], f, indent=2, default=str)

    return {
        "pkl": pkl_path,
        "graphml": gml_path,
        "sections_json": sec_path,
        "terminals_json": term_path,
    }


def load_topology(directory="."):
    """Load topology graph from pickle file.

    Returns
    -------
    nx.Graph
    """
    pkl_path = os.path.join(directory, _PKL_FILE)
    with open(pkl_path, "rb") as f:
        return pickle.load(f)


# ---------------------------------------------------------------------------
# Query utilities
# ---------------------------------------------------------------------------

def get_neighbors(G, substation, n_hops=1):
    """Get substations within n_hops of the given substation.

    Returns set of substation names (excludes the starting substation).
    """
    if substation not in G:
        raise KeyError(f"Substation '{substation}' not in graph")
    visited = {substation}
    frontier = {substation}
    for _ in range(n_hops):
        next_frontier = set()
        for node in frontier:
            for nbr in G.neighbors(node):
                if nbr not in visited:
                    next_frontier.add(nbr)
                    visited.add(nbr)
        frontier = next_frontier
    visited.discard(substation)
    return visited


def get_subgraph(G, substation, n_hops=2):
    """Extract the induced subgraph within n_hops of a substation.

    Returns a new nx.Graph (copy, not a view).
    """
    nodes = get_neighbors(G, substation, n_hops) | {substation}
    return G.subgraph(nodes).copy()


def get_terminals_for_substation(G, substation):
    """Get list of TermIDs at a substation."""
    if substation not in G:
        raise KeyError(f"Substation '{substation}' not in graph")
    return G.nodes[substation].get("terminal_ids", [])


def get_terminals_in_radius(G, substation, n_hops):
    """Get all TermIDs within n_hops of a substation (inclusive)."""
    nodes = get_neighbors(G, substation, n_hops) | {substation}
    term_ids = []
    for node in nodes:
        term_ids.extend(G.nodes[node].get("terminal_ids", []))
    return sorted(set(term_ids))


def get_section_info(G, section_id):
    """Look up section metadata by SectionID.

    Returns dict with substations, terminals, terminal_ids, voltage.
    """
    idx = G.graph.get("section_index", {})
    return idx.get(int(section_id))


def get_disturbance_terminals(G, section_id):
    """Get TermIDs to load for a given disturbance's SectionID.

    Returns the terminal IDs that belong to this section (the directly
    affected terminals). For multi-channel analysis, combine with
    get_neighbor_terminal_ids().
    """
    info = get_section_info(G, section_id)
    if info is None:
        return []
    return sorted(info["terminal_ids"])


def get_neighbor_terminal_ids(G, term_id, n_hops=1):
    """Given a terminal, find TermIDs at nearby substations.

    Returns sorted list of TermIDs within n_hops of the terminal's
    substation (excludes the input terminal itself).
    """
    idx = G.graph.get("terminal_index", {})
    term_info = idx.get(int(term_id))
    if term_info is None:
        raise KeyError(f"TermID {term_id} not in terminal index")
    sub = term_info["substation"]
    all_terms = get_terminals_in_radius(G, sub, n_hops)
    return [t for t in all_terms if t != int(term_id)]


def get_terminal_info(G, term_id):
    """Look up terminal metadata by TermID."""
    idx = G.graph.get("terminal_index", {})
    return idx.get(int(term_id))


# ---------------------------------------------------------------------------
# Standalone: build, verify, save
# ---------------------------------------------------------------------------

def _print_summary(G):
    """Print graph summary statistics."""
    print("=" * 60)
    print("PMU Grid Topology — Summary")
    print("=" * 60)
    print(f"  Nodes (substations): {G.number_of_nodes()}")
    print(f"  Edges (connections):  {G.number_of_edges()}")

    components = list(nx.connected_components(G))
    print(f"  Connected components: {len(components)}")
    for i, comp in enumerate(sorted(components, key=len, reverse=True)):
        if len(comp) <= 5:
            print(f"    Component {i+1}: {len(comp)} nodes — {sorted(comp)}")
        else:
            print(f"    Component {i+1}: {len(comp)} nodes")

    if G.number_of_nodes() > 0:
        degrees = [d for _, d in G.degree()]
        print(f"\n  Degree: min={min(degrees)}, max={max(degrees)}, "
              f"mean={sum(degrees)/len(degrees):.1f}")

        # Top hubs
        top_hubs = sorted(G.degree(), key=lambda x: x[1], reverse=True)[:8]
        print("\n  Top hub substations:")
        for name, deg in top_hubs:
            print(f"    {name}: degree {deg}")

    # Diameter of largest component
    largest = max(components, key=len)
    sg = G.subgraph(largest)
    diam = nx.diameter(sg)
    avg_path = nx.average_shortest_path_length(sg)
    print(f"\n  Diameter (main component): {diam}")
    print(f"  Avg shortest path:         {avg_path:.2f}")

    # Edge source breakdown
    sources = defaultdict(int)
    for _, _, d in G.edges(data=True):
        sources[d.get("source", "unknown")] += 1
    print(f"\n  Edge sources: {dict(sources)}")

    # Index sizes
    si = G.graph.get("section_index", {})
    ti = G.graph.get("terminal_index", {})
    print(f"\n  Section index: {len(si)} sections")
    print(f"  Terminal index: {len(ti)} terminals")
    print("=" * 60)


def _run_verification(G):
    """Run quick verification checks.

    Note: EDA reported 215 edges / 3 components / Sooner degree 12, but those
    numbers included SectionID=0 (catch-all bucket with 8 substations → 28
    spurious edges). With SectionID=0 correctly excluded, we expect ~190 edges,
    more components (isolated SID=0-only substations), and lower hub degrees.
    """
    print("\nVerification checks:")
    checks_passed = 0
    checks_total = 0

    # Check 1: node count (145 substations in valid PMU rows)
    checks_total += 1
    n = G.number_of_nodes()
    ok = 140 <= n <= 150
    status = "PASS" if ok else "FAIL"
    print(f"  [{status}] Node count: {n} (expected ~145)")
    checks_passed += ok

    # Check 2: edge count (~190 without SectionID=0 edges)
    checks_total += 1
    e = G.number_of_edges()
    ok = 185 <= e <= 220
    status = "PASS" if ok else "FAIL"
    print(f"  [{status}] Edge count: {e} (expected ~190+)")
    checks_passed += ok

    # Check 3: largest component should have ~139 nodes
    checks_total += 1
    components = list(nx.connected_components(G))
    largest_size = max(len(c) for c in components)
    ok = largest_size >= 135
    status = "PASS" if ok else "FAIL"
    print(f"  [{status}] Largest component: {largest_size} nodes (expected ≥135)")
    checks_passed += ok

    # Check 4: Ketch coordinates fixed
    checks_total += 1
    if "Ketch" in G:
        lat = G.nodes["Ketch"]["lat"]
        lon = G.nodes["Ketch"]["lon"]
        ok = lat is not None and lat > 0  # should be positive (Oklahoma lat)
        status = "PASS" if ok else "FAIL"
        print(f"  [{status}] Ketch coords: lat={lat}, lon={lon}")
        checks_passed += ok
    else:
        print(f"  [SKIP] Ketch not in graph")

    # Check 5: Section 1620 → Terminal 112
    checks_total += 1
    terms_1620 = get_disturbance_terminals(G, 1620)
    ok = 112 in terms_1620
    status = "PASS" if ok else "FAIL"
    print(f"  [{status}] get_disturbance_terminals(1620) = {terms_1620} (expected 112 in list)")
    checks_passed += ok

    # Check 6: Woodward EHV 1-hop neighbors (known: Badger, Tatonga, DeGrasse, ...)
    checks_total += 1
    nbrs = get_neighbors(G, "Woodward EHV", n_hops=1)
    ok = len(nbrs) >= 6 and "Tatonga" in nbrs and "Badger" in nbrs
    status = "PASS" if ok else "WARN"
    print(f"  [{status}] Woodward EHV 1-hop: {len(nbrs)} — {sorted(nbrs)}")
    checks_passed += ok

    # Check 7: Woodward EHV 2-hop neighbors
    checks_total += 1
    nbrs2 = get_neighbors(G, "Woodward EHV", n_hops=2)
    ok = len(nbrs2) >= 12
    status = "PASS" if ok else "WARN"
    print(f"  [{status}] Woodward EHV 2-hop: {len(nbrs2)} substations")
    checks_passed += ok

    # Check 8: get_neighbor_terminal_ids works
    checks_total += 1
    try:
        nbr_terms = get_neighbor_terminal_ids(G, 112, n_hops=1)
        ok = len(nbr_terms) > 0 and 112 not in nbr_terms
        status = "PASS" if ok else "FAIL"
        print(f"  [{status}] get_neighbor_terminal_ids(112, 1): {len(nbr_terms)} terminals")
    except Exception as ex:
        print(f"  [FAIL] get_neighbor_terminal_ids(112, 1): {ex}")
        ok = False
    checks_passed += ok

    # Check 9: indices populated
    checks_total += 1
    si = G.graph.get("section_index", {})
    ti = G.graph.get("terminal_index", {})
    ok = len(si) >= 350 and len(ti) >= 530
    status = "PASS" if ok else "FAIL"
    print(f"  [{status}] Indices: {len(si)} sections, {len(ti)} terminals")
    checks_passed += ok

    # Check 10: topology metrics computed
    checks_total += 1
    ok = "degree" in G.nodes["Woodward EHV"] and "betweenness_centrality" in G.nodes["Woodward EHV"]
    status = "PASS" if ok else "FAIL"
    print(f"  [{status}] Topology metrics on nodes")
    checks_passed += ok

    print(f"\n  Results: {checks_passed}/{checks_total} passed")
    return checks_passed == checks_total


if __name__ == "__main__":
    import sys

    excel = sys.argv[1] if len(sys.argv) > 1 else None

    print("Building topology graph...")
    G = build_topology(excel)

    _print_summary(G)

    all_pass = _run_verification(G)

    out_dir = os.path.dirname(__file__) or "."
    print(f"\nSaving to {out_dir}/")
    paths = save_topology(G, out_dir)
    for fmt, path in paths.items():
        size = os.path.getsize(path)
        print(f"  {fmt}: {path} ({size:,} bytes)")

    print("\nDone." if all_pass else "\nDone (with warnings).")
