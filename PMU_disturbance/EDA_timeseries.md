# PMU Time Series EDA — Subgraph Case Study

**Date:** 2020-10-28 (October Ice Storm)
**Focus terminal:** 112 (Woodward EHV–Tatonga Line 1, 345kV, SectionID 1620)
**Subgraph:** 11 terminals across 8 substations, 0–5 hops from Woodward EHV hub

---

## 1. Subgraph Structure

| Substation | Terminal(s) | SectionID | Voltage | Hops from WWD EHV |
|---|---|---|---|---|
| **Woodward EHV** | 112, 281, 434 | 1620, 1663, 1621 | 345kV | 0 (hub) |
| Tatonga | 147, 437 | 1620, 1621 | 345kV | 1 |
| DeGrasse | 491 | 1663 | 345kV | 1 |
| Badger | 400 | 1547 | 345kV | 1 |
| Cimarron | 189 | 1497 | 345kV | 3 |
| Mustang | 432 | 1051 | 69kV | 4 |
| 38th St | 253 | 1051 | 69kV | 5 |
| Penn | 169 | 998 | 138kV | 5 |

**Key structure:** Sections 1620 and 1621 are **parallel lines** between Woodward EHV and Tatonga. Terminals 112/147 and 434/437 are pairs on opposite ends of the same lines.

**Data:** 11 CSV files, each ~460 MB, 2,592,000 rows (30Hz × 86,400 seconds). 20 IEEE C37.118 columns.

---

## 2. Disturbance Log vs Signal Reality

38 disturbance events were logged on 2020-10-28 across the SPP network. All 7 SectionIDs in the subgraph have log entries.

### 2.1 Matched Event Timeline

| Logged Time | Section | Description | Cause Label | Signal detected at |
|---|---|---|---|---|
| 09:53:03 | 998 | Penn–Hobby Lobby 138kV | "Weather, excluding lightning" | ~09:49:02 (–240s) |
| 11:11:00 | 1051 | 38th St–Mustang 69kV | "Weather, excluding lightning" | ~11:08:08 (–172s) |
| 13:20:29 | 1497 | Cimarron–Shepard 345kV | "Weather – line fault on apex side" | ~13:17:38 (–171s) |
| 17:27:05 | 1620 | WWD EHV–Tatonga L1 345kV | "Weather – Winter Storms" | ~17:26:10 (–55s IP) |
| 18:28:18 | 1621 | WWD EHV–Tatonga L2 345kV | "Weather – Ice Storm" | ~18:30:38 (+140s VP) |
| 18:28–19:44 | 1547 | Badger–WWD EHV 345kV | "Weather – PCB 388 outage. Ice Storm" | 10 events in 76 min |
| 22:43:30 | 1663 | WWD EHV–DeGrasse 345kV | "Weather, excluding lightning" | ~22:41:06 (–144s) |

### 2.2 Systematic Timestamp Misalignment

**Log timestamps consistently lag actual signal events.** Measured offsets:

| Event | Offset (seconds) | Notes |
|---|---|---|
| S998 Penn | **–240s** (4 min early) | Detected in signal 4 minutes before log |
| S1051 38th-Mustang | **–172s** (2.9 min) | All 11 terminals show simultaneous VP anomaly |
| S1497 Cimarron | **–171s** (2.9 min) | Very consistent with S1051 |
| S1620 WWD-Tatonga L1 | **–55s** (IP_M) / **+20s** (VP_M) | Current precedes voltage |
| S1621 WWD-Tatonga L2 | **+140s** (VP_M) | Only event where log precedes signal |
| S1547 Badger-WWD | **–25s** | Consistent across all terminals |
| S1663 WWD-DeGrasse | **–144s** (2.4 min) | Clear signal on marked terminals |

**Key finding:** The dominant offset is **~170 seconds (~3 minutes)**, likely representing operator acknowledgment/logging delay. But offsets range from –240s to +140s, making log timestamps unreliable for precise event labeling. Some events may have been logged after manual review of SCADA alarms rather than at fault inception.

### 2.3 Label Inconsistency

The **same ice storm** is labeled differently across sections:

| Section | Cause Label |
|---|---|
| 998 | "Weather, excluding lightning" |
| 1051 | "Weather, excluding lightning" |
| 1497 | "Weather, excluding lightning – Line fault on apex side of line." |
| 1620 | "Weather, excluding lightning – Winter Storms" |
| 1621 | "Weather, excluding lightning – Ice Storm" |
| 1547 | "Weather, excluding lightning – PCB 388 was on outage. Ice Storm" |
| 1663 | "Weather, excluding lightning" |

