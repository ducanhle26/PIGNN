# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

PMU (Phasor Measurement Unit) disturbance analysis for the SPP (Southwest Power Pool) power grid — primarily Oklahoma with western Arkansas extension. Three data sources: PMU metadata, disturbance event logs (2009–2022), and high-frequency PMU time series (2020–2022).

**Primary reference: `EDA_complete.md`** — comprehensive EDA combining all three data sources, physics-based signal descriptions, 2020-10-28 ice storm case study, integration challenges, and model building ideas.

Also available: `EDA_deep.md` (original metadata/topology EDA), `EDA_timeseries.md` (time series case study only).

## Data Sources

### Excel: `AI SUSTEIN PMU Data Supplement.xlsx` (two sheets joined by `SectionID`)

- **PMUs** (533 valid rows): Terminal/sensor metadata — 145 substations, 356 sections, 9 voltage levels (69–500kV), 13 PMU types. Terminal names encode topology: `"SubstationA-SubstationB"` means a line between those substations.
- **Disturbances** (9,369 rows): Events with Timestamp, Event_Location (free text, parseable for voltage/equipment), Cause (two-level: prefix category + free-text sub-cause), Operations (breaker operation count), SectionID.

### PMU Time Series CSVs: `{TermID} {YYYY-MM-DD}.csv`

- **500+ terminals per day**, covering **2020-01-01 to 2022-08-30** (~973 days)
- **30 Hz sampling** (2,592,000 rows/file, ~480 MB/file, ~230 TB total)
- **20 columns** per IEEE C37.118: voltage phasors (VP_M/VA_M/VB_M/VC_M magnitudes + angles), current phasors (IP_M/IA_M/IB_M/IC_M + angles), frequency (F), ROCOF (DF), status (STAT)
- **Filename TermID maps to PMUs sheet TermID** — this is the join key to get substation, voltage, SectionID, coordinates
- **Only ~3,027 disturbance events fall within the time series window** (2020–2022). Pre-2020 disturbances are label-only.

## Key Structural Facts

- **Excel join is many-to-many** on SectionID. 317 shared IDs; 448 disturbance-only SectionIDs (no PMU); 39 PMU-only.
- **52.5% of disturbances have no matching PMU** — these are unmonitored grid sections.
- **SectionID=0 is a catch-all bucket** (18 PMU rows, 0 disturbances) for solar/wind/PST installations.
- **Time series ↔ disturbance alignment:** Each disturbance has a millisecond-precision timestamp. The corresponding terminal's CSV for that date contains the fault waveform. Neighboring terminals on the topology graph provide multi-channel context.

## Topology / Graph

**Module: `topology.py`** — builds, persists, and queries the grid topology as a **directed NetworkX MultiDiGraph**.

```python
from topology import build_topology, load_topology, get_neighbors, get_successors, get_predecessors
G = load_topology(".")  # loads from topology.pkl (nx.MultiDiGraph)
```

**Critical Concept**: **Each PMU terminal = one directed edge**. Parallel transmission lines (e.g., Line 1 and Line 2) between the same substations create **multiple parallel edges**. 83.5% of edges are bidirectional; 16.5% are unidirectional (one terminal missing/decommissioned).

**Graph stats (SectionID=0 excluded):**
- **145 nodes** (substations)
- **357 directed edges** (one per PMU terminal, excluding T-taps which create 2)
  - 298 edges form 149 bidirectional pairs (83.5%)
  - 59 unidirectional edges (16.5%)
  - 31 substation pairs have parallel edges (2-3 lines between same locations)
- **8 components** (1 main with 138 nodes, 7 isolated)
- **356 SectionIDs**, **533 terminals**

**Top hubs by total degree (in+out):** Woodring (15), Cimarron (15), Draper (13), Woodward EHV (13), Muskogee (13), Mathewson (12).

**Isolated substations**: Council, Howe Int, Rebar, Tinker 6, Tarby, Cleo Corner, Jollyville — all have only SectionID=0 terminals (transformers/caps), excluded from edge inference.

**Edge construction**: Terminal naming pattern `"SubA-SubB Line 1"` at SubA creates directed edge `SubA → SubB`. Reverse edge exists only if corresponding terminal exists at SubB.

**Output files:** `topology.pkl` (fast load), `topology.graphml` (portable), `topology_sections.json`, `topology_terminals.json`, `topology_preprocessing.md` (full documentation).

