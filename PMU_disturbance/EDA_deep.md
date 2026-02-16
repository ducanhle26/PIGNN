# PMU Disturbance Data — Deep Exploratory Data Analysis

## 1. Data Overview

Three data sources:

| Source | Size | Time Span | Description |
|---|---|---|---|
| Excel: PMUs sheet | 533 valid rows (999 raw, ~466 empty/padding) | 2009–2022 (commissioning dates) | PMU terminal/sensor metadata, 356 unique SectionIDs |
| Excel: Disturbances sheet | 9,369 rows | Jan 2009 – Aug 2022 (~13.6 years) | Disturbance event logs, 765 unique SectionIDs |
| PMU Time Series CSVs | ~480 MB per file, 2,592,000 rows each | 2020-01-01 to 2022-08-30 (~973 days) | High-frequency synchrophasor measurements, 30 samples/sec |

**Key join:** Excel sheets join on `SectionID`. Time series files join to Excel via `TermID` (filename prefix = TermID in PMUs sheet).

**Temporal overlap:** Disturbance logs cover 2009–2022, but PMU time series only cover **2020-01-01 to 2022-08-30** (~2.7 years). Only disturbances within this window can be directly correlated with time series waveforms.

**Scale:** 500+ terminals × ~973 days × ~480 MB/file ≈ **~230 TB raw time series data**.

---

## 2. PMUs Sheet

### 2.1 Column Semantics

| Column | Uniques | Notes |
|---|---|---|
| TermID | 533 | One row per terminal, unique |
| Terminal | 533 | Naming pattern: `"SubstationA-SubstationB"` (501 of 533). 32 non-dash names are generators/transformers (e.g. "Muskogee Unit 5", "Ratliff Transformer 2") |
| Substation | 145 | Physical location grouping |
| Scheme | 467 | Per-scheme identifier. **All schemes map to exactly 1 substation** — scheme is NOT a cross-substation concept |
| Type | 3 values | 1.0 (472 rows), 3.0 (38), 2.0 (23). Meaning unclear — possibly line/transformer/generator |
| Voltage | 9 levels | 0, 12, 24, 34, 69, 138, 161, 345, 500 kV |
| InService | 2009–2022 | Commissioning date. Bulk installed 2009 (103), steady additions through 2022 |
| OutService | mostly 9999-01-01 | 529 active, only 4 retired |
| Latitude/Longitude | per-substation | **Data quality issue:** Ketch substation has lat/lon swapped (-97.5, 35.7). 4 substations (Little Spadra, Helberg, Igo, Branch) are in western Arkansas, outside core Oklahoma footprint |
| SectionID | 356 | **The join key.** A section is a line segment or equipment between substations |
| PMU Type | 13 types | SEL-421-5 (198), SEL-421-3 (187), Ametek (46), SEL-411L-1 (42) dominate |
| SPP Bus Name | 184 | SPP model bus. Some substations map to multiple buses (multi-voltage). **Data quality:** duplicates like "Russet"/"Russett", "Five Tribes"/"FIve Tribes" |
| SPP Bus Number | 183 | Numeric bus ID |

### 2.2 Substation Characteristics

**Sections per substation:** min=1, max=16, mean=3.6, median=3. Most substations have 1–3 sections (98 of 145).

**Top hub substations:**

| Substation | Sections | Terminals | Voltage Levels (kV) |
|---|---|---|---|
| Seminole | 16 | 16 | 138, 345 |
| Cimarron | 14 | 14 | 138, 345 |
| Woodward EHV | 14 | 14 | 138, 345 |
| Muskogee | 13 | 14 | 69, 161, 345 |
| Horseshoe Lake | 13 | 13 | 69, 138 |
| Arcadia | 12 | 12 | 138, 345 |
| Sooner | 12 | 12 | 138, 345 |
| Fort Smith | 11 | 12 | 161, 345, 500 |

**Multi-voltage substations:** 39 of 145 substations operate at >1 voltage level. Fort Smith is the only 3-level station (161/345/500 kV). These are important as voltage transformation points in the grid topology.

### 2.3 SectionID=0 Anomaly

18 PMU rows share SectionID=0 — these span 8 substations and include solar farms (480V), collector circuits (12.5kV), PSTs, and wind interconnections. This appears to be a catch-all bucket for non-standard or non-transmission sections. **No disturbance records exist for SectionID=0.**

---

## 3. PMU Time Series Data

### 3.1 File Structure

Each CSV file follows the naming convention `{TermID} {YYYY-MM-DD}.csv` — one file per terminal per day.