Additionally, nearby sections not in this subgraph labeled the same storm as:
- "Failed AC Circuit Equipment – ice storm" (S1500, S1501, S1502, S1606)
- "Unknown – ice storm" (S1356)
- "None" (S1578)

**Implication:** A classification model using cause labels must normalize these: same physical cause → 6+ different label strings, split across at least 3 prefix categories.

---

## 3. Unlabeled Signal Events

### 3.1 Scale of the Problem

Scanning Terminal 112 for voltage anomalies (VP_M rolling change > 80V in 5-second windows):

| Metric | Count |
|---|---|
| Total anomalies detected | 990 |
| Matched to ±5 min of any log entry | 138 (14.0%) |
| **UNLABELED** | **852 (86.0%)** |

The disturbance log captures only **14% of detectable signal anomalies** on this day.

### 3.2 Anomaly Magnitude Distribution

| VP_M change threshold | Total | Logged | Unlabeled | % Logged |
|---|---|---|---|---|
| ≥ 80V | 990 | 138 | 852 | 14.0% |
| ≥ 100V | 313 | 49 | 264 | 15.7% |
| ≥ 150V | 49 | 11 | 38 | 22.4% |
| ≥ 200V | 27 | 8 | 19 | 29.6% |
| ≥ 300V | 15 | 5 | 10 | 33.3% |
| ≥ 500V | 6 | 1 | 5 | 16.7% |
| ≥ 1000V | 3 | 1 | 2 | 33.3% |

Even at the **≥300V threshold** (clearly significant events), only 33% have log entries. Two events exceeding 1000V are completely unlabeled.

### 3.3 Cross-Terminal Verification

All top 10 unlabeled events were verified across all 11 terminals:

| Event Time | VP change (T112) | Visible on N/11 terminals | Classification |
|---|---|---|---|
| 05:12:56 | 1,361V | **11/11** | Grid-wide fault: VP range 33kV at hub, 4kV at 69kV terminals |
| 03:29:51 | 1,035V | **11/11** | Grid-wide fault: Tatonga VP range 42kV, 443A current swing |
| 03:01:56 | 832V | **11/11** | Grid-wide fault: Cimarron VP range 35kV |
| 07:34:05 | 662V | **11/11** | Local fault near WWD: 9kV range at hub, 400V at distant terminals |
| 01:28:40 | 652V | **11/11** | Grid-wide fault: Cimarron VP range 87kV (!) |
| 14:00:16 | 461V | **9/11** | Local event: clear spatial gradient from hub outward |
| 11:29:06 | 455V | **8/11** | Local event: WWD/Tatonga/DeGrasse affected, not Penn/38th |
| 15:00:20 | 398V | **11/11** | Grid-wide: clear gradient 345kV >> 69kV |
| 15:30:37 | 364V | **9/11** | Local: WWD-Tatonga lines affected (shift ~350V/700V) |

**Conclusion:** These are **real grid events** — confirmed by multi-terminal visibility — that are simply not in the disturbance log. The early morning events (01:00–05:00) are major faults, possibly on sections that don't have a PMU entry or sections where the operator didn't create a log entry.

---

## 4. Ice Storm Progression: Hourly Analysis

### 4.1 Voltage Baseline Trends

The ice storm tells a clear story through hourly VP_M (positive-sequence voltage):

| Hour | WWD EHV(L1) | Tatonga(L1) | Badger | DeGrasse | Cimarron | Penn | 38th St |
|---|---|---|---|---|---|---|---|
| 00:00 | 205.0kV | 206.3kV | 203.4kV | 205.3kV | 202.2kV | 81.2kV | 40.4kV |
| 09:00 | 204.9kV | 206.9kV | 203.5kV | 205.2kV | 201.5kV | 81.2kV | 40.4kV |
| 15:00 | 205.7kV | 207.2kV | 203.5kV | 205.9kV | **199.0kV** | 80.2kV | 40.0kV |
| 18:00 | 204.3kV | 205.8kV | 203.4kV | 204.6kV | **198.9kV** | 80.7kV | 40.1kV |
| 19:00 | 204.4kV | 205.8kV | 203.0kV | 204.7kV | **0.2kV** | 80.7kV | 40.1kV |
| 21:00 | 204.1kV | 205.6kV | 203.3kV | 204.4kV | **0.2kV** | 81.1kV | 40.3kV |
| 22:00 | **0.3kV** | **0.3kV** | 202.2kV | 203.5kV | **0.2kV** | 81.1kV | 40.3kV |
| 23:00 | **0.3kV** | **0.3kV** | 201.9kV | 201.9kV | **0.2kV** | 81.1kV | 40.3kV |

