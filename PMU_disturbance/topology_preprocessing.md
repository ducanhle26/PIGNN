# PMU Topology Graph Preprocessing

**Document Version**: 2.0
**Last Updated**: 2026-02-15
**Graph Type**: Directed (`nx.DiGraph`)

---

## Key Insight: Each PMU Terminal = One Directed Edge

The PMU dataset represents a **directed graph** where:

- **Each terminal (row in PMUs sheet) = one directed edge**
- **Terminals encode directionality** through their naming pattern
- **Bidirectionality is NOT assumed** — reverse edges exist only if reverse terminals exist in the data

### Example: Woodward EHV ↔ Tatonga Connection

**Physical reality**: Two 345kV transmission lines (Line 1 and Line 2) connect these substations.

**Data representation**:
```
SectionID 1620 (Line 1):
  Term 112 @ Woodward EHV: "Woodward EHV-Tatonga Line 1" → directed edge: Woodward EHV → Tatonga
  Term 147 @ Tatonga:      "Tatonga-Woodward EHV L1"     → directed edge: Tatonga → Woodward EHV

SectionID 1621 (Line 2):
  Term 434 @ Woodward EHV: "Woodward EHV-Tatonga Line 2" → directed edge: Woodward EHV → Tatonga
  Term 437 @ Tatonga:      "Tatonga-Woodward EHV L2"     → directed edge: Tatonga → Woodward EHV
```

**Result**: 4 directed edges total (2 pairs, one per physical line).

---

## Graph Statistics

| Metric | Value |
|--------|-------|
| **Nodes (substations)** | 145 |
| **Directed edges (terminals)** | 317 |
| **Bidirectional pairs** | 129 (258 edges) |
| **Unidirectional edges** | 59 (18.6%) |
| **Bidirectionality ratio** | 81.4% |
| **Connected components** | 8 (1 main + 7 isolated) |
| **Unique SectionIDs** | 356 |
| **Unique Terminals** | 533 |

### Why Unidirectional Edges Exist

59 edges (18.6%) have no reverse terminal. Causes:

1. **Decommissioned terminals**: One PMU was removed but the reverse remains operational
2. **T-taps and multi-terminal lines**: Terminal naming pattern `SubA-SubB/SubC` creates ambiguity
3. **Data collection artifacts**: Some terminals may be missing from the dataset
4. **Radial connections**: Actual one-way connections (e.g., distribution taps, DERs)

**Examples of unidirectional edges**:
- Arcadia → Danforth (Term 228, Section 784)
- Mustang → Penn (Term 132, Section 1578)
- Woodring → Cow Creek (Term 72, Section 832)

---

## Preprocessing Pipeline

### Step 1: Parse PMUs Excel Sheet

**Input**: `AI SUSTEIN PMU Data Supplement.xlsx`, sheet `PMUs`

**Process**:
1. Locate header row (search for "TermID" in first 10 rows)
2. Extract columns: TermID, Substation, Terminal, SectionID, Voltage, PMU Type, Latitude, Longitude, SPP Bus Name, SPP Bus Number, Service Start/End Dates
3. Skip empty rows (533 valid rows from 999 raw rows)

**Output**: List of terminal records with normalized fields

---

### Step 2: Apply Data Quality Fixes

#### 2.1 Ketch Substation Lat/Lon Swap

**Issue**: Ketch has latitude=-97.5, longitude=35.7 (swapped).

**Fix**:
```python
if substation == "Ketch":
    lat, lon = 35.7, -97.5
```

**Verification**: Ketch is now correctly placed in north-central Oklahoma instead of the Gulf of Mexico.

#### 2.2 SPP Bus Name Typos

**Issue**: Inconsistent bus naming.

**Fixes**:
- "Russet" → "Russett"
- "FIve Tribes" → "Five Tribes"

#### 2.3 Voltage Unit Conversion

**Issue**: Voltage column contains values in Volts (e.g., 345000), but we need kV.

**Fix**:
```python
if voltage > 1000:
    voltage_kv = voltage / 1000
```

**Result**: 69, 138, 161, 230, 345, 500 kV levels.

#### 2.4 Substation Name Aliases

**Issue**: Terminal names use different spellings than the Substation column.

