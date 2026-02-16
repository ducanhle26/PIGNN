"""
PMU Grid Topology Module (Multi-Directed Graph)
================================================
Builds, persists, and queries a **multi-directed** NetworkX graph of the SPP power grid
from the PMUs sheet of "AI SUSTEIN PMU Data Supplement.xlsx".

**Key Concept**: Each PMU terminal = one directed edge. Parallel transmission lines
between the same substations create multiple parallel edges.

Example:
    Woodward EHV ↔ Tatonga has TWO physical lines (Line 1 and Line 2):

    Section 1620 (Line 1):
      - Terminal 112 at Woodward EHV → edge 0: Woodward EHV → Tatonga
      - Terminal 147 at Tatonga → edge 1: Tatonga → Woodward EHV

    Section 1621 (Line 2):
      - Terminal 434 at Woodward EHV → edge 2: Woodward EHV → Tatonga
      - Terminal 437 at Tatonga → edge 3: Tatonga → Woodward EHV

    Result: 4 parallel directed edges (2 in each direction)

Nodes = substations
Edges = directed terminal connections (each edge = exactly one TermID)

Usage:
    # Build from scratch
    G = build_topology("AI SUSTEIN PMU Data Supplement.xlsx")
    save_topology(G, ".")

    # Load from disk
    G = load_topology(".")

    # Query (now with directed semantics)
    successors = get_successors(G, "Woodward EHV")  # outgoing connections
    predecessors = get_predecessors(G, "Woodward EHV")  # incoming connections
    neighbors = get_neighbors(G, "Woodward EHV", n_hops=2)  # both directions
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
_PREPROCESSING_DOC = "topology_preprocessing.md"

# Data-quality fixes
_KETCH_FIX = {"lat": 35.7, "lon": -97.5}  # swap correction
_BUS_NAME_FIXES = {
    "Russet": "Russett",
    "FIve Tribes": "Five Tribes",
}

# Terminal-name → substation-name aliases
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
    "SE15": "Tinker 5",
    "CWC": "Cow Creek",
    "Ft Gibson": "Fort Smith",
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
    # Strip "Line N", "Ckt N", etc.
    name = re.sub(
        r"\s+(Line|Ckt|Circuit|Xfmr|Transformer|Cap|Bank|Unit|Tap|Int|Interconnect|SS)\s*[#]?\d*\s*$",
        "", name, flags=re.IGNORECASE
    ).strip()
    # Strip "LN" or "L N" patterns (e.g., "L1", "L2", "L 1")
    name = re.sub(r"\s+L\s*\d+$", "", name, flags=re.IGNORECASE).strip()
    # Strip trailing bare numbers (" 1", " 2")
    name = re.sub(r"\s+\d+$", "", name).strip()
    # Strip trailing asterisks
    name = name.rstrip("*").strip()
    return name


def _parse_terminal_endpoints(terminal_name):
    """Extract remote substation name(s) from a terminal name.

    Returns list of target substations that this terminal connects to.

    Patterns:
        "SubA-SubB"              → [SubB]
        "SubA-SubB/SubC"         → [SubB, SubC]  (T-tap)
        "SubA-SubB Line 1"       → [SubB]
        "SubA Transformer"       → []  (no remote connection)
    """
    # Remove asterisks
    terminal_name = terminal_name.rstrip("*").strip()

    # Transformers have no remote connection
    if re.search(r"(transformer|xfmr|cap\s*bank)", terminal_name, re.IGNORECASE):
        return []

    # Split on hyphen to find "SubA-SubB..." pattern
    if "-" not in terminal_name:
        return []

    parts = terminal_name.split("-", 1)
    if len(parts) < 2:
        return []

    remote_part = parts[1]

    # Handle T-taps: "SubB/SubC"
    if "/" in remote_part:
        remote_subs = [_strip_terminal_suffix(s) for s in remote_part.split("/")]
    else:
        remote_subs = [_strip_terminal_suffix(remote_part)]

    # Apply aliases
    remote_subs = [_SUB_NAME_ALIASES.get(s, s) for s in remote_subs]

    return [s for s in remote_subs if s]  # filter empty


def _normalize_substation(name):
    """Apply alias corrections to substation names."""
    return _SUB_NAME_ALIASES.get(name, name)


def _parse_pmu_sheet(excel_path):
    """Parse PMUs sheet into list of terminal records.

    Returns:
        List of dicts with keys: term_id, substation, terminal, section_id,
        voltage, pmu_type, lat, lon, bus_name, bus_number, service_start, service_end
    """
    wb = openpyxl.load_workbook(excel_path, data_only=True, read_only=True)
    ws = wb["PMUs"]

    # Find header row
    header_row = None
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=10, values_only=True), start=1):
        if row[0] == "TermID" or (row and str(row[0]).strip().lower() == "termid"):
            header_row = i
            break

    if not header_row:
        raise ValueError("Could not find header row with 'TermID'")

    # Parse headers
    headers = [cell.value for cell in ws[header_row]]
    col_map = {h.strip() if h else f"col_{i}": i for i, h in enumerate(headers)}

    records = []
    for row_idx, row in enumerate(ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        # Skip empty rows
        if not row or not row[0]:
            continue

        try:
            term_id = int(row[col_map["TermID"]])
        except (ValueError, TypeError):
            continue

        substation = row[col_map.get("Substation", 1)]
        if not substation:
            continue
        substation = _normalize_substation(str(substation).strip())

        terminal = row[col_map.get("Terminal", 2)]
        if not terminal:
            continue
        terminal = str(terminal).strip()

        # SectionID
        section_id = row[col_map.get("SectionID", 3)]
        if section_id is not None:
            try:
                section_id = int(section_id)
            except (ValueError, TypeError):
                section_id = None

        # Voltage (convert V → kV)
        voltage = row[col_map.get("Voltage", 4)]
        if voltage is not None:
            try:
                voltage = float(voltage)
                if voltage > 1000:  # Assume V, convert to kV
                    voltage = voltage / 1000
            except (ValueError, TypeError):
                voltage = None

        # PMU Type
        pmu_type = row[col_map.get("PMU Type", 5)]
        if pmu_type:
            pmu_type = str(pmu_type).strip()

        # Lat/Lon
        lat = row[col_map.get("Latitude", 6)]
        lon = row[col_map.get("Longitude", 7)]

        # Ketch fix
        if substation == "Ketch" and lat and lon:
            if abs(lat - (-97.5)) < 0.1:  # swapped
                lat, lon = _KETCH_FIX["lat"], _KETCH_FIX["lon"]

        if lat is not None:
            try:
                lat = float(lat)
            except (ValueError, TypeError):
                lat = None
        if lon is not None:
            try:
                lon = float(lon)
            except (ValueError, TypeError):
                lon = None

        # SPP Bus
        bus_name = row[col_map.get("SPP Bus Name", 8)]
        if bus_name:
            bus_name = str(bus_name).strip()
            bus_name = _BUS_NAME_FIXES.get(bus_name, bus_name)

        bus_number = row[col_map.get("SPP Bus Number", 9)]
        if bus_number is not None:
            try:
                bus_number = int(bus_number)
            except (ValueError, TypeError):
                bus_number = None

        # Service dates
        service_start = row[col_map.get("Service Start Date", 10)]
        service_end = row[col_map.get("Service End Date", 11)]

        records.append({
            "term_id": term_id,
            "substation": substation,
            "terminal": terminal,
            "section_id": section_id,
            "voltage": voltage,
            "pmu_type": pmu_type,
            "lat": lat,
            "lon": lon,
            "bus_name": bus_name,
            "bus_number": bus_number,
            "service_start": service_start,
            "service_end": service_end,
        })

    wb.close()
    return records


# ---------------------------------------------------------------------------
# Main topology builder
# ---------------------------------------------------------------------------

def build_topology(excel_path=None, exclude_section_0=True):
    """Build the directed substation topology graph from the PMUs Excel sheet.

    Parameters
    ----------
    excel_path : str or path-like
        Path to "AI SUSTEIN PMU Data Supplement.xlsx".
        Defaults to the file in the same directory as this module.
    exclude_section_0 : bool
        If True, exclude terminals with SectionID=0 from edge inference
        (these are typically transformers, capacitors, and renewable interconnections
        that create spurious substation-substation edges).

    Returns
    -------
    nx.MultiDiGraph with:
        - Nodes = substations with attributes (lat, lon, voltage_levels, terminal_ids, ...)
        - Edges = directed terminal connections with attributes (term_id, section_id, voltage_kv, distance_km, ...)
        - Multiple parallel edges allowed between same (source, target) pair
        - Graph attributes: section_index, terminal_index
    """
    if excel_path is None:
        excel_path = os.path.join(os.path.dirname(__file__) or ".", _EXCEL_DEFAULT)

    records = _parse_pmu_sheet(excel_path)

    # Filter records
    if exclude_section_0:
        records_for_edges = [r for r in records if r["section_id"] != 0]
    else:
        records_for_edges = records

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
    # 2. Create MULTI-directed graph with nodes
    #    MultiDiGraph allows parallel edges (e.g., Line 1 and Line 2 between same substations)
    # ------------------------------------------------------------------
    G = nx.MultiDiGraph()

    for sub, data in sub_data.items():
        G.add_node(sub,
                   name=sub,
                   lat=sum(data["lats"]) / len(data["lats"]) if data["lats"] else None,
                   lon=sum(data["lons"]) / len(data["lons"]) if data["lons"] else None,
                   voltage_levels=sorted(data["voltage_levels"]),
                   terminal_ids=data["terminal_ids"],
                   terminals=data["terminals"],
                   section_ids=sorted(data["section_ids"]),
                   pmu_types=sorted(data["pmu_types"]),
                   bus_names=sorted(data["bus_names"]),
                   bus_numbers=sorted(data["bus_numbers"]),
                   num_terminals=len(data["terminal_ids"]),
                   num_sections=len(data["section_ids"]),
                   )

    # ------------------------------------------------------------------
    # 3. Create directed edges from terminal naming patterns
    # ------------------------------------------------------------------
    for r in records_for_edges:
        source_sub = r["substation"]
        terminal_name = r["terminal"]

        # Parse target substation(s) from terminal name
        target_subs = _parse_terminal_endpoints(terminal_name)

        for target_sub in target_subs:
            # Verify target exists in graph
            if target_sub not in G:
                continue

            # Calculate distance
            lat1 = G.nodes[source_sub].get("lat")
            lon1 = G.nodes[source_sub].get("lon")
            lat2 = G.nodes[target_sub].get("lat")
            lon2 = G.nodes[target_sub].get("lon")

            dist = None
            if all(v is not None for v in (lat1, lon1, lat2, lon2)):
                dist = round(_haversine_km(lat1, lon1, lat2, lon2), 2)

            # Add directed edge with terminal-specific attributes
            G.add_edge(
                source_sub, target_sub,
                term_id=r["term_id"],
                terminal_name=terminal_name,
                section_id=r["section_id"],
                voltage_kv=int(r["voltage"]) if r["voltage"] else None,
                distance_km=dist,
                pmu_type=r["pmu_type"],
                service_start=r["service_start"],
                service_end=r["service_end"],
            )

    # ------------------------------------------------------------------
    # 4. Build section index (SectionID → metadata)
    # ------------------------------------------------------------------
    section_index = defaultdict(lambda: {
        "substations": set(),
        "terminals": [],
        "terminal_ids": [],
        "voltage": None,
    })

    for r in records:
        if r["section_id"] is None:
            continue
        sec = section_index[r["section_id"]]
        sec["substations"].add(r["substation"])
        sec["terminals"].append(r["terminal"])
        sec["terminal_ids"].append(r["term_id"])
        if sec["voltage"] is None and r["voltage"]:
            sec["voltage"] = int(r["voltage"])

    # Convert sets to lists for JSON serialization
    section_index = {
        sid: {
            "substations": sorted(data["substations"]),
            "terminals": data["terminals"],
            "terminal_ids": data["terminal_ids"],
            "voltage_kv": data["voltage"],
        }
        for sid, data in section_index.items()
    }

    # ------------------------------------------------------------------
    # 5. Build terminal index (TermID → metadata)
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
            "service_start": str(r["service_start"]) if r["service_start"] else None,
            "service_end": str(r["service_end"]) if r["service_end"] else None,
        }

    # ------------------------------------------------------------------
    # 6. Add graph-level attributes
    # ------------------------------------------------------------------
    G.graph["section_index"] = section_index
    G.graph["terminal_index"] = terminal_index
    G.graph["exclude_section_0"] = exclude_section_0

    # ------------------------------------------------------------------
    # 7. Compute topology metrics as node attributes
    # ------------------------------------------------------------------
    # Degree (in + out)
    for node in G.nodes():
        G.nodes[node]["degree"] = G.degree(node)
        G.nodes[node]["in_degree"] = G.in_degree(node)
        G.nodes[node]["out_degree"] = G.out_degree(node)

    # Convert to simple undirected graph for clustering coefficient
    # (collapse parallel edges for this metric)
    G_simple = nx.Graph()
    G_simple.add_nodes_from(G.nodes())
    for u, v in G.edges():
        if not G_simple.has_edge(u, v):
            G_simple.add_edge(u, v)

    clustering = nx.clustering(G_simple)
    for node in G.nodes():
        G.nodes[node]["clustering_coefficient"] = round(clustering[node], 4)

    # Betweenness centrality (on simple undirected graph)
    betweenness = nx.betweenness_centrality(G_simple)
    for node in G.nodes():
        G.nodes[node]["betweenness_centrality"] = round(betweenness[node], 6)

    return G


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def save_topology(G, directory="."):
    """Save topology graph and indices to disk.

    Saves:
        - topology_directed.pkl (NetworkX DiGraph)
        - topology_directed.graphml (portable format)
        - topology_sections.json (section index)
        - topology_terminals.json (terminal index)
    """
    os.makedirs(directory, exist_ok=True)

    # Save pickle
    pkl_path = os.path.join(directory, _PKL_FILE)
    with open(pkl_path, "wb") as f:
        pickle.dump(G, f, protocol=pickle.HIGHEST_PROTOCOL)

    # Save GraphML (for Gephi, Cytoscape, etc.)
    gml_path = os.path.join(directory, _GML_FILE)
    # Convert list attributes to strings for GraphML compatibility
    G_export = G.copy()

    # Remove dict graph attributes (not supported by GraphML)
    G_export.graph.pop("section_index", None)
    G_export.graph.pop("terminal_index", None)

    # Convert list/set node attributes to strings
    for node in G_export.nodes():
        for attr in ["voltage_levels", "terminal_ids", "terminals", "section_ids", "pmu_types", "bus_names", "bus_numbers"]:
            if attr in G_export.nodes[node]:
                G_export.nodes[node][attr] = str(G_export.nodes[node][attr])
    nx.write_graphml(G_export, gml_path)

    # Save indices
    sections_path = os.path.join(directory, _SECTIONS_FILE)
    with open(sections_path, "w") as f:
        json.dump(G.graph["section_index"], f, indent=2, default=str)

    terminals_path = os.path.join(directory, _TERMINALS_FILE)
    with open(terminals_path, "w") as f:
        json.dump(G.graph["terminal_index"], f, indent=2, default=str)

    print(f"Saved topology to {directory}/:")
    print(f"  - {_PKL_FILE}")
    print(f"  - {_GML_FILE}")
    print(f"  - {_SECTIONS_FILE}")
    print(f"  - {_TERMINALS_FILE}")


def load_topology(directory="."):
    """Load topology graph from disk (pickle)."""
    pkl_path = os.path.join(directory, _PKL_FILE)
    with open(pkl_path, "rb") as f:
        G = pickle.load(f)
    return G


# ---------------------------------------------------------------------------
# Query utilities (directed graph semantics)
# ---------------------------------------------------------------------------

def get_successors(G, substation):
    """Get all substations that this substation has outgoing edges to."""
    if substation not in G:
        return set()
    return set(G.successors(substation))


def get_predecessors(G, substation):
    """Get all substations that have incoming edges to this substation."""
    if substation not in G:
        return set()
    return set(G.predecessors(substation))


def get_neighbors(G, substation, n_hops=1):
    """Get all substations within n_hops (ignoring edge direction).

    Uses the undirected view of the graph for neighbor traversal.
    """
    if substation not in G:
        return set()

    G_undirected = G.to_undirected()
    neighbors = {substation}
    current_frontier = {substation}

    for _ in range(n_hops):
        next_frontier = set()
        for node in current_frontier:
            next_frontier.update(G_undirected.neighbors(node))
        neighbors.update(next_frontier)
        current_frontier = next_frontier

    neighbors.discard(substation)  # exclude self
    return neighbors


def get_subgraph(G, substation, n_hops=2):
    """Extract subgraph around a substation within n_hops."""
    nodes = get_neighbors(G, substation, n_hops=n_hops)
    nodes.add(substation)
    return G.subgraph(nodes).copy()


def get_terminals_for_substation(G, substation):
    """Get list of TermIDs at a substation."""
    if substation not in G:
        return []
    return G.nodes[substation].get("terminal_ids", [])


def get_terminals_in_radius(G, substation, n_hops=1):
    """Get all TermIDs within n_hops of a substation."""
    neighbors = get_neighbors(G, substation, n_hops=n_hops)
    neighbors.add(substation)

    term_ids = []
    for sub in neighbors:
        if sub in G:
            term_ids.extend(G.nodes[sub].get("terminal_ids", []))
    return term_ids


def get_section_info(G, section_id):
    """Look up section metadata by SectionID."""
    idx = G.graph.get("section_index", {})
    return idx.get(section_id)


def get_terminal_info(G, term_id):
    """Look up terminal metadata by TermID."""
    idx = G.graph.get("terminal_index", {})
    return idx.get(int(term_id))


def get_disturbance_terminals(G, section_id):
    """Get list of TermIDs for a given SectionID (for loading time series)."""
    section_info = get_section_info(G, section_id)
    if section_info:
        return section_info.get("terminal_ids", [])
    return []


def get_neighbor_terminal_ids(G, term_id, n_hops=1):
    """Given a terminal, find TermIDs at neighboring substations within n_hops."""
    term_info = get_terminal_info(G, term_id)
    if not term_info:
        return []

    substation = term_info["substation"]
    return get_terminals_in_radius(G, substation, n_hops=n_hops)


def get_edge_by_terminal(G, term_id):
    """Find the directed edge corresponding to a given TermID.

    Returns:
        Tuple (source, target, key) if found (MultiDiGraph), None otherwise
    """
    for source, target, key, data in G.edges(keys=True, data=True):
        if data.get("term_id") == term_id:
            return (source, target, key)
    return None


# ---------------------------------------------------------------------------
# Standalone: build, verify, save
# ---------------------------------------------------------------------------

def _print_summary(G):
    """Print graph summary statistics."""
    print("=" * 60)
    print("PMU Grid Topology (DIRECTED) — Summary")
    print("=" * 60)
    print(f"  Nodes (substations): {G.number_of_nodes()}")
    print(f"  Directed edges:      {G.number_of_edges()}")

    # Convert to undirected for component analysis
    G_undirected = G.to_undirected()
    components = list(nx.connected_components(G_undirected))
    print(f"  Connected components: {len(components)}")
    for i, comp in enumerate(sorted(components, key=len, reverse=True)):
        print(f"    Component {i+1}: {len(comp)} nodes")
        if len(comp) <= 5:
            print(f"      {sorted(comp)}")

    # Top-degree nodes
    print("\n  Top 10 substations by total degree (in + out):")
    degree_sorted = sorted(G.nodes(), key=lambda n: G.degree(n), reverse=True)
    for sub in degree_sorted[:10]:
        in_deg = G.in_degree(sub)
        out_deg = G.out_degree(sub)
        print(f"    {sub:25s} in={in_deg:2d} out={out_deg:2d} total={in_deg+out_deg:2d}")

    # Section and terminal counts
    section_idx = G.graph.get("section_index", {})
    terminal_idx = G.graph.get("terminal_index", {})
    print(f"\n  Unique SectionIDs: {len(section_idx)}")
    print(f"  Unique Terminals:  {len(terminal_idx)}")

    print("=" * 60)


def _verify_bidirectionality(G):
    """Check how many edges have corresponding reverse edges (bidirectional lines)."""
    print("\n" + "=" * 60)
    print("Bidirectionality Check")
    print("=" * 60)

    total_edges = G.number_of_edges()
    bidirectional_count = 0

    # For MultiDiGraph, iterate with keys
    for source, target, key in G.edges(keys=True):
        if G.has_edge(target, source):
            bidirectional_count += 1

    # Each bidirectional pair is counted twice
    bidirectional_pairs = bidirectional_count // 2
    unidirectional = total_edges - bidirectional_count

    print(f"  Total directed edges:     {total_edges}")
    print(f"  Bidirectional pairs:      {bidirectional_pairs} ({bidirectional_count} edges)")
    print(f"  Unidirectional edges:     {unidirectional}")
    print(f"  Bidirectionality ratio:   {100*bidirectional_count/total_edges:.1f}%")

    # Show some unidirectional examples
    if unidirectional > 0:
        print(f"\n  Sample unidirectional edges (first 10):")
        count = 0
        for source, target, key, data in G.edges(keys=True, data=True):
            if not G.has_edge(target, source):
                term_id = data.get("term_id")
                section_id = data.get("section_id")
                print(f"    {source} → {target} (Term {term_id}, Section {section_id})")
                count += 1
                if count >= 10:
                    break

    print("=" * 60)


if __name__ == "__main__":
    import sys

    # Build topology
    excel_path = sys.argv[1] if len(sys.argv) > 1 else _EXCEL_DEFAULT

    print(f"Building directed topology from: {excel_path}")
    G = build_topology(excel_path)

    # Print summary
    _print_summary(G)

    # Verify bidirectionality
    _verify_bidirectionality(G)

    # Save to disk
    save_dir = "."
    save_topology(G, save_dir)

    print(f"\n✓ Topology built and saved to {save_dir}/")