**Example:** `112 2020-10-28.csv` → TermID 112, which maps to **Woodward EHV-Tatonga Line 1**, a 345kV line monitored by a SEL-421-5 PMU.

- **Rows per file:** 2,592,000 (= 30 samples/sec × 86,400 sec/day)
- **File size:** ~480 MB per CSV
- **Sampling rate:** 30 Hz (33.33 ms intervals). Timestamps have millisecond precision.
- **Coverage:** 500+ terminals × ~973 days (2020-01-01 to 2022-08-30)

### 3.2 Columns (IEEE C37.118 Synchrophasor Standard)

20 columns total:

| Group | Columns | Description |
|---|---|---|
| Timestamp | `UTC` | ISO format with milliseconds: `2020-10-28 00:00:00.000` |
| Voltage Magnitude | `VP_M`, `VA_M`, `VB_M`, `VC_M` | Positive-sequence and per-phase (A/B/C) voltage magnitudes in Volts |
| Voltage Angle | `VP_A`, `VA_A`, `VB_A`, `VC_A` | Positive-sequence and per-phase voltage angles in degrees |
| Current Magnitude | `IP_M`, `IA_M`, `IB_M`, `IC_M` | Positive-sequence and per-phase current magnitudes in Amps |
| Current Angle | `IP_A`, `IA_A`, `IB_A`, `IC_A` | Positive-sequence and per-phase current angles in degrees |
| Frequency | `F` | System frequency in Hz (nominal 60 Hz) |
| ROCOF | `DF` | Rate of change of frequency in Hz/s |
| Status | `STAT` | PMU status word (0 = normal operation) |

### 3.3 Signal Characteristics (Terminal 112, 2020-10-28, first 1000 rows — steady-state)

| Signal | Mean | Min | Max | Std | Unit |
|---|---|---|---|---|---|
| VP_M | 205,034 | 204,962 | 205,128 | 34.6 | V (phase-ground) |
| VA_M | 205,065 | 204,969 | 205,175 | 43.7 | V |
| VB_M | 206,006 | 205,922 | 206,086 | 29.4 | V |
| VC_M | 204,034 | 203,960 | 204,134 | 35.1 | V |
| IP_M | 105.93 | 103.25 | 109.47 | 1.23 | A |
| F | 59.9998 | 59.9763 | 60.0171 | 0.014 | Hz |
| DF | 0.001 | -0.012 | 0.014 | 0.005 | Hz/s |

**Voltage level verification:** VP_M ≈ 205 kV phase-to-ground → line-to-line = 205 × √3 ≈ 355 kV. This confirms the 345kV rating from the Excel metadata (actual operating voltage runs slightly above nominal).

**Phase balance:** Max A/B/C voltage imbalance ≈ 1,972 V (mean), which is ~1% — normal for a 345kV line.

**Voltage angles:** VA_A, VB_A, VC_A show identical values in this sample — likely reported relative to the same reference (positive-sequence reference angle rotating at 60 Hz). The angle sweeps ~77° over the 33-second window, consistent with frequency deviations from exactly 60 Hz.

**Frequency:** Extremely tight around 60 Hz (±0.024 Hz). ROCOF (DF) is near zero — this is steady-state operation with no disturbance in this window.

### 3.4 Time Series ↔ Disturbance Alignment

**Critical example: 2020-10-28 was a major ice storm day.** The disturbance sheet records **38 events** across the SPP grid on this date, spanning 07:07 to 22:43. Events hit multiple substations along the 345kV backbone: Cimarron, Woodward EHV, Tatonga, Mathewson, Northwest, Redington, Badger, DeGrasse.

Terminal 112 (`Woodward EHV-Tatonga Line 1`, SectionID 1620) has a **direct disturbance match** at 17:27:05 — "Weather, excluding lightning - Winter Storms", 8 breaker operations. The time series file for this terminal on this day would contain the pre-fault steady state, fault transient, and post-clearing recovery at 30 Hz resolution.

Neighboring sections at Woodward EHV also experienced disturbances:
- SectionID 1621 (Tatonga Line 2): 18:28 — ice storm
- SectionID 1547 (Badger line): 11 events between 18:48–19:44 — repeated trips/recloses
- SectionID 1663 (DeGrasse line): 22:43 — weather

This means **the same ice storm is observable across multiple terminal time series files simultaneously**, enabling multi-channel disturbance analysis and spatial propagation studies.

### 3.5 Data Volume Considerations

| Scope | Files | Raw Size |
|---|---|---|
| 1 terminal, 1 day | 1 | ~480 MB |
| All terminals, 1 day | ~533 | ~250 GB |
| All terminals, 1 year | ~195,000 | ~91 TB |
| Full dataset (973 days) | ~518,000 | ~230 TB |