**Cascading line losses:**
1. **Cimarron** drops to 0.2kV between 18:00–19:00 (Section 1497 tripped and locked out)
2. **Woodward EHV L1 + Tatonga L1** (Section 1620) drop to 0.3kV between 21:00–22:00 (permanent lockout)
3. **Badger** and **DeGrasse** survive but voltage drops progressively (202→201.9kV) under increasing load
4. **Penn** and **38th St** (different part of the grid) maintain stable voltage throughout

### 4.2 Current Redistribution (Cascading Load Shift)

| Hour | Badger (A) | DeGrasse (A) | Penn (A) | Notes |
|---|---|---|---|---|
| 09:00 | 239 | 75 | 62 | Normal |
| 18:00 | 117 | 71 | 355 | Cimarron about to trip |
| 19:00 | 114 | 88 | 503 | Cimarron dead, Penn absorbs |
| 21:00 | **455** | **131** | 462 | Major redistribution |
| 22:00 | **510** | **205** | 571 | WWD L1 dead, remaining lines overloaded |
| 23:00 | **816** | **442** | 464 | Badger current 3.4× normal |

**Badger goes from 239A to 816A** — a 3.4× increase as it absorbs load from tripped lines. This is classic N-k cascading failure dynamics.

### 4.3 Parallel Line Dynamics (Sections 1620 vs 1621)

Sections 1620 (Line 1) and 1621 (Line 2) are parallel lines between Woodward EHV and Tatonga:

- **Before any trips:** Both lines track identically (±0.0kV difference, identical currents ±1A)
- **After logged trips (17:27 and 18:28):** Both lines still show ~204kV → the trips were **followed by successful auto-reclosure**
- **After 22:41 (DeGrasse trip):** Line 1 drops to 0.3kV (permanent lockout), Line 2 survives at 201.5kV with 193A (was 70A) → picked up all the load
- **By 23:30:** Line 1 still dead (0.3kV), Line 2 at 201.9kV but only 86A → load shedding or further topology changes

**Critical insight:** The disturbance log records trips at 17:27 and 18:28, but the lines actually reclosed successfully. The **permanent lockout** of Line 1 happened around 22:00 and is NOT explicitly logged for Section 1620. The log only has the DeGrasse trip at 22:43. This is a **hidden cascading failure** — the real permanent loss is invisible in the log.

### 4.4 Anomaly Density Over Time

| Hour | Total | Logged | Unlabeled | Pattern |
|---|---|---|---|---|
| 00:00 | 17 | 5 | 12 | Storm beginning |
| 03:00 | 52 | 0 | **52** | ZERO logged, all unlabeled |
| 04:00 | 65 | 0 | **65** | Peak of unlabeled activity |
| 05:00 | 82 | 0 | **82** | Highest unlabeled hour |
| 06:00 | 109 | 0 | **109** | Maximum total anomalies |
| 07:00 | 64 | 25 | 39 | First logged morning events |
| 09:00 | 79 | 26 | 53 | Storm hitting eastern sections |
| 13:00 | 63 | 40 | 23 | Best logged-to-total ratio |
| 14:00 | 77 | 8 | 69 | Drops back to mostly unlabeled |
| 16:00–17:00 | 9 | 0 | 9 | Quiet before hub cascade |
| 18:00–19:00 | 36 | 13 | 23 | Hub cascade events |

**The 03:00–06:00 window has 308 anomalies with ZERO log entries.** This suggests either: (a) operators were asleep/overwhelmed, (b) the events were on unmonitored sections, or (c) the logging system was down. The waveforms show these are major fault events visible across all terminals.

---

## 5. Signal Characteristics by Event Type

| Event | VP drop (V) | VP stability (post/pre std ratio) | IP spike (A) | F deviation (Hz) | ROCOF max |
|---|---|---|---|---|---|
| Penn Weather 138kV | 51 | 0.6× | 1.3 | 0.018 | 0.014 |
| 38th-Mustang 69kV | 2,008 | 0.3× | 4.8 | 0.013 | 0.090 |
| Cimarron 345kV | 4,487 | 0.1× | 9.1 | 0.005 | 0.350 |
| WWD-Tatonga L1 trip | 305 | 0.4× | 1.8 | 0.027 | 0.020 |
| WWD-Tatonga L2 trip | 416 | 0.4× | 1.8 | 0.013 | 0.045 |
| Badger-WWD trip | 14,039 | 0.1× | 46.2 | 0.083 | 0.500 |
| UNLABELED 01:28 | 234 | 0.2× | 7.5 | 0.025 | 0.035 |
| UNLABELED 03:01 | 780 | 0.2× | 23.9 | 0.037 | 0.450 |
| UNLABELED 05:12 | 183 | 0.7× | 1.0 | 0.006 | 0.020 |