**Key functions:**
- `build_topology()`, `load_topology()`
- `get_neighbors(G, sub, n_hops)` — undirected neighbors (ignores edge direction)
- `get_successors(G, sub)` — outgoing edges (SubA → SubB)
- `get_predecessors(G, sub)` — incoming edges (SubA ← SubB)
- `get_subgraph()`, `get_terminals_for_substation()`, `get_terminals_in_radius()`
- `get_disturbance_terminals(G, section_id)`, `get_neighbor_terminal_ids(G, term_id, n_hops)`
- `get_section_info()`, `get_terminal_info()`, `get_edge_by_terminal(G, term_id)`

**Data quality fixes applied:** Ketch lat/lon swap, SPP Bus Name typos, voltage V→kV conversion, substation name aliases (38th Street→38th St, etc.), SectionID=0 excluded from edges.

**See `topology_preprocessing.md` for complete documentation** of directed graph construction, data quality fixes, bidirectionality analysis, and usage examples.

## Cause Column — Labeling Potential

The Cause field is **the most information-rich column** and the primary candidate for label engineering.

**Structure:** `"Prefix - SubCauseText"` — 95.8% have a clean prefix category; 58.2% have free-text sub-cause narrative.

**Label noise:** 43% of events are Unknown/None/Other (weak labels). However, **~49% of "Unknown" rows contain reclassifiable signals** in sub-cause text (weather mentions, equipment failures, animals, vehicles, etc.).

**Sub-cause text contains extractable structured information:** trip events (23.7%), breaker IDs (12.4%), relay/protection details (12.2%), DTF measurements (7.3%), misoperation flags (6.0%). 634 rows have detailed operational narratives (>200 chars) with root causes, crew dispatch records, timestamps, and MW values.

**Labeling strategy:**
1. Rule-based cleanup: fix trailing dashes, merge synonymous categories (Vegetation/Trees, etc.)
2. LLM extraction from sub-cause text: re-classify unknowns, extract structured fields (weather type, equipment, root cause)
3. Time-series-informed labeling: waveform signatures differ by cause (lightning = fast transient, ice = gradual sag, equipment = sudden step change). Use waveform classifiers to audit/correct text labels.
4. Weak supervision: use prefix as weak label + sub-cause as features + waveform features + spatial/temporal propagation

## Disturbance Log ↔ Time Series Misalignment (Critical)

Plotting PMU time series with disturbance log timestamps overlaid reveals **systematic misalignment** (see `plot_112_2020-10-28_*.png`):

- **Log timestamps lag actual events by ~1–5 minutes** — logs record operator acknowledgment or post-clearing time, not fault inception
- **Signal anomalies exist with NO log entry** — transients visible in voltage/current/frequency that were never logged
- **Post-event topology changes not logged** — permanent power-flow shifts after switching/isolation are invisible in the log
- **Remote events invisible at monitored terminal** — a 69kV fault may not visibly affect a 345kV terminal's signals

**Implication:** Do NOT use log timestamps as precise labels. Use a **wide search window** (log time ±5 min) with change-point detection on the actual signal to anchor training windows. Treat the disturbance log as an approximate, noisy, incomplete label source.

**Quantified from 2020-10-28 case study (EDA_timeseries.md):**
- Most common offset: **~170 seconds** (~3 min operator delay). Range: –240s to +140s.
- Disturbance log captures only **14% of detectable signal anomalies** during an ice storm.
- Top unlabeled events (VP_M change >1000V) confirmed real across **11/11 terminals** — these are major grid faults with no log entry.
- 03:00–06:00 window: **308 signal anomalies, zero log entries** (operators overwhelmed or offline).
- **Permanent lockouts** (voltage drops to 0kV) are not explicitly logged — only visible in the time series.
- Same ice storm gets 6+ different cause label strings across categories ("Weather", "Equipment Failure", "Unknown", "None").

## Data Quality Issues

- **Ketch substation:** lat/lon swapped (-97.5, 35.7 instead of 35.7, -97.5)
- **SPP Bus Name typos:** "Russet"/"Russett", "Five Tribes"/"FIve Tribes", "Draper"/"Draper Lake" share bus names
- **PMU sheet has ~466 empty/padding rows** (999 raw, 533 valid)
- **Cause prefix inconsistencies:** "Weather" vs "Weather, excluding lightning" distinction unclear; trailing-dash variants exist


<claude-mem-context>

</claude-mem-context>