**Practical approaches:**
- **Event-focused sampling:** Only load time series windows around known disturbance timestamps (e.g., ±5 min around each event)
- **Downsampling:** Reduce from 30 Hz to 1 Hz or 0.1 Hz for trend analysis (voltage sag, frequency deviation)
- **Positive-sequence only:** Use VP_M, VP_A, IP_M, IP_A, F, DF (6 channels) instead of all 19 numeric columns for ~3× compression
- **Feature extraction at source:** Compute per-window statistics (mean, std, min, max, ramp rate) rather than loading raw waveforms

### 3.6 Key Signals for Disturbance Detection

| Signal | What It Reveals | Disturbance Signature |
|---|---|---|
| VP_M | Voltage sag/swell | Sudden drop during fault, recovery after clearing |
| IP_M | Fault current | Spike during fault (can be 10–100× normal) |
| F | System frequency | Dip on generation loss, rise on load loss |
| DF (ROCOF) | Rate of frequency change | Sharp spike at disturbance onset — fastest indicator |
| VA_M/VB_M/VC_M imbalance | Phase asymmetry | Single-line-to-ground faults create imbalance |
| VP_A | Voltage angle shift | Power flow redistribution after topology change |
| STAT | PMU data quality | Non-zero values flag bad data, loss of GPS, etc. |

### 3.7 Disturbance Log ↔ Time Series Misalignment (Critical Finding)

**Plots saved:** `plot_112_2020-10-28_overview.png` and `plot_112_2020-10-28_zoom[1-4].png`

Overlaying disturbance log timestamps on Terminal 112's time series for 2020-10-28 reveals **systematic misalignment** between logged event times and actual signal anomalies. This is a critical issue for any supervised learning pipeline.

#### Observed Misalignment Patterns

**1. Log LAGS the actual disturbance (most common, ~1–5 min delay):**
- SID 1620 (this terminal, logged 17:27:05): Actual voltage dip and current step-change visible at ~17:25–17:26. The log timestamp records the post-clearing or operator acknowledgment time, not fault inception.
- SID 1579/1172 (logged 07:11–07:12): Signal transients visible before the orange timestamp lines — signals already recovering when the log entry was made.
- SID 1500/1501/1502/1606 (cascade logged 13:47): Onset visible at ~13:45, the log timestamps land ~2 minutes into the event.

**2. Signal anomalies with NO log entry:**
- Between 18:30–18:45, multiple voltage spikes and current transients appear in the time series with no corresponding disturbance record at all. These could be: (a) protection system operations not meeting reporting threshold, (b) events on non-instrumented sections, or (c) logging omissions.
- The overview plot shows many small transients throughout the day (especially in the F/DF channels) without any associated log entry.

**3. Post-event topology changes not logged:**
- After the 13:47 cascade, voltage and current settle to a new steady state (~90A vs pre-event ~110A). This permanent power-flow shift from switching/isolation has no corresponding log entry — the topology changed but only the initial fault was logged.

**4. Log entries where signals look normal:**
- Some disturbance log entries (especially from remote sections, e.g., 69kV events at Horseshoe Lake) show no visible effect on this 345kV terminal's signals, as expected — but this means naive windowing around log timestamps will produce "normal-looking" training data for those events.

#### Implications for Modeling

| Issue | Impact | Mitigation |
|---|---|---|
| Log timestamps lag actual events | Supervised labels are offset by ~1–5 min | Use signal-based change-point detection to anchor windows, not log timestamps |
| Unmapped signal anomalies | Missing labels (false negatives for supervised training) | Semi-supervised or self-supervised approach; anomaly detection as pre-filter |
| Post-event topology changes | Persistent state shifts mislabeled as "normal" | Track baseline statistics; detect regime changes |
| Remote events invisible at this terminal | Wrong terminal paired with event | Only use terminals within N-hops of the event; use multi-terminal correlation |
| Multiple events overlapping in time | Window contains signals from >1 cause | Event isolation needed; separate closely-spaced events |

**Recommended windowing strategy:** Rather than centering a fixed window on the log timestamp, use a **wider search window** (e.g., log timestamp ±10 min) and apply change-point detection (VP_M drop, IP_M spike, F deviation) within that window to find the actual event onset. The log timestamp then serves as an approximate anchor, not a precise label.

---

## 4. Disturbances Sheet

### 4.1 Temporal Overlap with Time Series

Of 9,369 disturbance events, those within the time series window (2020-01-01 to 2022-08-30) can be directly paired with PMU waveform data. Events before 2020 are label-only (no corresponding time series).

