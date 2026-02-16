# PMU Disturbance Data — Complete Exploratory Data Analysis

**Project:** AI SUSTEIN — PMU disturbance analysis for the SPP (Southwest Power Pool) grid
**Coverage:** Oklahoma + western Arkansas extension
**Last updated:** 2025-02-15

---

## Table of Contents

1. [Data Overview & Sources](#1-data-overview--sources)
2. [PMU Metadata (Excel: PMUs Sheet)](#2-pmu-metadata-excel-pmus-sheet)
3. [PMU Time Series — Format, Physics & Signals](#3-pmu-time-series--format-physics--signals)
4. [Disturbance Log (Excel: Disturbances Sheet)](#4-disturbance-log-excel-disturbances-sheet)
5. [Cause Column — Deep Analysis for Labeling](#5-cause-column--deep-analysis-for-labeling)
6. [Topology / Graph](#6-topology--graph)
7. [Cross-Sheet Join Analysis](#7-cross-sheet-join-analysis)
8. [Case Study: 2020-10-28 Ice Storm (Subgraph Time Series EDA)](#8-case-study-2020-10-28-ice-storm)
9. [Integration Challenges — The Three-Source Problem](#9-integration-challenges--the-three-source-problem)
10. [Ideas for Analysis & Model Building](#10-ideas-for-analysis--model-building)

---

## 1. Data Overview & Sources

Three data sources form a multi-scale view of the power grid:

| Source | Size | Time Span | Description |
|---|---|---|---|
| Excel: PMUs sheet | 533 valid rows (999 raw, ~466 empty/padding) | 2009–2022 (commissioning dates) | PMU terminal/sensor metadata, 356 unique SectionIDs |
| Excel: Disturbances sheet | 9,369 rows | Jan 2009 – Aug 2022 (~13.6 years) | Disturbance event logs, 765 unique SectionIDs |
| PMU Time Series CSVs | ~480 MB per file, 2,592,000 rows each | 2020-01-01 to 2022-08-30 (~973 days) | High-frequency synchrophasor measurements, 30 samples/sec |

**Key joins:**
- Excel sheets join on `SectionID` (many-to-many).
- Time series files join to Excel via `TermID` (filename prefix = TermID in PMUs sheet).

**Temporal overlap:** Disturbance logs cover 2009–2022, but PMU time series only cover **2020-01-01 to 2022-08-30** (~2.7 years). Only ~3,027 disturbances within this window can be directly correlated with time series waveforms. Pre-2020 disturbances are label-only (no waveforms).

**Scale:** 500+ terminals × ~973 days × ~480 MB/file ≈ **~230 TB raw time series data**.

---

## 2. PMU Metadata (Excel: PMUs Sheet)

### 2.1 Column Semantics

| Column | Uniques | Notes |
|---|---|---|
| TermID | 533 | One row per terminal, unique. **The primary key** for joining with time series CSV filenames. |
| Terminal | 533 | Naming pattern: `"SubstationA-SubstationB"` (501 of 533). 32 non-dash names are generators/transformers (e.g. "Muskogee Unit 5", "Ratliff Transformer 2") |
| Substation | 145 | Physical location grouping. A substation is a fenced facility containing switchgear, transformers, and PMUs. |
| Scheme | 467 | Per-scheme identifier. **All schemes map to exactly 1 substation** — scheme is NOT a cross-substation concept |
| Type | 3 values | 1.0 (472 rows), 3.0 (38), 2.0 (23). Meaning unclear — possibly line/transformer/generator |
| Voltage | 9 levels | 0, 12, 24, 34, 69, 138, 161, 345, 500 kV. Stored in Excel as Volts (e.g. 345000), converted to kV in topology module. |
| InService | 2009–2022 | Commissioning date. Bulk installed 2009 (103), steady additions through 2022 |
| OutService | mostly 9999-01-01 | 529 active, only 4 retired |
| Latitude/Longitude | per-substation | **Data quality issue:** Ketch substation has lat/lon swapped (-97.5, 35.7). 4 substations (Little Spadra, Helberg, Igo, Branch) are in western Arkansas. |
| SectionID | 356 | **The join key.** A section is a line segment or equipment between substations. Multiple terminals can share a SectionID (both ends of the same line). |
| PMU Type | 13 types | SEL-421-5 (198), SEL-421-3 (187), Ametek (46), SEL-411L-1 (42) dominate. All are protective relays with embedded PMU functionality. |
| SPP Bus Name | 184 | SPP power flow model bus identifier. Some substations map to multiple buses (multi-voltage). **Data quality:** "Russet"/"Russett", "Five Tribes"/"FIve Tribes" typos. |
| SPP Bus Number | 183 | Numeric bus ID in SPP model |

### 2.2 Substation Characteristics

**Sections per substation:** min=1, max=16, mean=3.6, median=3. Most substations have 1–3 sections (98 of 145).

**Top hub substations by section count:**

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

**Multi-voltage substations:** 39 of 145 substations operate at >1 voltage level. Fort Smith is the only 3-level station (161/345/500 kV). These are important as **voltage transformation points** — power flowing between voltage levels must pass through transformers at these locations.

### 2.3 SectionID=0 Anomaly

18 PMU rows share SectionID=0 — these span 8 substations and include solar farms (480V), collector circuits (12.5kV), PSTs, and wind interconnections. This appears to be a catch-all bucket for non-standard or non-transmission sections. **No disturbance records exist for SectionID=0.** The topology module correctly excludes SectionID=0 from edge inference (would create 28 spurious edges).

---

## 3. PMU Time Series — Format, Physics & Signals

### 3.1 File Structure

Each CSV: `{TermID} {YYYY-MM-DD}.csv` — one file per terminal per day.

| Property | Value |
|---|---|
| Rows per file | 2,592,000 (= 30 samples/sec × 86,400 sec/day) |
| File size | ~480 MB per CSV |
| Sampling rate | 30 Hz (33.33 ms intervals). Timestamps have millisecond precision. |
| Coverage | 500+ terminals × ~973 days (2020-01-01 to 2022-08-30) |

### 3.2 Columns — IEEE C37.118 Synchrophasor Standard

20 columns total, organized by physical measurement group:

| # | Column | Unit | Physical Meaning |
|---|---|---|---|
| 1 | `UTC` | ISO datetime | GPS-synchronized timestamp with millisecond precision |
| 2 | **`VP_M`** | Volts | **Positive-sequence voltage magnitude** |
| 3 | `VA_M` | Volts | Phase-A voltage magnitude |
| 4 | `VB_M` | Volts | Phase-B voltage magnitude |
| 5 | `VC_M` | Volts | Phase-C voltage magnitude |
| 6 | **`VP_A`** | Degrees | **Positive-sequence voltage angle** |
| 7 | `VA_A` | Degrees | Phase-A voltage angle |
| 8 | `VB_A` | Degrees | Phase-B voltage angle |
| 9 | `VC_A` | Degrees | Phase-C voltage angle |
| 10 | **`IP_M`** | Amps | **Positive-sequence current magnitude** |
| 11 | `IA_M` | Amps | Phase-A current magnitude |
| 12 | `IB_M` | Amps | Phase-B current magnitude |
| 13 | `IC_M` | Amps | Phase-C current magnitude |
| 14 | **`IP_A`** | Degrees | **Positive-sequence current angle** |
| 15 | `IA_A` | Degrees | Phase-A current angle |
| 16 | `IB_A` | Degrees | Phase-B current angle |
| 17 | `IC_A` | Degrees | Phase-C current angle |
| 18 | **`F`** | Hz | **System frequency** (nominal 60 Hz) |
| 19 | **`DF`** | Hz/s | **Rate of change of frequency (ROCOF)** |
| 20 | `STAT` | Integer | PMU status word (0 = normal, non-zero = data quality flag) |

### 3.3 Power System Physics Behind Each Signal

#### 3.3.1 Three-Phase AC Fundamentals

The power grid operates as a **three-phase alternating current** system. Three conductors (Phase A, B, C) carry sinusoidal voltages offset by 120°:

```
vₐ(t) = Vm · sin(ωt)
vᵦ(t) = Vm · sin(ωt − 120°)
v꜀(t) = Vm · sin(ωt − 240°)
```

where `Vm` is peak voltage and `ω = 2π × 60` rad/s (60 Hz in North America). In **balanced operation**, all three phases have equal magnitude and exactly 120° spacing. **Faults break this balance** — that's the core physics exploited for detection.

#### 3.3.2 Symmetrical Components (Fortescue Transform)

The PMU internally decomposes three-phase measurements into **symmetrical components** using the Fortescue transform:

```
⎡V₁⎤     1  ⎡1   a   a²⎤ ⎡Vₐ⎤
⎢V₂⎥ = ─── ⎢1   a²  a ⎥ ⎢Vᵦ⎥       where a = eʲ¹²⁰° = −0.5 + j0.866
⎣V₀⎦     3  ⎣1   1   1 ⎦ ⎣V꜀⎦
```

- **V₁ (positive-sequence) = `VP_M∠VP_A`**: The balanced, forward-rotating component. In normal operation, V₁ ≈ total voltage. **This is the most important signal for most analyses.**
- **V₂ (negative-sequence)**: Appears only during **unbalanced faults** (single-line-to-ground, line-to-line). Not directly in the CSV but can be computed: `V₂ = (Vₐ + a²Vᵦ + aV꜀) / 3`
- **V₀ (zero-sequence)**: Appears during **ground faults**. Computable as: `V₀ = (Vₐ + Vᵦ + V꜀) / 3`

**Why this matters for features:** The ratio `V₂/V₁` (negative-to-positive sequence ratio) directly classifies fault type:
- `V₂/V₁ ≈ 0`: Balanced three-phase fault or normal operation
- `V₂/V₁ > 0`: Unbalanced fault — higher ratio = more severe asymmetry
- Similarly for currents: `I₂/I₁` ratio

**Computable from our CSV columns:**

```python
# Negative-sequence voltage (from phase magnitudes + angles)
a = np.exp(1j * np.radians(120))
Va = VA_M * np.exp(1j * np.radians(VA_A))
Vb = VB_M * np.exp(1j * np.radians(VB_A))
Vc = VC_M * np.exp(1j * np.radians(VC_A))
V1 = (Va + a * Vb + a**2 * Vc) / 3      # = VP_M∠VP_A (should match)
V2 = (Va + a**2 * Vb + a * Vc) / 3       # negative-sequence
V0 = (Va + Vb + Vc) / 3                   # zero-sequence
```

#### 3.3.3 Voltage Magnitudes: `VP_M`, `VA_M`, `VB_M`, `VC_M`

**Physical meaning:** Instantaneous RMS voltage at the measurement point. VP_M is the positive-sequence (balanced) component; VA/VB/VC are per-phase.

**Nominal values by voltage level:**
| Grid Voltage | VP_M (phase-ground) | Verification |
|---|---|---|
| 345 kV | ~199,000–207,000 V | VP_M × √3 ≈ 345–358 kV line-to-line |
| 138 kV | ~79,000–82,000 V | VP_M × √3 ≈ 137–142 kV |
| 69 kV | ~39,000–41,000 V | VP_M × √3 ≈ 68–71 kV |

**Observed steady-state (Terminal 112, 345kV, first 1000 rows):**

| Signal | Mean | Std | Min | Max |
|---|---|---|---|---|
| VP_M | 205,034 V | 34.6 V | 204,962 | 205,128 |
| VA_M | 205,065 V | 43.7 V | 204,969 | 205,175 |
| VB_M | 206,006 V | 29.4 V | 205,922 | 206,086 |
| VC_M | 204,034 V | 35.1 V | 203,960 | 204,134 |

**Phase imbalance:** Max A/B/C voltage imbalance ≈ 1,972 V (mean), ~1% — normal for a 345kV line.

**Disturbance signatures:**
- **Voltage sag (dip):** VP_M drops suddenly during a fault. The depth depends on fault type, location, and impedance:
  - Close-in 3-phase fault: VP_M → near 0 (complete collapse)
  - Remote fault: VP_M drops 1–10% depending on electrical distance
  - Single-line-to-ground fault: VP_M drops moderately, but one phase (VA/VB/VC) drops much more than others
- **Voltage swell:** VP_M increases (typically on unfaulted phases during SLG faults, or after load loss)
- **Post-fault recovery:** VP_M returns to near-nominal after fault clearing. Recovery time and overshoot are informative features.
- **Permanent outage:** VP_M drops to ~0 and stays there (line de-energized). Seen in our case study when Section 1620 locked out.
- **Gradual voltage sag:** VP_M slowly decreases over hours (ice accumulation increasing line sag, or progressive loading)

**Physics-based features computable from voltage:**

| Feature | Formula | What It Detects |
|---|---|---|
| Voltage magnitude deviation | `(VP_M − VP_M_nominal) / VP_M_nominal` | Abnormal voltage (sag, swell) |
| Phase imbalance | `max(VA,VB,VC) − min(VA,VB,VC)` or `V₂/V₁` | Asymmetric faults (SLG, LL) |
| Voltage dip depth | `(VP_M_pre − VP_M_min) / VP_M_pre` | Fault severity |
| Voltage recovery time | Time from VP_M_min to 90% of VP_M_pre | Fault clearing speed |
| RMS voltage derivative | `d(VP_M)/dt` | Onset of voltage events |

#### 3.3.4 Voltage Angles: `VP_A`, `VA_A`, `VB_A`, `VC_A`

**Physical meaning:** The phase angle of the voltage phasor, measured relative to GPS-synchronized UTC time reference. VP_A rotates continuously due to the difference between actual system frequency and the nominal 60 Hz reference.

**The power-angle equation** — the most fundamental equation in power systems:

```
P₁₂ = (V₁ · V₂ / X₁₂) · sin(δ₁ − δ₂)
```

where `P₁₂` is real power flow from bus 1 to bus 2, `V₁, V₂` are voltage magnitudes, `X₁₂` is line reactance, and `δ₁ − δ₂` is the **voltage angle difference** between the two buses.

**This means:** The angle difference `VP_A(terminal_1) − VP_A(terminal_2)` between two terminals on the same line directly tells you the power flow magnitude and direction. A larger angle difference = more power flowing.

**Disturbance signatures:**
- **Angle shift after topology change:** When a line trips, power must flow through alternative paths. This redistributes angles across the network — visible as a sudden step change in VP_A at all terminals.
- **Angle instability (power swing):** Large oscillations in VP_A indicate electromechanical oscillations between generator groups. If oscillations grow, the system can lose synchronism (complete blackout).
- **Phase angle difference between lines:** For parallel lines (like Sections 1620/1621 in our case study), the angle difference should be identical. Divergence indicates unequal loading or one line open.

**Physics-based features computable from angles:**

| Feature | Formula | What It Detects |
|---|---|---|
| Power flow (from angle pairs) | `P = (V₁V₂/X) · sin(δ₁−δ₂)` | Power flow direction and magnitude |
| Angle difference (two terminals) | `VP_A_term1 − VP_A_term2` | Power flow on the line between them |
| Angle rate of change | `d(VP_A)/dt` | Proxy for frequency deviation |
| Angular separation (wide-area) | Max angle difference across subgraph | System stress indicator |
| Phase angle balance | `VA_A − VB_A − 120°` | Phase imbalance |

**Important note on angles:** VP_A values wrap modulo 360° and rotate continuously. Raw VP_A is NOT directly usable — you must either: (a) compute **angle differences** between terminals (which cancel out the rotation), or (b) compute angular velocity (which gives frequency). Never use absolute angle as a feature.

#### 3.3.5 Current Magnitudes: `IP_M`, `IA_M`, `IB_M`, `IC_M`

**Physical meaning:** Instantaneous RMS current flowing through the monitored line. IP_M is the positive-sequence component.

**Normal ranges:** Vary widely by line rating and loading. Terminal 112 (345kV Woodward EHV–Tatonga): steady-state IP_M ≈ 60–130A. During a close-in fault, IP_M can spike to **10–100× normal** (thousands of amps).

**Kirchhoff's Current Law (KCL) at a substation bus:**

```
ΣI_in = ΣI_out    (at every node, currents must sum to zero)
```

This means: if one line trips (IP_M → 0), the remaining lines **must increase their current** to maintain power balance. This is exactly what we observed in the case study — Badger's current went from 239A to 816A as neighboring lines tripped.

**Ohm's Law and fault current:**

```
I_fault = V_pre / Z_fault
```

where `Z_fault` is the impedance from the source to the fault location. Short circuits have very low Z, producing very high I. The fault current magnitude tells you about the fault location (closer = higher current) and type (3-phase > LL > SLG in general).

**Disturbance signatures:**
- **Fault current spike:** IP_M jumps 10–100× during a fault (10ms–5 cycles before protection clears it)
- **Post-clearing current step:** IP_M settles to a new steady state different from pre-fault (load redistribution)
- **Load pickup:** Gradual IP_M increase as a line absorbs load from tripped parallel paths
- **Line de-energization:** IP_M → 0 (line disconnected)
- **Current imbalance:** IA_M ≠ IB_M ≠ IC_M during single-phase or two-phase faults

**Physics-based features:**

| Feature | Formula | What It Detects |
|---|---|---|
| Current spike ratio | `IP_M_max / IP_M_pre` | Fault severity; >5× indicates close-in fault |
| Current imbalance | `I₂/I₁` (neg/pos seq ratio) | Asymmetric fault type |
| Post-fault current change | `IP_M_post − IP_M_pre` | Load redistribution |
| Loading percentage | `IP_M / I_rated` (from line specs) | How close to thermal limit |
| Current angle change | `IP_A_post − IP_A_pre` | Power flow direction reversal |

#### 3.3.6 Current Angles: `IP_A`, `IA_A`, `IB_A`, `IC_A`

**Physical meaning:** Phase angle of the current phasor. Combined with voltage angle, this determines **power factor** and the split between real and reactive power.

**Power calculation from voltage and current phasors:**

```
S = V · I* = P + jQ

P = VP_M · IP_M · cos(VP_A − IP_A)     ← Real power (MW)
Q = VP_M · IP_M · sin(VP_A − IP_A)     ← Reactive power (MVAr)
```

where `VP_A − IP_A` is the **power factor angle**. This is one of the most valuable derived quantities:
- `cos(VP_A − IP_A) ≈ 1`: Mostly real power (resistive load, normal operation)
- `sin(VP_A − IP_A) > 0`: Inductive reactive power (motors, long transmission lines)
- `sin(VP_A − IP_A) < 0`: Capacitive reactive power (capacitor banks, lightly loaded cables)

**Physics-based features:**

| Feature | Formula | What It Detects |
|---|---|---|
| Real power | `P = VP_M × IP_M × cos(VP_A − IP_A)` | Actual power flow on the line |
| Reactive power | `Q = VP_M × IP_M × sin(VP_A − IP_A)` | Reactive power (voltage support) |
| Apparent power | `S = VP_M × IP_M` | Total power magnitude |
| Power factor | `cos(VP_A − IP_A)` | Efficiency of power delivery |
| Power direction | `sign(P)` | Direction of power flow (changes on line trip) |

**Note:** Computing P and Q for each terminal at every timestep gives you the **instantaneous power flow** on every monitored line — this is the most physics-rich derived feature set. Changes in P and Q directly reveal:
- Load shedding (P drops)
- Generator trip (P drops at generator terminal, redistributes elsewhere)
- Line trip (P → 0 on tripped line, increases on parallel paths)
- Voltage support loss (Q changes when capacitor banks trip)

#### 3.3.7 Frequency: `F`

**Physical meaning:** Electrical frequency of the power system, nominally 60.000 Hz. Measured via zero-crossing detection or PLL (phase-locked loop) on the voltage waveform.

**The swing equation** — fundamental equation of power system dynamics:

```
2H · (df/dt) = (P_mech − P_elec) / S_rated = ΔP / S_rated
```

where:
- `H` = system inertia constant (seconds) — depends on rotating mass of generators
- `df/dt` = rate of change of frequency (= `DF` column)
- `P_mech` = mechanical power input (turbine)
- `P_elec` = electrical power demand (load)
- `ΔP` = power imbalance

**This means:** Frequency is a **system-wide indicator** of generation-load balance:
- **F < 60 Hz**: More load than generation (generators slowing down)
- **F > 60 Hz**: More generation than load (generators speeding up)
- **F stable at 60 Hz**: Balanced system

**Frequency is observable everywhere simultaneously** — a frequency event propagates across the entire interconnection at nearly the speed of light. This is why all 11 terminals in our case study show the same frequency anomaly at the same time, regardless of hop distance.

**Normal range:** 59.95–60.05 Hz. Deviations beyond ±0.5 Hz trigger under-frequency load shedding (automatic disconnection of customers to prevent blackout).

**Observed steady-state (Terminal 112):** Mean=59.9998 Hz, Std=0.014 Hz, Range: 59.976–60.017 Hz. Extremely tight — this is a healthy grid.

**Disturbance signatures:**
- **Generation loss (large):** F drops 0.1–0.5 Hz across the system
- **Load loss:** F rises temporarily
- **Oscillation:** F swings at 0.1–2 Hz — electromechanical oscillation between generator groups
- **Near-blackout:** F drops below 59.5 Hz (under-frequency relays start shedding load)

#### 3.3.8 ROCOF (Rate of Change of Frequency): `DF`

**Physical meaning:** `DF = df/dt` in Hz/s. The time derivative of frequency.

From the swing equation: `DF = ΔP / (2H · S_rated)`. ROCOF is **directly proportional to the power imbalance** — it's the fastest indicator of any disturbance that changes the generation-load balance.

**ROCOF is the single most sensitive disturbance indicator** because:
1. It responds in the first cycle (16.7 ms at 60 Hz) — before voltage or current change significantly
2. It's proportional to the size of the disturbance
3. It's independent of measurement location (system-wide)

**Normal range:** |DF| < 0.01 Hz/s. Values >0.1 Hz/s indicate significant disturbances. Values >0.5 Hz/s indicate major generation loss or cascading events.

**Observed in case study:**
- Badger-WWD trip: DF max = 0.500 Hz/s (major event)
- Cimarron trip: DF max = 0.350 Hz/s
- WWD-Tatonga L2 trip: DF max = 0.045 Hz/s (moderate)
- Penn Weather: DF max = 0.014 Hz/s (minor)

**Physics-based features:**

| Feature | Formula | What It Detects |
|---|---|---|
| Max ROCOF in window | `max(|DF|)` | Severity of power imbalance |
| ROCOF integral | `∫|DF|dt` | Total energy of the frequency disturbance |
| ROCOF onset time | First `|DF| > threshold` | Precise event timing (most accurate) |
| Inertia estimate | `H ≈ ΔP / (2 × df/dt × S_rated)` | System stiffness (if ΔP is known) |

#### 3.3.9 Status Word: `STAT`

**Physical meaning:** IEEE C37.118 data quality flags. `STAT=0` means valid data; non-zero bits indicate specific issues:

| Bit | Meaning |
|---|---|
| 0–3 | Trigger reason (manual, magnitude, frequency) |
| 4 | Data sorting (by timestamp vs by arrival) |
| 5 | PMU triggered |
| 6 | Configuration changed |
| 7 | Data modified (not original measurement) |
| 13 | PMU sync error (GPS clock issue) |
| 14 | Data error (bad measurement) |
| 15 | PMU error (hardware/firmware fault) |

**For analysis:** Filter rows where `STAT != 0` before computing features. Non-zero STAT periods may contain unreliable measurements. However, `STAT` transitions themselves can indicate equipment failures or GPS loss that correlate with grid disturbances.

### 3.4 Derived Physics Quantities — The Feature Engineering Goldmine

Beyond the raw 20 columns, the following quantities can be computed from the PMU data and have direct physical meaning:

#### 3.4.1 Instantaneous Power (per terminal, per timestep)

```python
# Real power (MW) — proportional to physical power flow
P = VP_M * IP_M * cos(radians(VP_A - IP_A)) / 1e6

# Reactive power (MVAr) — voltage support
Q = VP_M * IP_M * sin(radians(VP_A - IP_A)) / 1e6

# Apparent power (MVA)
S = VP_M * IP_M / 1e6

# Power factor
PF = cos(radians(VP_A - IP_A))
```

**Why this matters:** P and Q are the actual physical quantities that operators and protection systems care about. A sudden P change means energy redistribution. A Q sign change means voltage support loss.

#### 3.4.2 Impedance (per terminal, per timestep)

```python
# Line impedance seen from the terminal
Z = VP_M / IP_M  # magnitude in Ohms

# Complex impedance (R + jX)
Z_complex = (VP_M * exp(j*VP_A)) / (IP_M * exp(j*IP_A))
R = real(Z_complex)  # resistance
X = imag(Z_complex)  # reactance
```

**Why this matters:** Distance protection relays use impedance to detect and locate faults. During a fault, Z drops dramatically (the fault creates a low-impedance path). The R/X trajectory on an impedance plane (R-X diagram) is how relays determine fault type and distance.

**Features:**
- `Z_ratio = Z_during / Z_pre` — fault severity indicator
- `R/X ratio` — fault type indicator (resistive faults like tree contact have high R/X)
- `Z trajectory` — time series of R, X values traces a path that classifies fault type

#### 3.4.3 Sequence Components (fault type classification)

```python
a = exp(j * 2*pi/3)

# Positive sequence (should match VP_M, IP_M)
V1 = (Va + a*Vb + a**2*Vc) / 3
I1 = (Ia + a*Ib + a**2*Ic) / 3

# Negative sequence (zero in balanced operation)
V2 = (Va + a**2*Vb + a*Vc) / 3
I2 = (Ia + a**2*Ib + a*Ic) / 3

# Zero sequence (zero without ground faults)
V0 = (Va + Vb + Vc) / 3
I0 = (Ia + Ib + Ic) / 3
```

**Fault type classification from sequence components:**

| Fault Type | V1 | V2 | V0 | I1 | I2 | I0 |
|---|---|---|---|---|---|---|
| **Normal** | Nominal | ~0 | ~0 | Normal | ~0 | ~0 |
| **3-Phase (LLL)** | Low | ~0 | ~0 | High | ~0 | ~0 |
| **Line-Line (LL)** | Reduced | Present | ~0 | Increased | Present | ~0 |
| **Single-Line-Ground (SLG)** | Slightly reduced | Present | Present | Increased | Present | Present |
| **Double-Line-Ground (LLG)** | Reduced | Present | Present | Increased | Present | Present |

**These are directly computable from our CSV columns (VA_M, VA_A, VB_M, VB_A, VC_M, VC_A, etc.)** and provide physics-based fault type classification without any ML training.

#### 3.4.4 Voltage Stability Indicators

```python
# Thevenin equivalent (from consecutive measurements)
# dV/dI ≈ −Z_th (Thevenin impedance)
dV = diff(VP_M)
dI = diff(IP_M)
Z_th = -dV / dI  # when this approaches Z_load, voltage collapse is near

# Voltage stability margin
# From P-V curve: stability margin = V_actual / V_critical
# Can be estimated from local measurements using impedance matching
VSM = |Z_load| / |Z_th|  # >1 = stable, <1 = approaching collapse
```

#### 3.4.5 Oscillation Detection

```python
# From frequency signal: detect electromechanical oscillations
# Power systems have natural oscillation modes at 0.1–2 Hz
# Apply FFT or Prony analysis to F or VP_A signals

# Inter-area oscillation mode (0.1–0.5 Hz)
# Local plant mode (0.7–2.0 Hz)
# Use Hilbert transform for instantaneous amplitude/frequency of oscillation
```

**Oscillation modes visible in PMU data:**
| Mode Type | Frequency Range | What It Means |
|---|---|---|
| Inter-area | 0.1–0.5 Hz | Large generator groups swinging against each other |
| Local plant | 0.7–2.0 Hz | Single generator swinging against the system |
| Torsional | 5–45 Hz | Generator shaft oscillation |
| Forced | Any | External forcing (e.g., wind turbine blade pass) |

22 oscillation events are explicitly labeled in the disturbance log (see §5.7).

### 3.5 Signal Interpretation Quick Reference

| What You Want To Know | Which Signals | What To Look For |
|---|---|---|
| "Is there a fault?" | VP_M (drop), IP_M (spike), DF (spike) | Simultaneous VP_M drop + IP_M spike + DF spike |
| "What type of fault?" | VA_M, VB_M, VC_M imbalance; V₂/V₁ ratio | Phase imbalance pattern classifies SLG/LL/LLL |
| "Where is the fault?" | Z = VP_M/IP_M (impedance drop) | Lower Z = closer fault; use impedance relay logic |
| "How severe?" | VP_M dip depth, IP_M spike ratio, DF magnitude | Deeper dip + higher current + higher ROCOF = worse |
| "Was there a topology change?" | IP_M step change, VP_A shift, P/Q redistribution | Permanent current/angle shift after event |
| "Is the system stressed?" | VP_M trending down, IP_M trending up, F below 60 Hz | Gradual degradation toward limits |
| "Is there oscillation?" | F or VP_A periodic variation at 0.1–2 Hz | FFT peak at sub-Hz frequency |
| "Did a generator trip?" | F drops system-wide, DF spike everywhere | All terminals show simultaneous F/DF change |
| "Is power flow reversed?" | IP_A shift by ~180° | Current direction flipped |

### 3.6 Data Volume Considerations

| Scope | Files | Raw Size |
|---|---|---|
| 1 terminal, 1 day | 1 | ~480 MB |
| All terminals, 1 day | ~533 | ~250 GB |
| All terminals, 1 year | ~195,000 | ~91 TB |
| Full dataset (973 days) | ~518,000 | ~230 TB |

**Practical approaches:**
- **Event-focused sampling:** Only load ±5 min windows around known disturbance timestamps. For ~3,027 events × 500 terminals × 10 min × 30 Hz = manageable.
- **Downsampling:** 30 Hz for transient analysis (fault clearing in 3–5 cycles = 50–80 ms), 1 Hz for event-level features, 1/60 Hz for daily trends.
- **Positive-sequence only:** Use VP_M, VP_A, IP_M, IP_A, F, DF (6 channels) for ~3× reduction. Add phase-level A/B/C only when classifying fault type.
- **Feature extraction at source:** Compute per-window statistics (mean, std, min, max, ramp rate, P, Q, Z) rather than loading raw waveforms.
- **Negative sampling:** For each disturbance window, also sample a "normal" window from the same terminal on a disturbance-free day as a control.

---

## 4. Disturbance Log (Excel: Disturbances Sheet)

### 4.1 Temporal Overlap with Time Series

| Period | Disturbance Events | Time Series Available |
|---|---|---|
| 2009–2019 (~11 years) | ~6,342 | No |
| 2020-01 to 2022-08 (~2.7 years) | ~3,027 | Yes (500+ terminals per day) |

### 4.2 Temporal Patterns

**Year distribution:** Fairly stable at 500–800/year. 2022 is partial (through August: 424 events).

**Strong seasonality:** May is peak (1,526 events) — roughly 4× January (354). Storm season (May–Aug) accounts for 53% of all disturbances.

| Season | Events | Top Cause |
|---|---|---|
| Spring (Mar–May) | 2,852 | Unknown (30.8%), Weather (16.7%) |
| Summer (Jun–Aug) | 3,477 | Unknown (37.0%), Weather excl. lightning (15.4%) |
| Fall (Sep–Nov) | 1,758 | Unknown (36.3%), Weather excl. lightning (18.1%) |
| Winter (Dec–Feb) | 1,282 | Unknown (33.1%), Weather excl. lightning (16.2%) |

**Hourly pattern:** Relatively flat (263–463/hour), slight peaks at 09:00–13:00 and 18:00–21:00.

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

Numeric, likely breaker operation count per event. Mode is 2.0 (3,054 events), range 1–28. 215 rows are null. Distribution is heavily right-skewed — 95% of events have ≤5 operations.

| Operations | Events | Physical Interpretation |
|---|---|---|
| 1 | 1,919 | Manual trip or failed reclose |
| 2 | 3,054 | Trip + successful reclose (most common: fault cleared, line restored) |
| 3 | 1,563 | Trip + reclose + re-trip (fault re-struck) |
| 4 | 1,414 | Two trip-reclose cycles (persistent fault) |
| 5+ | 1,183 | Multiple trip-reclose attempts; high count = persistent fault → lockout |
| 8 | (notable) | 4 complete trip-reclose cycles. Terminal 112's event (Section 1620) had 8 operations. |

**Physics interpretation:** Each "operation" is one breaker opening or closing. A typical auto-reclose sequence: Trip (open) → Wait (0.3–1s) → Reclose (close) → If fault still present → Trip again. 2 operations = trip + successful reclose. Higher counts mean the fault persisted through multiple reclose attempts. Very high counts (>6) usually end in **lockout** (permanent disconnection, requiring manual restoration).

### 4.5 Section-Level Disturbance Statistics

**Per-section:** min=1, max=301, mean=12.0, median=5, P75=13, P95=42.

**Most-disturbed sections:**

| SectionID | Events | Voltage | Substation(s) | Terminal(s) |
|---|---|---|---|---|
| 150 | 301 | 69kV | Fixico | Fixico-Weleetka |
| 495 | 157 | 69kV | Horseshoe Lake | Horseshoe Lake-Etowah |
| 80 | 124 | 69kV | Fixico, Forest Hills, Maud Tap | 3-way section |
| 918 | 51 | 138kV | Woodward, Centennial | Woodward-Centennial |
| 886 | 45 | 138kV | Cimarron | Cimarron-El Reno |
| 244 | 43 | 345kV | Muskogee, Fort Smith | Fort Smith-Muskogee |

**Key pattern: 69kV lines dominate the most-disturbed list.** Lower voltage = more exposure (longer rural spans), less redundancy (radial topology), less maintenance budget.

### 4.6 Temporal Clustering (Repeat Disturbances)

302 sections have same-day repeat disturbances. Top offenders:
- SectionID 60: 96 same-day pairs in 222 total events
- SectionID 129: 85 same-day pairs in 245 events
- SectionID 150: 80 same-day pairs in 301 events

This indicates **storm-driven cascading failures** — a single weather event causes multiple trips/recloses on the same section within hours. Our case study (Section 1547 with 10 events in 76 minutes) is a perfect example.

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

3,227 "Unknown" rows — 2,014 (62.4%) have sub-cause text. Using keyword matching:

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

**~49% of "Unknown" rows with sub-cause text contain reclassifiable signals.** An LLM could substantially improve this — the sub-cause text contains operational narratives far beyond keyword matching.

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

3,902 weather/lightning rows, 1,931 with sub-cause text:
- Storm: 396 mentions
- Ice/Icing: 162
- Wind/High wind: 146
- Tornado: 40
- Snow: 16
- "Clear weather" (in weather-labeled rows — potential mislabel): 3

### 5.7 Special Event Types in Cause

**Oscillation events (22 rows):** Contain frequency (Hz), duration, and root cause:
- "EI voltage and frequency oscillation at 0.24 Hz, Duration 0:09:04"
- "Redbud Unit 1 2.45Hz oscillation, Duration 2:07:51"
- "Blackwell Wind unstable with Nardin-Chikaskia line open. Severe 3Hz oscillation for 30 minutes"

**Windfarm events (~55 rows):** Woodward Area Windfarm events with duration.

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
- 69kV dominates weather-related causes (exposed rural lines, lower insulation)
- Failed Protection System Equipment is disproportionately 138kV (70.7%) — relay misoperations at medium voltage
- Human Error has a high 345kV share (30.7%) — operator errors at EHV substations (more complex switching)
- "Other" shifts toward higher voltages (138kV and 345kV dominate) — generator trips

---

## 6. Topology / Graph

### 6.1 Edge Construction Methods

Two methods to infer substation adjacency from the PMUs sheet:

1. **Shared SectionID:** If the same SectionID appears in PMU rows at different substations, those substations are connected.
2. **Terminal naming:** Terminal `"SubA-SubB"` at SubA implies a line to SubB. T-tapped lines `"SubA-SubB/SubC"` create edges to both SubB and SubC.

**Module: `topology.py`** — builds, persists, and queries the grid topology as a NetworkX graph.

```python
from topology import build_topology, load_topology, get_neighbors, get_disturbance_terminals
G = load_topology(".")  # loads from topology.pkl
```

### 6.2 Graph Properties

**Graph stats (SectionID=0 excluded):** 145 substations, 195 edges, 6 components (main: 139 nodes).

| Metric | Value |
|---|---|
| Nodes (substations) | 145 |
| Edges | 195 |
| Connected components | 6 (main: 139, plus {Fixico, Forest Hills, Maud Tap}, {Howe Int, Tarby}, 4 isolated) |
| Diameter (main component) | 16 hops |
| Average shortest path | 6.69 hops |
| Mean degree | 2.7 |
| Median degree | 2 |
| Max degree | 9 (Woodring, Northwest) |
| Mean clustering coefficient | 0.217 |
| 4 isolated substations | Council, Rebar, Jollyville, Cleo Corner (SectionID=0 only) |

**Note:** EDA_deep.md previously reported 215 edges / Sooner degree 12 — those numbers included SectionID=0 edges (28 spurious edges between 8 substations sharing the catch-all bucket). The topology module correctly excludes these.

### 6.3 Section Types

**146 of 356 SectionIDs span multiple substations** (transmission lines). The remaining 210 are single-substation sections (transformers, generators, bus sections, capacitors).

**Multi-substation section patterns:**
- **2-substation sections (most common):** Simple point-to-point lines
- **3-substation sections:** T-tapped lines or 3-terminal lines (terminal names show pattern "SubA-SubB/SubC")
- **SectionID 0 (anomaly):** 18 PMU rows across 8 substations — catch-all for solar/wind/PST

### 6.4 Degree Distribution

| Degree | Substations |
|---|---|
| 0 | 4 (isolated — SectionID=0 only) |
| 1 | 25 (leaf/radial) |
| 2 | 51 (pass-through) |
| 3 | 33 |
| 4 | 13 |
| 5 | 7 |
| 7+ | 12 (hubs) |

The network follows a **hub-and-spoke topology** typical of power grids: many leaf/pass-through nodes, a few highly connected hubs.

### 6.5 Hub Substations

| Substation | Degree | Key Neighbors |
|---|---|---|
| Woodring | 9 | Cottonwood Creek, Cow Creek, Fairmont, Hunter, Otter, Pintail, ... |
| Northwest | 9 | Arcadia, Cimarron, Draper, Mathewson, ... |
| Cimarron | 8 | Division, Draper, El Reno, Minco, Mustang, Northwest, ... |
| Woodward EHV | 8 | Badger, Beaver County, Border, DeGrasse, Dewey, OU Windspirit, Tatonga, Woodward |

### 6.6 Clustering — Dense Subgraphs

Several substation groups form dense clusters:
- **Meshed 345kV backbone** connecting generation hubs (Sooner, Mustang generators)
- **Radial 69kV/138kV distribution** at the periphery

### 6.7 N-Hop Reachability

| Start | 1-hop | 2-hop | 3-hop | 4-hop | 5-hop |
|---|---|---|---|---|---|
| Mustang | 7 | 21 | 42 | 62 | 80 |
| Cimarron | 8 | 24 | 47 | 70 | 90 |
| Arcadia | 6 | 18 | 42 | 68 | 90 |
| Muskogee | 5 | 13 | 28 | 50 | 72 |

### 6.8 Geospatial

- **Core coverage:** Oklahoma (lat ~34–37, lon ~-100 to -95)
- **Western Arkansas extension:** Little Spadra, Helberg, Igo, Branch (Fort Smith area)
- **Edge distances:** median=18.4 km, P75=37.7 km. 3 co-located pairs (<1km): Fairmont–Plainsmen, Conoco–Continental Empire, Tinker 5–Tinker 6

**Output files:** `topology.pkl` (fast load), `topology.graphml` (portable), `topology_sections.json`, `topology_terminals.json`.

**Key functions:** `build_topology()`, `load_topology()`, `get_neighbors(G, sub, n_hops)`, `get_subgraph()`, `get_terminals_for_substation()`, `get_terminals_in_radius()`, `get_disturbance_terminals(G, section_id)`, `get_neighbor_terminal_ids(G, term_id, n_hops)`, `get_section_info()`, `get_terminal_info()`.

**Data quality fixes applied in topology module:** Ketch lat/lon swap, SPP Bus Name typos, voltage V→kV conversion, substation name aliases (38th Street→38th St, etc.), SectionID=0 excluded from edges.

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

- Joining on SectionID gives 4,261 disturbance events with full PMU metadata
- For 4,922 events, location/voltage must be inferred from Event_Location text parsing
- The 39 PMU-only sections may represent new installations or very reliable infrastructure
- Even unmonitored sections' events may be **observable at neighboring terminals** — the topology graph enables this indirect measurement

---

## 8. Case Study: 2020-10-28 Ice Storm

**This section documents the complete analysis of an 11-terminal subgraph over a 24-hour ice storm, revealing critical data quality and integration issues.**

### 8.1 Subgraph Structure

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

**Key structure:** Sections 1620/1621 are **parallel lines** (WWD EHV ↔ Tatonga). The subgraph spans three voltage levels (69/138/345 kV) and 0–5 hop distances, providing a natural test of spatial propagation.

**Data:** 11 CSV files, each ~460 MB, 2,592,000 rows each. Total: ~5.0 GB for one day.

### 8.2 Disturbance Log vs Signal Reality

38 events logged on 2020-10-28 across SPP. All 7 SectionIDs in the subgraph have log entries.

#### 8.2.1 Matched Event Timeline

| Logged Time | Section | Description | Cause Label | Signal detected at | Offset |
|---|---|---|---|---|---|
| 09:53:03 | 998 | Penn–Hobby Lobby 138kV | "Weather, excluding lightning" | ~09:49:02 | **–240s** |
| 11:11:00 | 1051 | 38th St–Mustang 69kV | "Weather, excluding lightning" | ~11:08:08 | **–172s** |
| 13:20:29 | 1497 | Cimarron–Shepard 345kV | "Weather – line fault on apex side" | ~13:17:38 | **–171s** |
| 17:27:05 | 1620 | WWD EHV–Tatonga L1 345kV | "Weather – Winter Storms" | ~17:26:10 (IP), ~17:27:25 (VP) | **–55s** (IP) |
| 18:28:18 | 1621 | WWD EHV–Tatonga L2 345kV | "Weather – Ice Storm" | ~18:30:38 | **+140s** |
| 18:28–19:44 | 1547 | Badger–WWD EHV 345kV | "Weather – PCB 388 outage. Ice Storm" | 10 events in 76 min | **–25s** |
| 22:43:30 | 1663 | WWD EHV–DeGrasse 345kV | "Weather, excluding lightning" | ~22:41:06 | **–144s** |

#### 8.2.2 Systematic Timestamp Misalignment

**Log timestamps consistently lag actual signal events.** The dominant offset is **~170 seconds (~3 minutes)**, likely operator acknowledgment/logging delay. Range: –240s to +140s.

**Cross-terminal analysis** for each event shows:
- **System-wide events** (like generator trips): All 11 terminals show VP_M anomaly at the SAME time, regardless of hop distance. F and DF respond simultaneously everywhere.
- **Local faults** (like a single line trip): VP_M and IP_M anomalies are largest at the faulted terminal, attenuating with distance. VP_M drop scales with both proximity and voltage level.
- **Current precedes voltage** for some events: IP_M changes 30–90 seconds before VP_M drops, suggesting protection relay operation (current changes during fault-clearing switching, voltage changes when the line de-energizes).

#### 8.2.3 Label Inconsistency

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

Nearby non-subgraph sections labeled the same storm as:
- "Failed AC Circuit Equipment – ice storm" (S1500, S1501, S1502, S1606)
- "Unknown – ice storm" (S1356)
- "None" (S1578)

**Same root cause → 6+ label strings across 3+ prefix categories.** A model using raw labels would fragment this single event type.

### 8.3 Unlabeled Signal Events

#### 8.3.1 Scale of the Problem

Scanning Terminal 112 for voltage anomalies (VP_M rolling change > 80V in 5-second windows):

| Metric | Count |
|---|---|
| Total anomalies detected | 990 |
| Matched to ±5 min of any log entry | 138 (14.0%) |
| **UNLABELED** | **852 (86.0%)** |

**The disturbance log captures only 14% of detectable signal anomalies on this day.**

#### 8.3.2 Magnitude Distribution

| VP_M change threshold | Total | Logged | Unlabeled | % Logged |
|---|---|---|---|---|
| ≥ 80V | 990 | 138 | 852 | 14.0% |
| ≥ 100V | 313 | 49 | 264 | 15.7% |
| ≥ 150V | 49 | 11 | 38 | 22.4% |
| ≥ 200V | 27 | 8 | 19 | 29.6% |
| ≥ 300V | 15 | 5 | 10 | 33.3% |
| ≥ 500V | 6 | 1 | 5 | 16.7% |
| ≥ 1000V | 3 | 1 | 2 | 33.3% |

Even at ≥300V, only 33% logged. Two events exceeding 1000V are unlabeled.

#### 8.3.3 Cross-Terminal Verification

All top 10 unlabeled events verified across all 11 terminals — **all are real grid events:**

| Event Time | VP change (T112) | Visible on N/11 | Classification |
|---|---|---|---|
| 05:12:56 | 1,361V | **11/11** | Grid-wide fault: VP range 33kV at hub, 4kV at 69kV |
| 03:29:51 | 1,035V | **11/11** | Grid-wide fault: Tatonga VP range 42kV, 443A current swing |
| 03:01:56 | 832V | **11/11** | Grid-wide fault: Cimarron VP range 35kV |
| 07:34:05 | 662V | **11/11** | Local fault near WWD: 9kV at hub, 400V at distant |
| 01:28:40 | 652V | **11/11** | Grid-wide fault: Cimarron VP range 87kV (!) |
| 14:00:16 | 461V | **9/11** | Local event: clear spatial gradient hub→periphery |
| 11:29:06 | 455V | **8/11** | Local: WWD/Tatonga/DeGrasse affected, not Penn/38th |
| 15:00:20 | 398V | **11/11** | Grid-wide: gradient 345kV >> 69kV |
| 15:30:37 | 364V | **9/11** | Local: WWD-Tatonga lines (shift ~350V/700V) |

### 8.4 Ice Storm Progression: Hourly Analysis

#### 8.4.1 Voltage Baseline Trends (24-hour)

| Hour | WWD EHV(L1) | Tatonga(L1) | Badger | DeGrasse | Cimarron | Penn | 38th St |
|---|---|---|---|---|---|---|---|
| 00:00 | 205.0kV | 206.3kV | 203.4kV | 205.3kV | 202.2kV | 81.2kV | 40.4kV |
| 05:00 | 206.6kV | 209.0kV | 203.6kV | 206.9kV | 202.1kV | 81.2kV | 40.5kV |
| 09:00 | 204.9kV | 206.9kV | 203.5kV | 205.2kV | 201.5kV | 81.2kV | 40.4kV |
| 12:00 | 204.4kV | 206.4kV | 203.4kV | 204.7kV | 200.8kV | 80.4kV | 40.1kV |
| 15:00 | 205.7kV | 207.2kV | 203.5kV | 205.9kV | **199.0kV** | 80.2kV | 40.0kV |
| 18:00 | 204.3kV | 205.8kV | 203.4kV | 204.6kV | **198.9kV** | 80.7kV | 40.1kV |
| 19:00 | 204.4kV | 205.8kV | 203.0kV | 204.7kV | **0.2kV** | 80.7kV | 40.1kV |
| 21:00 | 204.1kV | 205.6kV | 203.3kV | 204.4kV | **0.2kV** | 81.1kV | 40.3kV |
| 22:00 | **0.3kV** | **0.3kV** | 202.2kV | 203.5kV | **0.2kV** | 81.1kV | 40.3kV |
| 23:00 | **0.3kV** | **0.3kV** | 201.9kV | 201.9kV | **0.2kV** | 81.1kV | 40.3kV |

**Cascading line losses:**
1. **Cimarron** (3 hops): Voltage sags from 202.2→199.0kV over 15 hours, then drops to 0.2kV at 19:00 (permanent lockout)
2. **WWD EHV L1 + Tatonga L1** (0–1 hops): Drop to 0.3kV between 21:00–22:00 (permanent lockout, NOT logged for Section 1620)
3. **Badger** and **DeGrasse** survive but voltage drops progressively under increasing load
4. **Penn** and **38th St** (5 hops, different voltage levels) maintain stable voltage throughout

#### 8.4.2 Current Redistribution (Cascading Load Shift)

| Hour | Badger (A) | DeGrasse (A) | Penn (A) | Notes |
|---|---|---|---|---|
| 09:00 | 239 | 75 | 62 | Normal |
| 18:00 | 117 | 71 | 355 | Cimarron about to trip |
| 19:00 | 114 | 88 | 503 | Cimarron dead, Penn absorbs |
| 21:00 | **455** | **131** | 462 | Major redistribution |
| 22:00 | **510** | **205** | 571 | WWD L1 dead, remaining lines overloaded |
| 23:00 | **816** | **442** | 464 | Badger current 3.4× normal |

**Badger goes from 239A to 816A (3.4×)** as it absorbs load from tripped lines. This is KCL in action: when paths are removed, current must redistribute through remaining paths. This redistribution is a direct predictor of cascading overload.

#### 8.4.3 Parallel Line Dynamics (Sections 1620 vs 1621)

The two parallel lines between Woodward EHV and Tatonga provide a natural controlled experiment:

- **Before any trips:** Both lines track identically (±0.0kV, ±1A). This confirms the PMU measurements are consistent.
- **After logged trips (17:27, 18:28):** Both lines STILL show ~204kV → the trips were **followed by successful auto-reclose** (lines restored automatically).
- **After 22:41:** Line 1 drops to 0.3kV (permanent lockout), Line 2 survives at 201.5kV with 193A (was 70A) → absorbed all of Line 1's power flow.
- **By 23:30:** Line 2 at 201.9kV, current dropped to 86A → load shedding or further switching occurred.

**Critical insight:** The disturbance log records trips at 17:27 and 18:28, but the lines reclosed successfully. The **permanent lockout** of Line 1 happened around 22:00 and is **NOT logged**. This is a hidden cascading failure invisible to any log-based analysis.

#### 8.4.4 Anomaly Density Over Time

| Hour | Total | Logged | Unlabeled | Pattern |
|---|---|---|---|---|
| 00:00 | 17 | 5 | 12 | Storm beginning |
| 01:00 | 15 | 4 | 11 | |
| 02:00 | 15 | 0 | 15 | |
| 03:00 | 52 | 0 | **52** | ZERO logged, all unlabeled |
| 04:00 | 65 | 0 | **65** | |
| 05:00 | 82 | 0 | **82** | Highest unlabeled hour |
| 06:00 | 109 | 0 | **109** | Maximum total anomalies |
| 07:00 | 64 | 25 | 39 | First logged morning events |
| 08:00 | 70 | 3 | 67 | |
| 09:00 | 79 | 26 | 53 | Storm hitting eastern sections |
| 10:00 | 89 | 0 | 89 | |
| 11:00 | 42 | 7 | 35 | |
| 12:00 | 35 | 7 | 28 | |
| 13:00 | 63 | 40 | 23 | Best logged-to-total ratio |
| 14:00 | 77 | 8 | 69 | |
| 15:00 | 61 | 0 | 61 | |
| 16:00 | 5 | 0 | 5 | Quiet before hub cascade |
| 17:00 | 4 | 0 | 4 | |
| 18:00–19:00 | 36 | 13 | 23 | Hub cascade events |
| 20:00–23:00 | 10 | 0 | 10 | Lines dead, low activity |

**The 03:00–06:00 window: 308 anomalies, ZERO log entries.** Either operators were overwhelmed/asleep, events were on unmonitored sections, or the logging system was down.

### 8.5 Signal Characteristics by Event Type

| Event | VP drop (V) | VP stability | IP spike (A) | F dev (Hz) | ROCOF max |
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
| UNLABELED 14:00 | 313 | 0.2× | 5.4 | 0.023 | 0.018 |

**Patterns:**
- **Severe faults** (Badger, Cimarron): VP drops >4,000V, std ratio <0.2 (voltage stabilizes at new level), high ROCOF (>0.3 Hz/s)
- **Moderate trips** (WWD-Tatonga lines): VP drops 300–400V, std ratio 0.4 (some oscillation post-event)
- **Remote/mild events** (Penn): VP drop <100V, small IP spike — barely visible at measurement point
- **VP drop scales with proximity and voltage level** — bigger drops at the faulted section, smaller at distant terminals

---

## 9. Integration Challenges — The Three-Source Problem

Combining topology, disturbance logs, and time series reveals **fundamental challenges** that any analysis or model must address:

### 9.1 Timestamp Trust Hierarchy

| Source | Precision | Trust Level |
|---|---|---|
| PMU time series (UTC column) | Milliseconds (GPS-synchronized) | **High** — hardware clock, no human in the loop |
| Disturbance log (Timestamp) | Milliseconds (some rounded to seconds) | **Low** — operator acknowledgment time, not fault inception. Systematic lag of 25–240s (typical ~170s) |
| Topology (static) | N/A | Assumed correct at time of Excel snapshot, but grid topology changes over time |

**Implication:** The time series is the ground truth for "when" events happen. The disturbance log provides approximate timing and cause labels. Never align them by exact timestamp — use windowed search.

### 9.2 Label Trust Hierarchy

| Source | Coverage | Accuracy |
|---|---|---|
| PMU signal anomaly detection | **High** — detects all measurable events | Unknown fault type without additional classification |
| Disturbance log cause prefix | **Low** — misses 86% of events (on storm days) | Moderate — 43% are Unknown/None/Other; same event gets different labels |
| Disturbance log sub-cause text | ~58% of logged events | **High when present** — contains root cause, equipment, weather details |
| Physics-based signal classification | Potentially high (computable for all events) | Unknown — needs validation against known-label events |

**Implication:** Build labels from the bottom up: (1) detect events in time series, (2) match to log entries when available, (3) classify using signal physics, (4) use log text as weak supervision.

### 9.3 Spatial Coverage Mismatch

| What | Coverage |
|---|---|
| PMU terminals | 533 across 145 substations |
| Disturbance SectionIDs | 765 unique (only 317 have PMU coverage = 41.4%) |
| Time series files | 500+ terminals per day (subset of 533 — some terminals may have gaps) |

**52.5% of disturbances occur on sections with no PMU.** However, the topology graph enables **indirect observation** — a fault on an unmonitored section still affects voltage and current at neighboring monitored terminals. The spatial propagation analysis (§8.3.3) confirms that events are visible 5 hops away.

### 9.4 Temporal Coverage Mismatch

- Disturbance log: 13.6 years (2009–2022) → 9,369 events
- Time series: 2.7 years (2020–2022) → ~3,027 matchable events
- **68% of disturbance labels have no time series.** These can still be used for metadata-only analysis (cause patterns, section statistics, temporal trends) but not for waveform-based classification.

### 9.5 The Trip ≠ Outage Problem

The disturbance log records **trips** (breaker openings), but does not reliably distinguish:
- **Temporary trip + successful reclose** (line restored in <1 second, no outage)
- **Permanent lockout** (line de-energized, requires manual restoration)
- **Cascading lockout** (not explicitly logged — only visible in time series as voltage → 0kV)

The Operations column gives a hint (high operations count → likely lockout), but confirmation requires checking the time series for whether VP_M returned to normal or stayed at 0.

### 9.6 The Cause ≠ Root Cause Problem

- "Failed AC Circuit Equipment – ice storm" → The root cause is ice (weather), but the prefix says equipment failure
- "Unknown – ice storm" → The root cause is known (ice), but the prefix says unknown
- "None" → Sometimes means genuinely unknown, sometimes means the operator didn't fill in the field

For any model using cause labels: **parse the sub-cause text** to extract root cause, don't rely on prefix alone.

### 9.7 Grid State Changes Are Invisible

Between disturbance events, the grid's operating state changes (switching, load changes, generation dispatch) in ways that aren't logged. The time series captures these changes (step changes in IP_M, VP_A shifts) but without log entries, there's no metadata explaining why. This means:
- Time series "normal" windows may contain unlogged switching events
- Post-event time series may reflect a different grid topology than pre-event
- Negative sampling (picking "clean" windows as normal examples) must verify that no anomalies exist

---

## 10. Ideas for Analysis & Model Building

### 10.1 Time Series + Disturbance Labels (Core ML Pipeline)

- **Disturbance classification from waveforms:** Use PMU time series windows around known disturbance timestamps as input, cause prefix as label. ~3,027 disturbances in 2020–2022 provide training data, with 500+ concurrent terminal signals per event.
- **Anomaly/fault detection:** Train on steady-state windows (no disturbance), detect deviations. VP_M drops, IP_M spikes, F/DF excursions, and phase imbalance are key features.
- **Multi-terminal fusion:** For each disturbance, load time series from the affected terminal AND neighboring terminals (1-hop, 2-hop on topology graph). Fault propagation signatures differ by cause type.
- **Pre-fault vs post-fault signatures:** Some causes (vegetation, equipment degradation) may show pre-fault anomalies hours/days before the trip — compare with sudden causes (lightning) that have no precursor.

### 10.2 Physics-Informed Feature Engineering

- **Instantaneous power flow (P, Q):** Compute from VP_M, IP_M, VP_A, IP_A at every terminal. Changes in P directly reveal load redistribution, generator trips, line trips.
- **Impedance trajectory (R, X):** Compute Z = V/I complex. R-X trajectories during faults classify fault type and estimate distance-to-fault.
- **Sequence component ratios (V₂/V₁, I₂/I₁):** Compute from phase measurements. Direct fault type classifier without ML — pure physics.
- **Power factor changes:** cos(VP_A − IP_A) shifts when reactive power sources trip (capacitor banks, generators).
- **Angle differences between terminals:** δ₁ − δ₂ between two ends of a line = power flow indicator. Sudden angle separation = loss of synchronism risk.
- **ROCOF as first-responder feature:** DF responds in <1 cycle (16.7ms). Use as event timing anchor — more precise than VP_M or IP_M.

### 10.3 Cause Labeling (Label Engineering)

- **LLM label extraction:** Re-classify ~49% of "Unknown" rows using sub-cause text. Extract: root cause, equipment, weather type, resolution, severity.
- **Time-series-informed labeling:** For "Unknown" events in 2020–2022, the waveform itself reveals cause type (lightning = fast transient; ice = gradual sag; equipment = sudden step change).
- **Weak supervision pipeline:** Rule-based prefix cleanup + LLM sub-cause extraction + waveform classification + spatial/temporal propagation → robust multi-label classification.
- **Cross-validation across modalities:** Train waveform classifier on text labels, then use classifier to audit text labels. Disagreements flag mislabeled events.
- **Label confidence scoring:** Grade each label (high: root cause stated + confirmed by waveform; medium: contextual clues; low: "weather in area" or Unknown).

### 10.4 Graph-Based / GNN

- **Spatial-temporal GNN:** Nodes = terminals with time series features, edges = topology. Predict disturbance propagation, classify fault type, detect emerging events.
- **Event type from spatial signature:** Grid-wide events (uniform across terminals) vs local faults (spatial gradient). The spatial VP_M drop pattern alone may classify severity.
- **Cascading failure prediction:** Track current redistribution (IP_M) at hub substations → predict when remaining lines will overload (approaching thermal limits).
- **Parallel line health monitoring:** Divergence between sections 1620/1621 signals N-1 condition before permanent lockout.
- **Unlabeled event detection:** Multi-terminal correlation detects and classifies events the log missed.
- **Vulnerability analysis:** Overlay disturbance frequency on topology — which hubs are most vulnerable?
- **Community detection:** Identify grid protection zones from topology structure; validate against actual cascading patterns.

### 10.5 Temporal Analysis

- **Recurrence prediction:** Given a section's disturbance history + recent time series features, predict time-to-next-event.
- **Storm event segmentation:** Group disturbances within temporal windows into "storm events" spanning multiple sections (e.g., 2020-10-28 = 38 events across 345kV backbone).
- **Trend analysis:** Are certain sections degrading over time? Compare time series baseline statistics year-over-year for aging infrastructure detection.
- **Event-window optimization:** Determine optimal pre/post-event window sizes by cause type — when signals first deviate and when they recover.
- **Anomaly density as storm intensity proxy:** Count events per hour as a storm progression indicator. Can predict when the "quiet before cascade" precedes the hub-level failures.

### 10.6 Spatial Analysis

- **PMU placement optimization:** The 448 unmonitored SectionIDs with disturbance history suggest coverage gaps. Neighboring terminals' time series may still capture events through propagation.
- **Geospatial risk mapping:** Combine lat/lon, voltage level, disturbance frequency, and time series health metrics for spatial risk heat maps.
- **Disturbance propagation speed:** From the subgraph case study, some events propagate hub→periphery while others affect all terminals simultaneously. Measure propagation delay vs hop distance.

### 10.7 Data Engineering

- **Event-focused extraction:** Rather than loading full day files (~480 MB each), extract ±5 min windows around known disturbance timestamps.
- **Positive-sequence reduction:** VP_M, VP_A, IP_M, IP_A, F, DF (6 channels) for ~3× reduction. Add phase A/B/C only when classifying fault type.
- **Downsampling tiers:** 30 Hz for transients (fault clearing), 1 Hz for event-level, 1/60 Hz for daily trends.
- **Negative sampling:** For each disturbance window, sample a "normal" window from the same terminal on a clean day as control. **Must verify no anomalies exist in the "normal" window.**
- **Derived feature pre-computation:** P, Q, Z, V₂/V₁, I₂/I₁ can be pre-computed and stored alongside raw data, reducing on-the-fly computation during training.

### 10.8 Critical Data Quality Warnings (Summary)

1. **Log timestamps lag signal by ~170s** — use signal-based anchoring
2. **86% of signal anomalies are unlabeled** — log is incomplete
3. **Permanent lockouts not logged** — only visible in VP_M → 0kV
4. **Trip ≠ outage** — trips with successful reclose look identical in the log to permanent lockouts
5. **Same cause gets 6+ labels** — normalize aggressively
6. **Cause prefix ≠ root cause** — "Failed Equipment – ice storm" is a weather event
7. **03:00–06:00 logging gap** — 308 anomalies, zero entries
8. **52.5% of events unmonitored** — no PMU on those sections
9. **Grid state changes are invisible** — switching between events not logged
10. **Ketch lat/lon swapped** — fixed in topology module but present in raw Excel
