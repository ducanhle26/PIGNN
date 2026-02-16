# AGENTS.md — PMU Disturbance Analysis

## Build / Run / Test
- **Build topology:** `python PMU_disturbance/topology.py` (parses Excel, builds graph, runs 10 verification checks, saves artifacts)
- **Load in scripts:** `from topology import load_topology; G = load_topology(".")`
- **No formal test suite or linter configured.** Verification is inline via `_run_verification(G)` in `topology.py __main__`.
- **Dependencies:** `networkx`, `openpyxl`, `pickle`, stdlib only. No requirements.txt yet.

## Architecture
- **Single module:** `PMU_disturbance/topology.py` — builds/persists/queries an SPP grid topology (NetworkX graph).
- **Data source:** `AI SUSTEIN PMU Data Supplement.xlsx` (PMUs sheet: 533 rows, Disturbances sheet: 9,369 rows; joined on `SectionID`).
- **Time series:** `PMU_timeseries/{TermID} {YYYY-MM-DD}.csv` — 30 Hz IEEE C37.118 phasor data, ~480 MB/file.
- **Serialized artifacts:** `topology.pkl` (fast load), `topology.graphml`, `topology_sections.json`, `topology_terminals.json`.
- **Graph:** 145 substation nodes, ~195 edges, 6 components. Edges from shared SectionIDs + terminal name parsing. SectionID=0 excluded.
- **Key API:** `build_topology()`, `load_topology()`, `get_neighbors(G, sub, n_hops)`, `get_disturbance_terminals(G, sid)`, `get_neighbor_terminal_ids(G, tid, n_hops)`.
- **EDA docs:** `EDA_complete.md` (primary reference), `EDA_deep.md`, `EDA_timeseries.md`.

## Code Style
- Python 3. No type annotations used; use numpy-style docstrings with Parameters/Returns sections.
- Private helpers prefixed with `_` (e.g., `_haversine_km`, `_parse_terminal_endpoints`).
- Constants are module-level `_UPPER_SNAKE` dicts/strings. Data-quality fixes live in constants (`_KETCH_FIX`, `_BUS_NAME_FIXES`, `_SUB_NAME_ALIASES`).
- Imports: stdlib first, then third-party (`networkx`, `openpyxl`). No relative imports.
- Use `defaultdict` for aggregation. Guard conversions with `_safe_float`/`_safe_int` helpers.
- **Critical domain rule:** Disturbance log timestamps lag real faults by ~1–5 min; always use ±5 min search windows. See CLAUDE.md for full data-quality notes.