| Period | Disturbance Events | Time Series Available |
|---|---|---|
| 2009–2019 (~11 years) | ~6,342 | No |
| 2020-01 to 2022-08 (~2.7 years) | ~3,027 | Yes (500+ terminals per day) |

### 4.2 Temporal Patterns

**Year distribution:** Fairly stable at 500–800/year. 2022 is partial (through August: 424 events).

**Strong seasonality:** May is peak (1,526 events) — roughly 4x January (354). Storm season (May–Aug) accounts for 53% of all disturbances.

| Season | Events | Top Cause |
|---|---|---|
| Spring (Mar–May) | 2,852 | Unknown (30.8%), Weather (16.7%) |
| Summer (Jun–Aug) | 3,477 | Unknown (37.0%), Weather excl. lightning (15.4%) |
| Fall (Sep–Nov) | 1,758 | Unknown (36.3%), Weather excl. lightning (18.1%) |
| Winter (Dec–Feb) | 1,282 | Unknown (33.1%), Weather excl. lightning (16.2%) |

**Hourly pattern:** Relatively flat (263–463/hour), slight peak 09:00–13:00 and 18:00–21:00.

**Day of week:** Weekdays slightly higher (1,340–1,497) vs weekends (1,138–1,247).

### 4.3 Event_Location Column

Structured as `"{voltage}KV {equipment_description}"`. Voltage distribution:

| Voltage | Events | % |
|---|---|---|
| 69 kV | 4,569 | 48.8% |
| 138 kV | 2,789 | 29.8% |
| 345 kV | 1,245 | 13.3% |
| 161 kV | 518 | 5.5% |
| 500 kV | 21 | 0.2% |

**Inferred equipment types from text:**
- Transmission lines (contains " to "): 8,178 (87.3%)
- Generator units: 560 (6.0%)
- Transformers: 190 (2.0%)
- Capacitors: 19 (0.2%)
- Other: 422 (4.5%)

### 4.4 Operations Column

Numeric, likely breaker operation count per event. Mode is 2.0 (3,054 events), range 1–28. 215 rows are null. Distribution is heavily right-skewed — 95% of events have <=5 operations.

| Operations | Events |
|---|---|
| 1 | 1,919 |
| 2 | 3,054 |
| 3 | 1,563 |
| 4 | 1,414 |
| 5+ | 1,183 |

### 4.5 Section-Level Disturbance Statistics

**Per-section:** min=1, max=301, mean=12.0, median=5, P75=13, P95=42. Heavy-tailed distribution — a few sections are extreme outliers.

**Most-disturbed sections:**

| SectionID | Events | Voltage | Substation(s) | Terminal(s) |
|---|---|---|---|---|
| 150 | 301 | 69kV | Fixico | Fixico-Weleetka |
| 495 | 157 | 69kV | Horseshoe Lake | Horseshoe Lake-Etowah |
| 80 | 124 | 69kV | Fixico, Forest Hills, Maud Tap | 3-way section |
| 918 | 51 | 138kV | Woodward, Centennial | Woodward-Centennial |
| 886 | 45 | 138kV | Cimarron | Cimarron-El Reno |
| 244 | 43 | 345kV | Muskogee, Fort Smith | Fort Smith-Muskogee |

**Key pattern: 69kV lines dominate the most-disturbed list.** Lower voltage = more exposure, less redundancy.

### 4.6 Temporal Clustering (Repeat Disturbances)

302 sections have same-day repeat disturbances. Top offenders:
- SectionID 60: 96 same-day pairs in 222 total events
- SectionID 129: 85 same-day pairs in 245 events
- SectionID 150: 80 same-day pairs in 301 events

This indicates **storm-driven cascading failures** — a single weather event causes multiple trips/recloses on the same section within hours.

### 4.7 Multi-Section Simultaneous Events (Cascading)

541 timestamps have 2 sections affected simultaneously; 90 timestamps have 3+ sections.

**Largest cascading events:**

| Timestamp | Sections | Cause(s) | Substations |
|---|---|---|---|
| 2019-08-19 13:07 | 7 | Other | — |
| 2013-07-16 20:48 | 6 | Mixed (equipment, weather, lightning) | Stonewall, Hefner, 38th St, Memorial, Belle Isle, Tulsa |
| 2013-03-18 20:28 | 6 | Other, None | Cimarron, Mustang, 38th St, Belle Isle, Tulsa |
| 2013-02-25 18:29 | 6 | Weather | Woodward EHV, Centennial, Windfarm SS, Woodward |
| 2019-05-19 12:02–12:04 | 4+4 | Failed AC Substation Equipment | Muskogee, Seminole, Pecan Creek, Fort Smith |

---