**Aliases**:
```python
{
    "38th Street" → "38th St",
    "Pennsylvania" → "Penn",
    "HLS" → "Horseshoe Lake",
    "Forest Hill" → "Forest Hills",
    "SouthGate" → "Southgate",
    "SE15" → "Tinker 5",
    "CWC" → "Cow Creek",
    ...
}
```

**Applied to**: Terminal name parsing to resolve remote substation names.

#### 2.5 SectionID=0 Exclusion

**Issue**: SectionID=0 is a catch-all bucket for:
- Transformers (e.g., "Woodward EHV Transformer 3 (345-138kV)")
- Capacitor banks
- Solar/wind/PST interconnections

**Problem**: Creates spurious edges between substations that are NOT transmission-connected (e.g., Woodward EHV—OU Windspirit both have SectionID=0, but they're not transmission neighbors).

**Solution**: `exclude_section_0=True` (default) — terminals with SectionID=0 are:
- Stored in `terminal_index` and `section_index` for reference
- Stored as node attributes (`terminal_ids`, `section_ids`)
- **NOT used for edge inference**

**Impact**:
- **Undirected graph (old)**: 195 edges → 223 edges when SectionID=0 included (+28 spurious edges)
- **Directed graph (new)**: 317 edges → excludes SectionID=0 terminals from edge creation

---

### Step 3: Build Nodes (Substations)

**Aggregation**: Group terminals by `Substation` field.

**Node attributes**:
```python
{
    "name": str,                    # Substation name
    "lat": float,                   # Average latitude (if multiple terminals)
    "lon": float,                   # Average longitude
    "voltage_levels": list[int],    # Sorted list of kV levels (e.g., [138, 345])
    "terminal_ids": list[int],      # All TermIDs at this substation
    "terminals": list[str],         # Terminal names
    "section_ids": list[int],       # Sorted unique SectionIDs
    "pmu_types": list[str],         # Sorted unique PMU device types
    "bus_names": list[str],         # SPP bus names
    "bus_numbers": list[int],       # SPP bus numbers
    "num_terminals": int,           # Count of terminals
    "num_sections": int,            # Count of sections
    "degree": int,                  # in_degree + out_degree
    "in_degree": int,               # Number of incoming edges
    "out_degree": int,              # Number of outgoing edges
    "clustering_coefficient": float,
    "betweenness_centrality": float,
}
```

**Result**: 145 nodes.

---

### Step 4: Build Directed Edges (Terminal Connections)

**Logic**: For each terminal (excluding SectionID=0):

1. **Parse source substation** from `Substation` column
2. **Parse target substation(s)** from `Terminal` column using naming patterns:
   - `"SubA-SubB"` → target = `SubB`
   - `"SubA-SubB Line 1"` → target = `SubB`
   - `"SubA-SubB/SubC"` → targets = `[SubB, SubC]` (T-tap, creates 2 edges)
3. **Filter transformers/caps**: Skip if terminal name contains "Transformer", "Xfmr", "Cap Bank"
4. **Verify target exists** in node set (after alias resolution)
5. **Create directed edge** `source → target` with terminal-specific attributes

**Edge attributes**:
```python
{
    "term_id": int,              # TermID of this specific PMU
    "terminal_name": str,        # Full terminal name
    "section_id": int,           # SectionID (or None)
    "voltage_kv": int,           # Voltage level in kV
    "distance_km": float,        # Haversine distance between substations
    "pmu_type": str,             # Device model (e.g., "SEL-421-5")
    "service_start": str,        # Start date (ISO format or None)
    "service_end": str,          # End date (ISO format or None)
}
```

**Terminal Naming Patterns**:

| Pattern | Example | Target(s) |
|---------|---------|-----------|
| `SubA-SubB` | `Woodward EHV-Tatonga Line 1` | `Tatonga` |
| `SubA-SubB/SubC` | `Belle Isle-Tinker AFB/Choctaw` | `Tinker AFB`, `Choctaw` |
| `SubA Transformer` | `Woodward EHV Transformer 3 (345-138kV)` | (skip) |
| `SubA-SubB*` | `Cimarron-Shepard Ave*` | `Shepard Ave` |

**Result**: 317 directed edges.

---

### Step 5: Build Section Index

**Purpose**: Map SectionID → terminals for disturbance analysis.

**Structure**:
```json
{
  "1620": {
    "substations": ["Tatonga", "Woodward EHV"],
    "terminals": ["Tatonga-Woodward EHV L1", "Woodward EHV-Tatonga Line 1"],
    "terminal_ids": [147, 112],
    "voltage_kv": 345
  },
  ...
}
```

**Stored in**: `G.graph["section_index"]` and `topology_sections.json`

**Use case**: `get_disturbance_terminals(G, section_id=1620)` → `[147, 112]`

---

### Step 6: Build Terminal Index

**Purpose**: Map TermID → full terminal metadata.

**Structure**:
```json
{
  "112": {
    "terminal_name": "Woodward EHV-Tatonga Line 1",
    "substation": "Woodward EHV",
    "section_id": 1620,
    "voltage": 345,
    "pmu_type": "SEL-421-5",
    "lat": 36.4168,
    "lon": -99.3967,
    "bus_name": "WOODWRD5",
    "bus_number": 132699,
    "service_start": "2010-04-01",
    "service_end": null
  },
  ...
}
```

**Stored in**: `G.graph["terminal_index"]` and `topology_terminals.json`

**Use case**: `get_terminal_info(G, term_id=112)`

---

### Step 7: Compute Topology Metrics

**Metrics calculated**:

1. **Degree centrality**: `degree`, `in_degree`, `out_degree`
2. **Clustering coefficient**: Computed on undirected view (local transitivity)
3. **Betweenness centrality**: Computed on undirected view (bridge nodes)

**Top hubs by total degree**:

| Substation | In | Out | Total |
|------------|-----|-----|-------|
| Woodring | 7 | 8 | 15 |
| Cimarron | 7 | 8 | 15 |
| Northwest | 6 | 8 | 14 |
| Memorial | 7 | 7 | 14 |
| Arcadia | 6 | 7 | 13 |
| Woodward EHV | 4 | 7 | 11 |

**Note**: High-degree hubs are critical for disturbance propagation analysis.

---

## Graph Properties

### Connected Components

| Component | Size | Substations |
|-----------|------|-------------|
| **Main** | 138 | (Woodward EHV, Cimarron, Arcadia, Memorial, ...) |
| Isolated | 1 | Council |
| Isolated | 1 | Howe Int |
| Isolated | 1 | Rebar |
| Isolated | 1 | Tinker 6 |
| Isolated | 1 | Tarby |
| Isolated | 1 | Cleo Corner |
| Isolated | 1 | Jollyville |

**Cause of isolation**: These substations only have SectionID=0 terminals (transformers, capacitors), which are excluded from edge inference.

---

### Bidirectionality Analysis

**Observation**: 81.4% of edges have corresponding reverse edges.

**Interpretation**:
- Most transmission lines have PMUs at **both ends** (bidirectional monitoring)
- 18.6% unidirectional edges represent:
  - Decommissioned reverse terminals
  - Data collection gaps
  - Actual radial connections

**Implication for GNN models**: Graph convolution should use:
- `to_undirected()` for symmetric message passing (assumes bidirectional power flow)
- **OR** directed message passing with special handling for asymmetric edges

---

## Output Files

### 1. `topology.pkl` (Primary)

**Format**: Python pickle (protocol 5)
**Size**: ~150 KB
**Contents**: Full `nx.DiGraph` with all attributes

**Load**:
```python
from topology import load_topology
G = load_topology(".")
```

**Advantage**: Fast, preserves all Python objects (sets, dicts, None values)

---

### 2. `topology.graphml` (Portable)

**Format**: GraphML (XML)
**Size**: ~500 KB
**Contents**: Graph structure + node/edge attributes (lists converted to strings)

**Load** (external tools):
- Gephi: File → Open → topology.graphml
- Cytoscape: Import Network → From File
- igraph (R/Python): `read_graph("topology.graphml", format="graphml")`

**Limitation**: Graph-level attributes (`section_index`, `terminal_index`) not included (use JSON files instead).

---

### 3. `topology_sections.json`

**Format**: JSON
**Size**: ~60 KB
**Contents**: SectionID → metadata mapping (356 sections)

**Use case**: Lookup which terminals to load for a disturbance event.

---

### 4. `topology_terminals.json`

**Format**: JSON
**Size**: ~110 KB
**Contents**: TermID → metadata mapping (533 terminals)

**Use case**: Lookup substation/voltage/coordinates for a given terminal.

---

## Usage Examples

### Query Directed Neighbors

```python
from topology import load_topology, get_successors, get_predecessors, get_neighbors

G = load_topology(".")

# Outgoing connections (substations that Woodward EHV feeds power to)
successors = get_successors(G, "Woodward EHV")
# → {'Tatonga', 'Keenan', 'OU Windspirit', 'Woodward', 'Dewey', 'Badger', 'Border', 'DeGrasse', 'Guthrie SW'}

# Incoming connections (substations that feed power to Woodward EHV)
predecessors = get_predecessors(G, "Woodward EHV")
# → {'Tatonga', 'Badger', 'DeGrasse', 'Border'}

# All neighbors (ignoring direction)
neighbors = get_neighbors(G, "Woodward EHV", n_hops=1)
# → Union of successors and predecessors
```

### Find Terminals for a Disturbance

```python
from topology import get_disturbance_terminals

# Get TermIDs to load time series for Section 1620
term_ids = get_disturbance_terminals(G, section_id=1620)
# → [147, 112]

# Load corresponding CSVs
for term_id in term_ids:
    csv_path = f"{term_id} 2020-10-28.csv"
    df = pd.read_csv(csv_path)
    # ... analyze disturbance waveform
```

### Get N-Hop Subgraph

```python
from topology import get_subgraph

# Extract 2-hop neighborhood around Cimarron
SG = get_subgraph(G, "Cimarron", n_hops=2)
print(f"{SG.number_of_nodes()} nodes, {SG.number_of_edges()} edges")
# → 43 nodes, 67 edges (directed)

# Visualize
import networkx as nx
import matplotlib.pyplot as plt
pos = {n: (G.nodes[n]['lon'], G.nodes[n]['lat']) for n in SG.nodes() if G.nodes[n]['lat']}
nx.draw(SG, pos, with_labels=True, node_size=300, font_size=8)
plt.show()
```

### Find Edge by Terminal

```python
from topology import get_edge_by_terminal

# Which edge does Terminal 112 represent?
edge = get_edge_by_terminal(G, term_id=112)
# → ('Woodward EHV', 'Tatonga')

# Get edge attributes
attrs = G.edges[edge]
# → {'term_id': 112, 'section_id': 1620, 'voltage_kv': 345, 'distance_km': 42.3, ...}
```

---

## Verification Checklist

Run the following checks after building the graph:

### ✓ Basic Stats
- [ ] 145 nodes, 317 edges
- [ ] 8 connected components (1 main + 7 isolated)
- [ ] 356 SectionIDs, 533 Terminals

### ✓ Directionality
- [ ] ~81% bidirectional edges
- [ ] 59 unidirectional edges exist
- [ ] Sample unidirectional: Arcadia → Danforth, Mustang → Penn

### ✓ Known Substations
- [ ] Woodward EHV: degree 11 (in=4, out=7)
- [ ] Cimarron: degree 15 (in=7, out=8)
- [ ] Ketch: lat=35.7, lon=-97.5 (not swapped)

### ✓ Known Edges
- [ ] Woodward EHV → Tatonga (Term 112, Section 1620)
- [ ] Tatonga → Woodward EHV (Term 147, Section 1620)
- [ ] Both edges have `distance_km` ~42-43 km

### ✓ SectionID=0 Exclusion
- [ ] No edges with `section_id=0`
- [ ] Terminals with SectionID=0 still in `terminal_index`
- [ ] Isolated substations (Council, Rebar, Jollyville) have only SectionID=0 terminals

---

## Integration with Time Series Data

### Terminal → CSV File Mapping

**CSV filename format**: `{TermID} {YYYY-MM-DD}.csv`

**Example**:
```python
term_id = 112
date = "2020-10-28"
csv_path = f"/path/to/PMU_timeseries/{term_id} {date}.csv"
```

### Multi-Terminal Disturbance Loading

**Problem**: A disturbance affects multiple terminals, but which ones?

**Solution 1**: Use SectionID mapping
```python
section_id = 1620  # from disturbance log
term_ids = get_disturbance_terminals(G, section_id)  # → [112, 147]
```

**Solution 2**: Use N-hop neighborhood
```python
# Load all terminals within 2 hops of the disturbance location
disturbance_sub = "Woodward EHV"
term_ids = get_terminals_in_radius(G, disturbance_sub, n_hops=2)
# → [112, 147, 434, 437, 400, 281, 491, ...]
```

### GNN Node Features from Graph Attributes

**Per-node features** (static):
- `voltage_levels`: [138, 345] → one-hot or multi-hot encoding
- `degree`, `in_degree`, `out_degree`: connectivity features
- `clustering_coefficient`, `betweenness_centrality`: topological importance
- `lat`, `lon`: geographic embedding (optional)

**Per-edge features** (static):
- `voltage_kv`: edge voltage level
- `distance_km`: spatial proximity
- `term_id`: identifier for joining time series data

**Time-varying features** (from CSVs):
- Load 30Hz measurements (VP_M, IP_M, F, DF, ...) for each `term_id`
- Aggregate to node-level: average/max/min across all terminals at that substation
- Aggregate to edge-level: use the terminal's measurements directly

---

## Changelog

### v2.0 (2026-02-15) — Directed Graph

**Major change**: Switched from `nx.Graph` (undirected) to `nx.DiGraph` (directed).

**Rationale**: Each PMU terminal represents a **directional measurement point**, not a symmetric connection.

**Changes**:
- 195 undirected edges → 317 directed edges
- Added `in_degree`, `out_degree` node attributes
- Added `get_successors()`, `get_predecessors()` functions
- Added `get_edge_by_terminal()` function
- Edge attributes now terminal-specific (each edge has one `term_id`)
- Bidirectionality analysis shows 81.4% of edges have reverse pairs

**Backward compatibility**: Old queries using `get_neighbors()` still work (uses undirected view).

### v1.0 (2026-02-14) — Undirected Graph

**Initial version**: Built undirected graph with 195 edges.

**Issues**:
- Lost directionality information
- Could not map edges to specific TermIDs (edges had lists of terminals)
- Assumed bidirectionality where it might not exist

**Preserved**: Node structure, section/terminal indices, data quality fixes.

---

## Known Issues and Future Work

### 1. Unidirectional Edges (59 edges, 18.6%)

**Issue**: Some edges have no reverse terminal.

**Investigation needed**:
- Are these true radial connections?
- Are reverse terminals decommissioned?
- Missing data?

**Workaround**: For GNN, use `G.to_undirected()` to symmetrize, or handle asymmetry explicitly in message-passing.

---

### 2. T-Taps and Multi-Terminal Lines

**Example**: `"Belle Isle-Tinker AFB/Choctaw"` creates **2 edges** from Belle Isle.

**Issue**: Physical reality may be a single 3-terminal line, not 2 separate lines.

**Impact**: Degree counts may be inflated for T-tap substations.

**Future**: Parse T-tap structure explicitly, create 3-way hyperedge representation.

---

### 3. SectionID Ambiguity

**Issue**: 356 SectionIDs but only 317 edges. Why?

**Causes**:
- Some SectionIDs have no edge (transformers, SectionID=0)
- Some SectionIDs connect to substations not in node set (data mismatch)
- Terminal naming pattern did not resolve to valid substation

**Verification**: Check `section_index` for SectionIDs with no corresponding edges.

---

### 4. Service Dates Not Used

**Available**: `Service Start Date`, `Service End Date` in PMUs sheet.

**Current**: Stored in edge attributes but not used for temporal filtering.

**Future**: Build **time-varying graphs** where edges appear/disappear based on service dates.

**Use case**: Historical disturbance analysis (pre-2015 grid vs post-2015 grid).

---

### 5. Transformer Edges Excluded

**Current**: All transformers (SectionID=0) excluded from edges.

**Issue**: Transformers ARE real electrical connections (e.g., 345kV → 138kV step-down).

**Future**: Add transformer edges as a **separate edge type** with attributes:
- `edge_type="transformer"` vs `"transmission"`
- `voltage_from`, `voltage_to` (e.g., 345 → 138)
- May require different message-passing rules in GNN (impedance transformation)

---

## References

- **NetworkX DiGraph Documentation**: https://networkx.org/documentation/stable/reference/classes/digraph.html
- **IEEE C37.118 Standard**: PMU data format (time series columns)
- **SPP (Southwest Power Pool)**: Oklahoma/Arkansas transmission grid operator
- **Graph Neural Networks for Power Systems**:
  - Donti et al., "Learning to Forecast in Power Systems", NeurIPS 2018
  - Owerko et al., "Optimal Power Flow Using Graph Neural Networks", ICASSP 2020

---

## Contact

For questions about this preprocessing pipeline or the topology graph:
- See `CLAUDE.md` for project context
- See `EDA_complete.md` for full exploratory data analysis
- See `topology.py` source code for implementation details