**Patterns:**
- **Severe faults** (Badger, Cimarron): VP drops >4,000V, post-event std ratio <0.2 (voltage stabilizes at new level), high ROCOF
- **Moderate trips** (WWD-Tatonga lines): VP drops 300–400V, std ratio 0.4 (some oscillation post-event)
- **Remote/mild events** (Penn): VP drop <100V, small IP spike — barely visible at the measurement point
- **VP drop scales with proximity and voltage level** — bigger drops at the faulted section, smaller at distant terminals

---

## 6. Implications for Model Building

### 6.1 Labeling Strategy

1. **Do NOT use log timestamps as precise event labels.** Use a **wide search window** (log time ±5 min) with change-point detection on the actual signal to find true event onset.

2. **Normalize cause labels aggressively.** This ice storm produces "Weather", "Weather – Ice Storm", "Weather – Winter Storms", "Failed AC Equipment – ice storm", "Unknown – ice storm", and "None" labels for the same root cause.

3. **Use waveform-based event detection** as the primary label source, with the disturbance log as weak supervision (approximate time + category hint). This inverts the typical approach of using logs as ground truth.

4. **The disturbance log misses ~86% of detectable events** on this day. Any model trained only on logged events will miss the vast majority of actual disturbances.

### 6.2 Feature Engineering Ideas

**Temporal features:**
- Anomaly density in trailing N-minute window (captures storm intensity ramp-up)
- Time since last event on same section (captures repeated trip-reclose patterns)
- Rolling VP_M baseline drift (captures gradual voltage sag from icing)

**Spatial features (from topology graph):**
- VP_M drop ratio: local terminal vs N-hop neighbors (distinguishes local faults from system-wide events)
- Current redistribution: IP_M changes at neighboring terminals (captures cascading load shift)
- Parallel line divergence: delta between redundant line measurements (captures one-line-dead scenarios)

**Waveform signature features:**
- Post/pre VP_M std ratio (0.1 = clean step change, 0.7 = gradual drift)
- ROCOF at event onset (high ROCOF = fast transient, low = gradual)
- IP_M spike magnitude relative to pre-event baseline
- Time to VP_M stabilization post-event

### 6.3 GNN / Spatial Model Opportunities

- **Event type classification from spatial signature:** Grid-wide events (all terminals affected uniformly) vs local faults (strong spatial gradient). The spatial pattern alone may classify event severity.
- **Cascading failure prediction:** Track current redistribution at hub substations → predict when remaining lines will overload.
- **Parallel line health monitoring:** Divergence between sections 1620/1621 signals an N-1 condition before the permanent lockout.
- **Unlabeled event detection:** Use multi-terminal correlation to detect and classify events that the log missed.

### 6.4 Critical Data Quality Warnings

1. **Permanent lockouts are invisible in the log.** Section 1620 locked out ~22:00 but has no log entry. Only visible through voltage drop to 0.3kV.
2. **Trip ≠ outage.** Events logged at 17:27 and 18:28 for the Tatonga lines resulted in auto-reclose (line restored). The log doesn't distinguish trips-with-reclose from permanent lockouts.
3. **03:00–06:00 gap:** 308 signal anomalies with zero log entries — this window is a data desert for supervised learning.
4. **Cause ≠ mechanism.** "Failed AC Circuit Equipment – ice storm" means the equipment failed *because of* ice. The cause prefix ("Failed AC Equipment") is misleading — weather is the root cause.
5. **Operations count is informative.** 8 operations = 4 trip-reclose cycles. 2 operations = single trip + reclose or manual trip. This metadata helps distinguish transient faults from persistent failures.

---

## 7. Next Steps

1. **Build waveform-based event detector:** Change-point detection on VP_M/IP_M/F/DF to find all events independent of the log. Use multi-terminal correlation to filter noise.
2. **Extend to multi-day analysis:** Compare 2020-10-28 (ice storm) with a normal day and a lightning day to establish baseline anomaly rates and signature differences.
3. **Quantify misalignment distribution:** Run the offset analysis across all 3,027 events in the 2020–2022 window to build a statistical model of log delay.
4. **Prototype spatial propagation features:** For each detected event, compute VP_M drop at all terminals → create a "disturbance fingerprint" vector.
5. **Label recovery:** Use the waveform detector + cause text NLP to reclassify the 43% "Unknown" labels and the 86% unlabeled signal events.