## 5. Cause Column — Deep Analysis for Labeling

### 5.1 Structure

The Cause field has a **two-level format**: `"Prefix - SubCause"` where the prefix is a semi-structured category and the sub-cause is free-text operational narrative.

- 58.2% of rows (5,453) have sub-cause text after " - "
- Sub-cause text length: median=64 chars, mean=103, P95=331, max=1,575

### 5.2 Prefix Label Quality

**95.8% of rows have a clean, standard prefix label.** Only 2.6% (243 rows) have messy/non-standard prefixes, mostly:
- Trailing dashes: "Weather, excluding lightning -" (50), "Lightning -" (17), "Unknown -" (15) — trivially fixable
- Windfarm-specific: "Woodward Area Windfarm, Duration X:XX:XX" (~55 rows) — entire cause string is in prefix, no sub-cause
- Underground cable faults (~20 rows) — similar pattern

**Standard prefix taxonomy (21 categories):**

| Prefix | Count | % | Label Quality |
|---|---|---|---|
| Unknown | 3,227 | 34.4% | **Weak — needs reclassification** |
| Weather, excluding lightning | 1,501 | 16.0% | Clean |
| Weather | 1,291 | 13.8% | Clean but overlaps with above |
| Lightning | 1,042 | 11.1% | Clean |
| Other | 650 | 6.9% | **Weak catch-all** |
| Failed AC Circuit Equipment | 312 | 3.3% | Clean |
| Failed Protection System Equipment | 239 | 2.6% | Clean |
| Human Error | 228 | 2.4% | Clean |
| None | 154 | 1.6% | **Missing label** |
| Failed AC Substation Equipment | 154 | 1.6% | Clean |
| Fire | 117 | 1.2% | Clean |
| Foreign Interference | 89 | 0.9% | Clean |
| Weather, excluding lightning - | 50 | 0.5% | Fixable (trailing dash) |
| Power System Condition | 40 | 0.4% | Clean |
| System Conditions | 20 | 0.2% | Overlaps with above |
| Vegetation | 18 | 0.2% | Clean |
| Lightning - | 17 | 0.2% | Fixable |
| Trees | 8 | 0.1% | Overlaps with Vegetation |
| Environmental | 9 | 0.1% | Clean |
| Contamination | 10 | 0.1% | Clean |
| Animal | 6 | 0.1% | Clean |

### 5.3 Noise and Overlap in Prefix Labels

**Category confusion to resolve:**
1. **"Weather" vs "Weather, excluding lightning"** — 1,291 + 1,501 = 2,792 events with unclear distinction
2. **"Vegetation" vs "Trees"** — 18 + 8 = 26 events, same concept
3. **"Power System Condition" vs "System Conditions"** — 40 + 20, same concept
4. **"Unknown" + "None" + "Other"** — 3,227 + 154 + 650 = 4,031 events (43%) with weak/missing labels

### 5.4 "Unknown" Cause — Reclassification Potential via Sub-Cause Text

3,227 "Unknown" rows — 2,014 (62.4%) have sub-cause text. Using keyword matching on sub-cause text:

| Signal Found | Count | % of Unknown-with-text |
|---|---|---|
| No obvious signal | 1,035 | 51.4% |
| Generic "weather in area" | 413 | 20.5% |
| Weather/Lightning keywords | 154 | 7.6% |
| Equipment failure signal | 94 | 4.7% |
| Clear weather (truly unknown) | 81 | 4.0% |
| Ice/Winter weather | 73 | 3.6% |
| Wind signal | 53 | 2.6% |
| Vegetation | 40 | 2.0% |
| Fire | 31 | 1.5% |
| Vehicle | 19 | 0.9% |
| Animal | 17 | 0.8% |
| Human error | 4 | 0.2% |

**~49% of "Unknown" rows with sub-cause text contain reclassifiable signals.** An LLM could substantially improve this — the sub-cause text contains operational narratives, equipment details, and contextual clues far beyond keyword matching.

### 5.5 Sub-Cause Text — Extractable Structured Information

From the 5,453 rows with sub-cause text:

| Information Type | Mentions | % |
|---|---|---|
| Trip events | 1,290 | 23.7% |
| Breaker operations | 874 | 16.0% |
| Specific PCB numbers | 677 | 12.4% |
| Reclose events | 675 | 12.4% |
| Relay/Protection detail | 667 | 12.2% |
| DTF (Distance To Fault) measurements | 398 | 7.3% |
| Misoperation flags | 328 | 6.0% |
| Transformer/Bank references | 287 | 5.3% |
| Locked-out equipment | 285 | 5.2% |
| MOS (switch) operations | 141 | 2.6% |

**634 rows (6.8%) contain long narratives (>200 chars) with:**
- Root cause identified: 37.2%
- Crew dispatch records: 31.2%
- Notification records: 26.8%
- Event sequences: 21.6%
- Embedded timestamps: 21.1%
- DTF measurements: 15.3%
- Resolution documented: 12.6%
- MW load values: 5.5%

### 5.6 Weather Sub-Cause Detail

3,902 weather/lightning rows, 1,931 with sub-cause text. Extractable weather specifics:
- Storm: 396 mentions
- Ice/Icing: 162
- Wind/High wind: 146
- Tornado: 40
- Snow: 16
- "Clear weather" (in weather-labeled rows — potential mislabel): 3

### 5.7 Special Event Types in Cause

**Oscillation events (22 rows):** Contain frequency (Hz), duration, and root cause. Examples:
- "EI voltage and frequency oscillation at 0.24 Hz, Duration 0:09:04"
- "Redbud Unit 1 2.45Hz oscillation, Duration 2:07:51"
- "Blackwell Wind unstable with Nardin-Chikaskia line open. Severe 3Hz oscillation for 30 minutes"

**Windfarm events (~55 rows):** Woodward Area Windfarm events with duration. Pattern: instability from wind generation control issues.

### 5.8 Cause × Voltage Cross-Tabulation

| Cause | 69kV | 138kV | 161kV | 345kV | 500kV |
|---|---|---|---|---|---|
| Unknown | 1,772 | 907 | 164 | 365 | 9 |
| Weather excl. lightning | 831 | 375 | 78 | 215 | 2 |
| Weather | 795 | 332 | 74 | 86 | 3 |
| Lightning | 600 | 266 | 83 | 91 | 1 |
| Other | 195 | 231 | 22 | 191 | 1 |
| Failed AC Circuit Equip. | 86 | 135 | 20 | 62 | 0 |
| Failed Protection System | 28 | 169 | 18 | 24 | 0 |
| Human Error | 29 | 98 | 23 | 70 | 3 |
| Failed AC Substation Equip. | 21 | 83 | 7 | 40 | 2 |

**Key observations:**
- 69kV dominates weather-related causes (exposed rural lines)
- Failed Protection System Equipment is disproportionately 138kV (70.7%)
- Human Error has a high 345kV share (30.7%) — operator errors at EHV substations
- "Other" shifts toward higher voltages (138kV and 345kV dominate) — generator trips

### 5.9 Labeling Strategy Recommendations

1. **Quick wins (rule-based cleanup):**
   - Fix trailing-dash prefixes (+82 clean labels)
   - Merge Vegetation/Trees, Power System Condition/System Conditions
   - Classify "Unknown" rows with weather/animal/vehicle keywords in sub-cause

2. **LLM-based label extraction from sub-cause text:**
   - Re-classify ~49% of "Unknown" rows (979 events) using the operational narrative
   - Extract structured fields: root cause, equipment involved, weather type, resolution
   - Grade label confidence (high: root cause stated, medium: contextual clues, low: "weather in area")

3. **Weak labeling approach:**
   - Use prefix as **weak label** — 95.8% coverage, known noise in Unknown/Other/None
   - Use sub-cause text as **features for semi-supervised learning**
   - Use temporal/spatial proximity to propagate labels (storms affect nearby sections)

4. **Multi-label potential:**
   - Many events have compound causes (e.g., "Lightning" + "Failed Protection System Equipment" — lightning triggered misoperation)
   - The cascading event analysis shows correlated failures that share a root cause but get labeled differently

---

## 6. Graph / Topology Analysis

### 6.1 Edge Construction Methods

Two methods to infer substation adjacency:

1. **Shared SectionID:** If the same SectionID appears in PMU rows at different substations, those substations are connected → **181 edges**
2. **Terminal naming:** Terminal `"SubA-SubB"` at SubA implies a line to SubB → **139 edges**

Overlap: 105 edges found by both methods. Combined: **215 unique edges** connecting **143 substations** (2 isolated: lacking connection data).

### 6.2 Section Types

**146 of 356 SectionIDs span multiple substations** (these are transmission lines). The remaining 210 are single-substation sections (transformers, generators, bus sections, capacitors).

**Multi-substation section patterns:**
- **2-substation sections (most common):** Simple point-to-point lines, e.g., SectionID 1483: Arcadia–Northwest 345kV
- **3-substation sections:** T-tapped lines or 3-terminal lines, e.g., SectionID 416: Tulsa–Belle Isle–38th St 138kV (terminal names show pattern "SubA-SubB/SubC")
- **SectionID 0 (anomaly):** 18 PMU rows across 8 substations — catch-all for solar/wind/PST installations

### 6.3 Graph Properties

| Metric | Value |
|---|---|
| Nodes (substations) | 143 in graph |
| Edges | 215 |
| Connected components | 3 (main: 138, plus {Fixico, Forest Hills, Maud Tap} and {Howe Int, Tarby}) |
| Diameter (main component) | 17 hops |
| Average shortest path | 4.38 hops |
| Mean degree | 3.0 |
| Median degree | 2 |
| Max degree | 12 (Sooner, Mustang) |
| Mean clustering coefficient | 0.217 |

### 6.4 Degree Distribution

| Degree | Substations |
|---|---|
| 1 | 25 (leaf/radial) |
| 2 | 51 (pass-through) |
| 3 | 33 |
| 4 | 13 |
| 5 | 7 |
| 7+ | 14 (hubs) |

The network follows a **hub-and-spoke topology** typical of power grids: many leaf/pass-through nodes, a few highly connected hubs.

### 6.5 Hub Substations

| Substation | Degree | Key Neighbors |
|---|---|---|
| Sooner | 12 | Cow Creek, Mustang, Otter, Spring Creek, White Eagle, Woodward, ... |
| Mustang | 12 | 38th St, Cimarron, Division, El Reno, Penn, Sooner, ... |
| Woodward | 10 | Centennial, Woodward EHV, Windfarm SS, Sooner, Otter, ... |
| Otter | 9 | Cow Creek, Mustang, Sooner, Woodring, Woodward, ... |
| Cimarron | 8 | Division, Draper, El Reno, Minco, Mustang, Northwest |
| Woodward EHV | 8 | Badger, Beaver County, Border, DeGrasse, Tatonga, Woodward |
| Gracemont | 8 | Council, Jollyville, Minco, Mustang, Otter, Rebar, Sooner, Woodward |
| Woodring | 8 | Cottonwood Creek, Cow Creek, Fairmont, Hunter, Otter, Pintail |

### 6.6 Clustering — Dense Subgraphs

Several substation groups form **fully connected cliques** (clustering coefficient = 1.0):
- **Jollyville, Council, Rebar** (degree 7 each) — all 7 neighbors shared, forming a dense central Oklahoma cluster with Sooner/Mustang/Gracemont/Otter/Woodward
- **Otter** (clustering 0.639, degree 9) — highly meshed
- **Woodward** (clustering 0.467, degree 10) — partially meshed

This reflects **meshed 345kV backbone** connecting generation hubs (Sooner, Mustang generators) with a more **radial 69kV/138kV distribution** structure at the periphery.

### 6.7 N-Hop Reachability

From key substations, how many substations are reachable within N hops:

| Start | 1-hop | 2-hop | 3-hop | 4-hop | 5-hop |
|---|---|---|---|---|---|
| Mustang | 13 | 34 | 57 | 77 | 93 |
| Sooner | 13 | 27 | 54 | 71 | 81 |
| Cimarron | 9 | 31 | 56 | 81 | 102 |
| Arcadia | 8 | 26 | 60 | 91 | 110 |
| Northwest | 8 | 24 | 54 | 87 | 107 |
| Muskogee | 6 | 15 | 33 | 62 | 93 |
| Russett | 6 | 10 | 16 | 18 | 19 |

**Observation:** Mustang and Sooner reach the most substations at 1–2 hops (central position). Russett is in a peripheral subgraph (southern Oklahoma). Arcadia/Northwest grow fastest at 3–5 hops due to connecting western and eastern halves of the network.

### 6.8 Geospatial

- **Core coverage:** Oklahoma (lat ~34–37, lon ~-100 to -95)
- **Western Arkansas extension:** Little Spadra, Helberg, Igo, Branch (Fort Smith area)
- **Data quality:** Ketch substation has lat/lon swapped
- **Edge distances:** median=18.4 km, P75=37.7 km. 3 co-located pairs (<1km): Fairmont–Plainsmen, Conoco–Continental Empire, Tinker 5–Tinker 6

---

## 7. Cross-Sheet Join Analysis

### 7.1 Coverage Gap

| Category | SectionIDs | Disturbance Events |
|---|---|---|
| Matched (in both sheets) | 317 | 4,261 (45.5%) |
| Disturbance-only (no PMU) | 448 | 4,922 (52.5%) |
| PMU-only (no disturbance) | 39 | 0 |
| Null SectionID | — | 186 (2.0%) |

**52.5% of disturbance events have no matching PMU.** These sections exist in the grid but lack PMU instrumentation. The most active unmonitored sections:
- SectionID 129: 245 events (no PMU)
- SectionID 60: 222 events (no PMU)
- SectionID 1206: 210 events (no PMU)

### 7.2 Implications for Modeling

- Joining on SectionID gives you 4,261 disturbance events with full PMU metadata (location, voltage, equipment type, bus identity)
- For the remaining 4,922 events, you'd need to infer location/voltage from Event_Location text parsing
- The 39 PMU-only sections (no disturbances) may represent new installations or very reliable infrastructure

---

## 8. Ideas for Further Analysis

### 8.1 Time Series + Disturbance Labels (Core ML Pipeline)
- **Disturbance classification from waveforms:** Use PMU time series windows around known disturbance timestamps as input, cause prefix as label. The ~3,027 disturbances in the 2020–2022 window provide training data, with 500+ concurrent terminal signals per event.
- **Anomaly/fault detection:** Train on steady-state windows (no disturbance), detect deviations. VP_M drops, IP_M spikes, F/DF excursions, and phase imbalance are key features.
- **Multi-terminal fusion:** For each disturbance, load time series from the affected terminal AND neighboring terminals (1-hop, 2-hop on the topology graph). Fault propagation signatures differ by cause type.
- **Pre-fault vs post-fault signatures:** Some causes (vegetation, equipment degradation) may show pre-fault anomalies hours/days before the trip — compare with sudden causes (lightning) that have no precursor.

### 8.2 Cause Labeling (Label Engineering)
- **LLM label extraction from sub-cause text:** Re-classify ~49% of "Unknown" rows (979 events). Extract structured fields: root cause, equipment involved, weather type, resolution, severity.
- **Time-series-informed labeling:** For "Unknown" cause events in the 2020–2022 window, the PMU waveform itself may reveal the cause type (lightning has distinct high-frequency transient; ice causes gradual sag).
- **Weak supervision pipeline:** Combine rule-based prefix cleanup + LLM sub-cause extraction + waveform-based classification + temporal/spatial propagation for robust multi-label classification.
- **Label confidence scoring:** Grade each label (high: root cause stated in text + confirmed by waveform; medium: contextual clues; low: "weather in area" or Unknown).
- **Cross-validation across modalities:** Use Cause text labels to train a waveform classifier, then use the waveform classifier to audit/correct text labels. Disagreements flag mislabeled events.

### 8.3 Graph-Based
- **Spatial-temporal graph neural network:** Nodes = terminals/substations with time series features, edges = topology. Predict disturbance propagation, classify fault type, or detect emerging events.
- **Vulnerability analysis:** Overlay disturbance frequency on the topology graph — which hub substations are most vulnerable?
- **N-hop impact radius:** For each disturbance, load time series from 1-hop, 2-hop, 3-hop neighbor terminals within a time window. Measure how far voltage/frequency disturbances propagate.
- **Community detection:** Identify grid protection zones from the topology structure. Validate against actual cascading patterns.

### 8.4 Temporal
- **Recurrence prediction:** Given a section's disturbance history + recent time series features, predict time-to-next-event.
- **Storm event segmentation:** Group disturbances within temporal windows into "storm events" spanning multiple sections (e.g., 2020-10-28 ice storm = 38 events across the 345kV backbone).
- **Trend analysis:** Are certain sections getting worse over time? Compare time series baseline statistics year-over-year for aging infrastructure detection.
- **Event-window optimization:** Determine optimal pre/post-event window sizes for different cause types by analyzing when signals first deviate and when they recover.

### 8.5 Spatial
- **PMU placement optimization:** The 448 unmonitored section IDs with disturbance history suggest gaps in PMU coverage. However, neighboring terminals' time series may still capture these events (observable through voltage/frequency propagation).
- **Geospatial risk mapping:** Combine lat/lon, voltage level, disturbance frequency, and time series health metrics for spatial risk heat maps.

### 8.6 Data Engineering Considerations
- **Event-focused extraction:** Rather than loading full day files (~480 MB each), extract ±5 min windows around known disturbance timestamps. For ~3,027 events × 500 terminals × 10 min × 30 Hz = manageable dataset.
- **Positive-sequence reduction:** Use VP_M, IP_M, VP_A, IP_A, F, DF (6 channels) for ~3× reduction vs all 19 numeric columns. Phase-level (A/B/C) data adds value mainly for fault type classification (SLG vs LL vs 3-phase).
- **Downsampling tiers:** 30 Hz for transient analysis (fault clearing in ~3–5 cycles = 50–80 ms), 1 Hz for event-level features, 1/60 Hz for daily trends.
- **Negative sampling:** For each disturbance window, also sample a "normal" window from the same terminal on a disturbance-free day as a control.
