# PI-STGNN: Physics-Informed Spatial-Temporal GNN for Disturbance Detection on Real PMU Data

## Detailed Implementation Plan & Research Memo

**Project:** PMU Disturbance Analysis — Paper 1
**Date:** February 15, 2026
**Status:** Pre-Implementation (Planning Phase Complete)

---

## Step 1: Research Question

### Primary Question

Can a Graph Neural Network operating on known physical grid topology, with physics-informed features and physics-constrained losses, detect power grid disturbances — including events on unmonitored sections — without requiring labeled training examples?

### Why This Question Matters

- **Practical:** Grid operators need real-time anomaly detection from PMU sensors. Current threshold-based methods miss subtle events and cannot detect faults on unmonitored sections. 52.5% of logged disturbances occur on sections without PMU coverage.
- **Theoretical:** Unsupervised anomaly detection under extreme label noise (86% of detectable anomalies unlabeled, 170s average timestamp lag) is unsolved for graph-structured sensor networks with known physical topology.
- **Fills Gap:** All prior GNN anomaly detection work uses either simulated data (IEEE test cases ≤123 buses) or learned graphs on non-power-system data. No published work combines known topology + physics-informed features + real transmission-scale PMU data.

### Connection to Prior Work

This is Paper 1 in a planned series. The validated topology module (`topology.py`: 145 substations, ~195 edges, 6 components) and comprehensive EDA (`EDA_complete.md`) provide the foundation. The ice storm case study (2020-10-28) serves as the primary validation anchor.

### Success Criteria

```
Criterion                              | Threshold       | Metric Type
====================================== | =============== | ===========
1. Detection recall (logged events)    | >80%            | Tier 2 (log agreement)
2. False positive rate (normal ops)    | <5%             | Tier 1 (physics consistency)
3. Outperform physics thresholds       | +10% F1         | Tier 2 (vs Baseline 1)
4. Graph adds value over per-node      | +5% detection   | Tier 5 (ablation)
5. Unmonitored detection at 1-hop      | >60% recall     | Tier 4 (node masking)
6. Physics losses improve localization | Measurable gain  | Tier 5 (ablation)
```

---

## Step 2: Mathematical Formulation

### Informal Statement

We observe electrical measurements (voltage, current, frequency) at ~145 substations connected by ~195 transmission lines. We know which substations are connected (the graph). We train a model to predict "what should happen next" at each substation based on its recent history and its neighbors' states. When reality deviates from prediction, we flag an anomaly. The key insight: if a fault occurs on an unmonitored line, the current redistribution on neighboring monitored lines reveals it.

### Formal Mathematical Statement

**Given:**
- X(t) ∈ ℝ^{N × F × W} : Multivariate time series at N=145 substations, F∈{6,13} physics features, W=60 timestep window (1Hz)
- A ∈ {0,1}^{N × N} : Adjacency matrix from known grid topology (fixed, not learned)
- E_attr ∈ ℝ^{|E| × D_e} : Edge attributes (voltage ratio, shared-section indicator, hop count), D_e=3

**Find:**
- f_θ : (X(t), A, E_attr) → X̂(t+1) ∈ ℝ^{N × F} : Prediction of next-step features
- a_v(t) = ||X̂_v(t+1) − X_v(t+1)||₂ / σ_v : Anomaly score for node v at time t, where σ_v is the node-specific normalization (IQR from training)

**Subject to:**
- L_total = L_pred + λ₁·L_KCL + λ₂·L_power
- L_pred = (1/N) Σ_v HuberLoss(X̂_v(t+1), X_v(t+1))
- L_KCL = Σ_s (Σ_{v∈T_s} sign_v · Î_v)² (Kirchhoff's Current Law at substations)
- L_power = Σ_{(u,v)∈same_section} (P̂_u + P̂_v)² (power balance on monitored lines)

### Toy Example (N=3, F=2, W=4)

```
Graph: Sub_A ——— Sub_B ——— Sub_C  (linear 3-node grid)

Normal operation (W=4 timesteps, F=2: [VP_norm, freq_dev]):
  Sub_A: [[1.01, 0.01], [1.00, 0.00], [1.01, -0.01], [1.00, 0.00]]
  Sub_B: [[1.00, 0.01], [1.01, 0.00], [1.00, -0.01], [1.01, 0.00]]
  Sub_C: [[0.99, 0.01], [1.00, 0.00], [0.99, -0.01], [1.00, 0.00]]

Model predicts t+1 ≈ [1.01, 0.00] for all → score ≈ 0 → NORMAL

Fault on A-B line:
  Sub_A: [[1.01, 0.01], [1.00, 0.00], [1.01, -0.01], [0.85, -0.15]]  ← voltage sag + freq drop
  Sub_B: [[1.00, 0.01], [1.01, 0.00], [1.00, -0.01], [0.92, -0.10]]  ← propagated effect
  Sub_C: [[0.99, 0.01], [1.00, 0.00], [0.99, -0.01], [0.98, -0.03]]  ← attenuated

Model predicts t+1 ≈ [1.01, 0.00] but sees [0.85, -0.15] → score >> threshold → ANOMALY
Score_A > Score_B > Score_C → localizes fault near A
```

### Real Example Dimensions

- N = 145 substations (141 in main component)
- F = 6–13 features (Tier 1: 6–7; Tier 1+2: up to 13)
- W = 60 timesteps at 1Hz (60 seconds)
- |E| ≈ 195 edges (390 directed)
- Training windows: ~145 substations × 48 hours × 60 windows/hour ≈ 417,600 training samples
- Event windows: 3,027 events × 10min/event × 60 windows/min = ~1.8M evaluation windows

### Key Assumptions

1. **Stationarity of normal behavior** — Grid dynamics are quasi-stationary over the training window. Justified by: power systems operate near steady state >99% of the time; seasonal patterns handled by training on diverse months.
2. **Topology is static** — The physical graph doesn't change. Justified by: transmission topology changes rarely (new line construction is years-scale); operational switching is exactly what we detect.
3. **Spatial propagation of faults** — Disturbances propagate through the graph via Kirchhoff's laws. Justified by: EDA ice storm case study confirms current redistribution visible at neighboring terminals.
4. **1Hz resolution suffices for detection** — Event signatures persist for seconds-to-minutes at 1Hz even though fault transients are sub-cycle. Justified by: EDA shows voltage sags, frequency deviations, and current redistribution are clearly visible at 1Hz.

---

## Step 3: Method Taxonomy

### Landscape of Approaches

We survey 6 candidate methods spanning classical, data-driven, physics-informed, and graph-based approaches.

```
Method                            | Suitability | Key Strength          | Key Weakness
================================= | =========== | ===================== | ========================
A. Physics Threshold Detector     | 3/5         | Simple, interpretable | Misses subtle events
B. Per-Node LSTM Autoencoder      | 3/5         | No graph needed       | No spatial reasoning
C. GDN (Learned Graph GNN)        | 4/5         | Strong GNN baseline   | Learns spurious correlations
D. Anomaly Transformer            | 3/5         | State-of-art temporal | No graph structure
E. PI-STGNN (Proposed)            | 5/5         | Physics + known graph | Novel, validation needed
F. PCA on Concatenated Features   | 2/5         | Linear sanity check   | No nonlinear/graph
```

### Method A: Physics Threshold Detector (Industry Standard)

**Description:** Alert when DF > 0.1 Hz/s OR VP_M drop > 5% OR IP_M spike > 3× baseline. Standard NERC/IEEE protection practice.

**Strengths:** Zero training required; fully interpretable; immediate deployment.
**Weaknesses:** Binary thresholds miss gradual degradation; no spatial reasoning; cannot detect unmonitored events; high false positive rate during load transitions.
**Suitability: 3/5** — The bar ML must clear. If GNN doesn't beat this convincingly, the paper's value proposition is weak.

### Method B: Per-Node LSTM Autoencoder (Unsupervised, No Graph)

**Description:** Train an LSTM encoder-decoder per node to reconstruct input window. Anomaly score = reconstruction error.

**Strengths:** Well-established for time-series anomaly detection; no graph needed.
**Weaknesses:** No spatial reasoning — treats each node independently; reconstruction can memorize local patterns without learning inter-node causality; O(N) separate models.
**Suitability: 3/5** — Isolates the value of graph structure.

### Method C: GDN (Deng & Hooi, 2021 — GNN, Learned Graph)

**Description:** Learns graph from data via embedding similarity, then uses graph attention for prediction. Most-cited GNN anomaly detection method.

**Strengths:** End-to-end learning; proven on sensor networks.
**Weaknesses:** O(N²) graph learning overhead; may learn spurious statistical correlations instead of physical connections; learned graph not interpretable; requires training data for graph construction.
**Suitability: 4/5** — Direct comparison tests the known-topology hypothesis.

### Method D: Anomaly Transformer (Xu et al., 2022)

**Description:** Uses "association discrepancy" mechanism for time-series anomaly detection. Represents best non-graph deep learning approach.

**Strengths:** Strong temporal modeling; state-of-the-art on several benchmarks.
**Weaknesses:** No graph structure; O(W²) attention; designed for single multivariate series, not graph-structured data.
**Suitability: 3/5** — Strong temporal baseline but fundamentally cannot reason about spatial propagation.

### Method E: PI-STGNN (Proposed)

**Description:** Physics-Informed Spatial-Temporal GNN combining TCN temporal encoder, GAT on known topology, and physics-constrained loss (KCL + power balance). Prediction-based anomaly detection.

**Strengths:** Leverages known physical topology (no graph learning); physics features encode domain knowledge; attention weights interpretable on physical edges; can detect events at unmonitored locations via propagation; ~90K parameters (efficient).
**Weaknesses:** Novel combination requiring validation; physics losses depend on data quality (angle consistency); known topology is static.
**Suitability: 5/5** — Best fit for the research question.

### Method F: PCA on Spatially Concatenated Features

**Description:** Concatenate all nodes' features into one vector, apply PCA. Detect anomalies as deviations from top principal components.

**Strengths:** Linear, fast, interpretable; surprisingly strong sanity check.
**Weaknesses:** No nonlinear modeling; ignores graph structure; scales poorly with N×F.
**Suitability: 2/5** — Sanity check only.

### Selected Methods

**Primary:** PI-STGNN (Method E) — novel contribution
**Required Baselines:** Methods A, B, C, D — systematic comparison
**Optional Baselines:** Method F + GDN-with-known-topology (ablation)

**Selection Rationale:** PI-STGNN uniquely combines known physical topology with physics-informed features and losses. The 4 required baselines systematically isolate each contribution: A tests if ML adds value over rules, B tests if graph adds value, C tests if known topology beats learned graph, D tests if graph structure beats strong temporal modeling.

---

## Step 4: Detailed Method — PI-STGNN Architecture

### High-Level Intuition

Imagine you're monitoring a highway network with speed sensors at some intersections. When an accident occurs, traffic slows down — first at the accident site, then at nearby intersections as cars reroute. If you know the road map (our graph), you can predict how each intersection's traffic should behave based on its neighbors. When reality deviates from prediction, something happened. Even if the accident intersection has no sensor, neighboring sensors reveal it through unusual traffic patterns. PI-STGNN does this for electrical grids: it learns normal power flow patterns on the known topology and flags deviations.

### Architecture (4 Components)

```
Raw PMU (20ch, 30Hz) → [C1: Physics Features (offline)] → 6-13 features, 1Hz
                                    ↓
                        [C2: TCN Temporal Encoder]  (per node, shared weights)
                                    ↓
                        h_v ∈ ℝ^64  (temporal embedding per node)
                                    ↓
                        [C3: 2-Layer GAT on Known Topology]  (message passing)
                                    ↓
                        z_v ∈ ℝ^64  (graph-contextualized embedding)
                                    ↓
                        [C4: Prediction Head + Physics Loss]
                                    ↓
                        X̂_v(t+1) → anomaly score a_v(t)
```

### Component 1: Physics Feature Extraction (Offline, Pre-computed)

**Tier 1 Features (confirmed computable, use from start):**

```
#  | Feature              | Formula                              | Physical Meaning
== | ==================== | ==================================== | ========================
1  | VP_M normalized      | VP_M / VP_nominal                    | Voltage deviation (p.u.)
2  | IP_M normalized      | IP_M / rolling_1hr_mean(IP_M)        | Current relative to baseline
3  | Real power P         | VP_M × IP_M × cos(VP_A − IP_A)      | Active power flow
4  | Reactive power Q     | VP_M × IP_M × sin(VP_A − IP_A)      | Reactive power flow
5  | ROCOF (DF)           | Direct from PMU                      | Fastest disturbance indicator
6  | Frequency deviation  | F − 60.0                             | System frequency health
7  | IP_M rate of change  | d(IP_M_norm)/dt                      | Early-warning (precedes V)
```

**⚠️ BLOCKING VALIDATION (V1):** Features 3-4 depend on angle data consistency. If VP_A and IP_A use different reference conventions, P and Q are invalid. Fallback: 6 magnitude-only features {1, 2, 5, 6, 7, plus VP_M rate of change}.

**Tier 2 Features (require validation before use):**

```
#  | Feature              | Validation Required
== | ==================== | ==========================================
8  | V2/V1 ratio          | Must spike >0.05 during known SLG faults
9  | I2/I1 ratio          | Same validation as V2/V1
10 | Impedance |Z|        | Numerically unstable when IP_M→0; clamp
11 | R/X ratio            | Requires validated angle data
12 | VP_M rate of change  | Noise-sensitive at 30Hz; smooth first
13 | Phase imbalance      | max(VA,VB,VC) − min(VA,VB,VC); angle-free
```

### Component 2: TCN Temporal Encoder

```
Architecture: 1D Temporal Convolutional Network
  - 4 residual blocks, dilation [1, 2, 4, 8]
  - Kernel size: 3
  - d_model: 64
  - Receptive field: 60 timesteps (60 seconds at 1Hz)

Input:  x_v ∈ ℝ^{F × W}     (F features × W=60 timesteps)
Output: h_v ∈ ℝ^{d_model=64} (temporal embedding)

Weight sharing: Same TCN for all nodes → learns universal temporal patterns
```

**Why TCN over LSTM:** Parallelizable across nodes (LSTM is sequential), causal (no future leakage), scales linearly with W. Why over Transformer: W=60 is small; Transformer's O(W²) and positional encoding add complexity without benefit.

### Component 3: Graph Attention on Known Topology

```
Architecture: 2-layer GAT, 4 attention heads
  - Layer 1: 1-hop neighbor aggregation
  - Layer 2: 2-hop effects (parallel path redistribution)

Input:  H = {h_v}, A (fixed adjacency), E_attr
Output: Z = {z_v ∈ ℝ^64}

Attention with edge features:
  e_ij = LeakyReLU(a^T · [W·h_i ‖ W·h_j ‖ edge_attr_ij])
  α_ij = softmax_j(e_ij)
  z_i  = σ(Σ_j α_ij · W · h_j)

Edge attributes (D_e = 3):
  1. Voltage ratio: V_nom_u / V_nom_v  (transformer connections)
  2. Shared-section: 1 if PMU monitors the line, 0 if inferred
  3. Hop count: 1 for base edges (informative in masking experiments)
```

**Critical design choice:** Known topology (from `topology.py`) vs. learned graph (GDN). Known topology eliminates O(N²) graph-learning, prevents spurious correlations, and produces interpretable attention weights on physical edges.

### Component 4: Prediction Head + Physics-Informed Loss

```
Prediction: X̂_v(t+1) = MLP(z_v(t)) : ℝ^64 → ℝ^F

Loss:
  L_total = L_pred + λ₁·L_KCL + λ₂·L_power

  L_pred  = (1/N) Σ_v Huber(X̂_v(t+1), X_v(t+1), δ=1.0)
  L_KCL   = Σ_s (Σ_{v∈T_s} sign_v · Î_v)²      [if V5 validates]
  L_power = Σ_{(u,v)∈same_section} (P̂_u + P̂_v)² [if V6 validates]

Lambda sweep: [0.01, 0.05, 0.1, 0.5, 1.0] on validation set

Total parameters: ~90K (TCN: ~50K, GAT: ~35K, edge MLP: ~5K, head: <1K)
```

### Anomaly Scoring

```
Raw score:     a_v(t) = ‖X̂_v(t+1) − X_v(t+1)‖₂
Normalized:    ã_v(t) = (a_v(t) − median_v) / IQR_v    (from training)
Threshold:     EVT-POT (Extreme Value Theory, Peaks Over Threshold)
               Fit GPD to tail of ã distribution; set threshold at desired FAR

Multi-scale scoring:
  Local:    ã_v(t)                          → nearby faults
  Regional: max_{u∈N_2(v)} ã_u(t)          → cluster events
  System:   max_v ã_v(t)                    → grid-wide events
```

### Pseudocode

```python
# Training loop (normal windows only)
for epoch in range(epochs):
    for batch in normal_dataloader:
        X_window = batch['X']  # [B, N, F, W]
        X_target = batch['X_next']  # [B, N, F]

        # Per-node temporal encoding (shared TCN)
        H = tcn(X_window)  # [B, N, d_model]

        # Graph attention (known topology)
        Z = gat(H, edge_index, edge_attr)  # [B, N, d_model]

        # Predict next step
        X_hat = pred_head(Z)  # [B, N, F]

        # Losses
        loss_pred = huber_loss(X_hat, X_target)
        loss_kcl = kcl_violation(X_hat, substation_terminals, signs)
        loss_power = power_balance(X_hat, dual_terminal_sections)
        loss = loss_pred + lambda1 * loss_kcl + lambda2 * loss_power

        loss.backward()
        optimizer.step()

# Inference
for window in test_dataloader:
    X_hat = model(window)
    scores = compute_anomaly_scores(X_hat, X_actual, training_stats)
    if any(scores > evt_threshold):
        flag_anomaly(window, scores)
```

---

## Step 5: Implementation Plan — Phase Decomposition

### Phase Overview

```
Phase | Name                              | Months  | Key Deliverable
===== | ================================= | ======= | ================================
  0   | Feasibility + Data Contracts      | 0–2     | DG1 decided, I/O strategy chosen
  1   | Dataset Build + Baselines         | 2–5     | 7GB extracted dataset, baselines
  2   | PI-STGNN MVP + Scoring            | 5–9     | Working model, calibrated thresholds
  3   | Physics Losses + Evaluation       | 9–14    | Ablations, paper-ready results
```

### Phase 0: Feasibility + Data Contracts (Months 0–2)

#### Beads

```
Bead   | Title                                    | Type    | Risk   | Deps   | Acceptance
====== | ======================================== | ======= | ====== | ====== | ============================
B0.1   | Topology → PyG graph contract            | [SETUP] | LOW    | —      | graph_pyg.pt loads; counts match
B0.2   | CSV I/O profiling spike                  | [SPIKE] | MEDIUM | —      | Measured sec/file; strategy chosen
B0.3   | Tier-1 feature computation spike          | [SPIKE] | MEDIUM | B0.2   | Features computed on 10 terminals
B0.4   | ⚠️ Angle consistency check (BLOCKING)     | [SPIKE] | HIGH   | B0.3   | DG1: feature set decided
B0.5   | KCL sign convention spike                | [SPIKE] | MEDIUM | DG1    | KCL feasibility quantified
B0.6   | L_power coverage count                   | [SPIKE] | LOW    | B0.1   | Count of dual-terminal sections
```

**Decision Gate 1 (DG1) — End of B0.4:**
- IF angle consistency PASSES → use full 13 features (Tier 1+2 pending V4)
- IF angle consistency FAILS → use 6 magnitude-only features; drop P, Q, Z, R/X
- This decision affects: feature ablation design, physics loss formulation, paper framing

#### Phase 0 Exit Criteria

- [ ] DG1 decided with written evidence
- [ ] I/O strategy chosen based on measured benchmarks
- [ ] Physics-loss feasibility quantified (KCL sign + L_power coverage)

---

### Phase 1: Dataset Build + Baselines (Months 2–5)

#### Beads

```
Bead   | Title                                    | Type      | Risk   | Deps      | Acceptance
====== | ======================================== | ========= | ====== | ========= | ============================
B1.1   | Manifest generator                       | [EXPLORE] | LOW    | B0.1      | Reproducible (TermID,date) list
B1.2   | Downsampling method decision              | [SPIKE]   | LOW    | B0.2      | V2: method chosen on 5 faults
B1.3   | Event window extractor (230TB→events)     | [MODEL]   | HIGH   | B1.1,B1.2 | 3,027 windows extracted
B1.4   | Normal window selector + cleaning         | [MODEL]   | MEDIUM | B1.2,DG1  | Clean training intervals
B1.5   | Substation aggregation module             | [MODEL]   | MEDIUM | DG1       | V3: aggregation sanity checks
B1.6   | Dataset packaging (training tensors)      | [MODEL]   | MEDIUM | B1.3-B1.5 | V4: ~7GB, loads in 32GB RAM
B1.7   | Baseline implementations (4 required)     | [MODEL]   | MEDIUM | B1.6      | V5: all baselines run end-to-end
```

#### Data Pipeline: 230TB → ~7GB

```
Stage A: Build Manifests (no CSV reads)
  Input:  Excel PMU metadata + disturbance log + topology graph
  Output: events_manifest.parquet  → {event_id, section_id, timestamp, date,
                                      anchor_time, k_hop_substations, term_ids}
          normal_intervals.parquet → {interval_id, start_ts, end_ts}

Stage B: Term-Day 1Hz Cache (one-time conversion)
  For each unique (TermID, date) in manifests:
    → Stream-read CSV → downsample to 1Hz → compute Tier-1 features
    → Save cache/{TermID}/{date}.parquet (~1MB vs 480MB)
  Benefit: event extraction becomes fast slicing from cached files

Stage C: Assemble Model-Ready Tensors
  → Aggregate terminals to substations (aggregation rules from §3.3)
  → Pack into contiguous arrays: X[t, N, F], mask[t, N, F]
  → Write dataset_index.json mapping IDs → paths + splits (60/20/20)
```

**Volume Estimate:**
```
Event windows:  3,027 events × 25 terminals × 600s × 13 features × 4B ≈ 5.7 GB
Normal windows: 145 subs × 48 hrs × 3600s × 13 features × 4B            ≈ 1.3 GB
Total:          ~7 GB (fits comfortably in 32GB RAM)
```

#### Phase 1 Exit Criteria

- [ ] Deterministic dataset index produced; extraction reproducible
- [ ] V2 passed (downsampling decision documented)
- [ ] V3 passed (aggregation sanity: per-unit VP, summed I/P)
- [ ] V4 passed (extraction QA: counts, storage ~7GB, missingness tracked)
- [ ] V5 passed (all 4 baselines run end-to-end with metrics)

---

### Phase 2: PI-STGNN MVP + Scoring (Months 5–9)

#### Beads

```
Bead   | Title                                    | Type    | Risk   | Deps   | Acceptance
====== | ======================================== | ======= | ====== | ====== | ============================
B2.1   | Model skeleton (TCN + GAT + head)        | [MODEL] | LOW    | B1.6   | V6: ~90K params, shapes correct
B2.2   | Prediction loss (Huber) + training loop  | [MODEL] | LOW    | B2.1   | Loss decreases, no NaN
B2.3   | Anomaly scoring + EVT threshold          | [MODEL] | MEDIUM | B2.2   | V7: stable scores, controllable FAR
B2.4   | Iterative cleaning (Layer 3)             | [EVAL]  | LOW    | B2.3   | Retrained model improves stability
B2.5   | Hyperparameter search                    | [MODEL] | LOW    | B2.3   | Best config on val set documented
```

**Hyperparameter Search Space:**
```
Parameter            | Values to Test
==================== | ==========================
d_model              | {32, 64, 128}
GAT layers           | {1, 2, 3}
Attention heads      | {2, 4, 8}
Input window W       | {30, 60, 120}
Learning rate        | {1e-4, 5e-4, 1e-3, 1e-2}
Sliding window stride| {1, 5, 10}
```

#### Phase 2 Exit Criteria

- [ ] V6 passed (param count, shape tests, overfit on tiny batch)
- [ ] V7 passed (score distributions stable, EVT fit sane)
- [ ] PI-STGNN outperforms at least Baseline 1 (physics thresholds) on validation set
- [ ] Iterative cleaning completed (one pass)

---

### Phase 3: Physics Losses + Evaluation + Paper (Months 9–14)

#### Beads

```
Bead   | Title                                    | Type    | Risk   | Deps       | Acceptance
====== | ======================================== | ======= | ====== | ========== | ============================
B3.1   | Decision Gate 2 (physics losses)         | [EVAL]  | HIGH   | B0.5,B0.6  | Written decision + config
B3.2   | Physics losses + lambda sweep            | [MODEL] | MEDIUM | B3.1,B2.3  | V8: ablation table
B3.3   | Node-masking experiment (hop analysis)    | [EVAL]  | HIGH   | B2.3       | V9: detection vs distance curves
B3.4   | Attention visualization + case studies    | [VIZ]   | LOW    | B3.2       | V10: paper-ready figures
B3.5   | Feature ablation (Tier 1 vs 1+2)         | [EVAL]  | LOW    | B3.2       | Ablation table
B3.6   | Architecture ablation (GAT vs GCN, etc.) | [EVAL]  | LOW    | B2.3       | Ablation table
B3.7   | Synthetic fault injection                 | [EVAL]  | MEDIUM | B2.3       | Detection sensitivity curves
B3.8   | HDBSCAN clustering on embeddings          | [EVAL]  | LOW    | B3.2       | t-SNE/UMAP visualization
B3.9   | Manual validation of 50 alerts            | [EVAL]  | MEDIUM | B3.3       | Classification: real/artifact/FP
B3.10  | Final test-set evaluation (6 tiers)       | [EVAL]  | LOW    | B3.2-B3.9  | All metrics on test split
B3.11  | Paper writing (IEEE format)               | [VIZ]   | LOW    | B3.10      | Draft submitted
```

**Decision Gate 2 (DG2) — B3.1:**
- IF V5 (KCL) PASSES AND V6 (L_power coverage ≥20 sections) → use both physics losses
- IF only one validates → use that one only
- IF both fail → L_pred only; reframe paper as "GNN with physics-derived features"

#### Evaluation Framework (6 Tiers)

```
Tier | Name                    | Labels Needed? | What It Tests
==== | ======================= | ============== | ================================
  1  | Physics consistency     | NO             | Predictions obey physical laws
  2  | Log agreement           | Partial        | Detection aligns with disturbance log
  3  | Synthetic injection     | Synthetic      | Controlled sensitivity analysis
  4  | Node masking            | Partial        | Unmonitored section detectability
  5  | Ablation studies        | Partial        | Component contributions
  6  | Manual validation       | Expert review  | Ground-truth for unexplained alerts
```

#### Phase 3 Exit Criteria

- [ ] V8 passed (physics ablation honest, documented)
- [ ] V9 passed (unmonitored detection quantified with hop-distance curves)
- [ ] V10 passed (all figures reproducible from single script)
- [ ] Test-set evaluation complete (test split touched only once)
- [ ] Paper draft ready for internal review

---

## Step 6: Risk Assessment

### Technical Risk Matrix

```
Risk                                      | Prob | Impact | Phase | Mitigation
========================================= | ==== | ====== | ===== | ================================
R1. Angle data quality blocks P/Q/Z       | 25%  | HIGH   | 0     | Fallback to Tier-1 (6 features)
R2. Known topology ≈ learned graph        | 15%  | HIGH   | 3     | Pivot to interpretability angle
R3. Detection recall too low              | 20%  | MED    | 3     | Stratify by severity; 1Hz caveat
R4. Unmonitored detection drops >1 hop    | 35%  | MED    | 3     | Report honestly; severity strat.
R5. Data extraction I/O too slow          | 20%  | MED-L  | 1     | Parallelize; term-day cache
R6. KCL conventions inconsistent          | 30%  | MED    | 0     | Drop L_KCL; report as neg. result
R7. Normal windows contaminated           | 40%  | MED    | 1-2   | 3-layer cleaning + Huber loss
R8. Threshold sensitivity (seasonal)      | 25%  | MED    | 2     | EVT + season-stratified reporting
R9. Physics losses don't help             | 30%  | MED    | 3     | Report ablation honestly
R10. Label noise inflates/deflates eval   | 40%  | MED    | 3     | Multi-tier eval; physics tier
```

### Worst-Case Scenario

If R1 + R6 + R9 all trigger (angles fail + KCL fails + physics losses don't help): paper becomes "Spatial-Temporal GNN with Physics-Derived Features for Grid Disturbance Detection." Still publishable — real PMU data at scale and node-masking experiment remain novel. But less distinctive.

### Best-Case Scenario

All validations pass: full "Physics-Informed Spatial-Temporal GNN" with both physics losses improving localization, 13-feature set, and strong unmonitored detection to 2+ hops.

---

## Step 7: Parallel Execution Tracks

### Track Structure

```
Track | Name           | Owner Focus         | Beads                    | Blocks
===== | ============== | =================== | ======================== | ================
  A   | Data/ETL       | Pipeline engineering | B0.2, B1.1-B1.6         | Tracks C, D
  B   | Physics/Feat   | Domain validation    | B0.3-B0.6, DG1, DG2     | Feature decisions
  C   | Core Model     | ML engineering       | B2.1-B2.5               | Track D (scoring)
  D   | Baselines+Eval | Benchmarking         | B1.7, B3.3-B3.10        | Paper track
  E   | Paper/Figures  | Documentation        | B3.4, B3.11, configs    | —
```

### Dependency Graph

```
              B0.1 (topology contract)
             /    \
        B0.2       B0.6 (L_power count)
         |            \
        B0.3           \
         |              \
     ⚠️ B0.4 (DG1)      \
       / |  \             \
   B0.5  |   B1.2         |
     |   |     |           |
     |  B1.5  B1.1         |
     |    \   / |          |
     |    B1.3 B1.4        |
     |      \  /           |
     |      B1.6           |
     |     /    \          |
     |   B2.1   B1.7       |
     |    |    (baselines)  |
     |   B2.2              |
     |    |                |
     |   B2.3              |
     |   / | \             |
     | B2.4 B2.5           |
     |   |                 |
     +---+--------→ B3.1 (DG2)
                     |
                    B3.2
                   / | \
              B3.3 B3.4 B3.5-B3.8
                \   |   /
                 B3.10
                   |
                 B3.11 (paper)
```

### Computational Resource Plan

```
Environment         | Usage                                    | Estimate
=================== | ======================================== | =========
Local (32GB RAM)    | Feature extraction, baselines, PI-STGNN  | All phases
Single GPU (8-12GB) | PI-STGNN training (~90K params)          | Phase 2-3
                    | Batch size 16: ~35MB GPU memory           |
                    | Training: hours, not days                 |
Parallelization     | CSV extraction: embarrassingly parallel   | Phase 1
                    | per-event or per-(TermID,date)            |
```

---

## Step 8: Validation Checkpoints (V1–V10)

### Consolidated Validation Schedule

```
ID  | Name                           | Phase | Blocking?          | When (Week)
=== | ============================== | ===== | ================== | ===========
V1  | Angle reference consistency    | 0     | YES (DG1)          | Week 4
V2  | VP_M nominal lookup            | 0     | YES (DG1)          | Week 4
V3  | IP_M baseline stability        | 0     | No                 | Week 4
V4  | V2/V1 during known faults      | 1     | No (Tier 2 only)   | Week 6
V5  | KCL at hub substations         | 0     | YES (for L_KCL)    | Week 10
V6  | Power balance dual-terminal    | 0     | YES (for L_power)  | Week 10
V7  | Data gap quantification        | 1     | No                 | Week 3
V8  | Downsampling method comparison | 1     | No                 | Week 5
V9  | Sliding window stride          | 2     | No                 | Week 14
V10 | Normal-window contamination    | 1     | Informational       | Week 8
```

### Gate Flow

```
V1 + V2 → DG1 (Feature Set)
            ↓
    [Build dataset with chosen features]
            ↓
V5 + V6 → DG2 (Physics Losses)
            ↓
    [Train model with chosen losses]
            ↓
V8 + V9 → Final evaluation configuration
            ↓
V10 → Paper-ready results
```

---

## Expected Paper Structure (IEEE, ~11 pages)

```
Section | Title                                | Pages | Content
======= | ==================================== | ===== | =============================
I       | Introduction                         | 1.5   | 3 challenges, 3 contributions
II      | Related Work                         | 1.5   | PMU detection, GNN AD, PINNs
III     | Dataset and Problem Formulation       | 1.5   | SPP grid, EDA, formal problem
IV      | Proposed Method (PI-STGNN)           | 2.5   | 4 components, features, loss
V       | Experimental Setup                   | 1.0   | Pipeline, splits, baselines
VI      | Results and Discussion               | 2.5   | Tables, ablations, masking, case study
VII     | Conclusion                           | 0.5   | Summary, limitations, future work
```

### Three Novelty Claims

1. **First GNN anomaly detection on real PMU data with known grid topology at transmission scale** (141 substations, 533 terminals, 2.7 years)
2. **Physics-informed feature engineering + physics-constrained loss** encoding domain knowledge as both input representation and training objective
3. **First quantified demonstration that events on unmonitored sections are detectable via graph propagation** validated by node-masking experiments on real data

---

## Appendix A: Spike Protocol Summary

```
Spike ID | Question                                    | Time-Box | Data Scope
======== | =========================================== | ======== | ====================
SP-01    | CSV I/O: read throughput for ±5min slice?   | 2 hours  | 5 files, 3 methods
SP-02    | Tier-1 features: compute without NaN?       | 4 hours  | 10 terminals × 1 day
SP-03    | Angle consistency: P sign/magnitude sane?   | 4 hours  | 10 terminals, 3 voltages
SP-04    | KCL sign: steady-state current sum ≈ 0?     | 4 hours  | 3 hub substations
SP-05    | Downsampling: decimation vs stats on faults? | 2 hours  | 5 known fault events
SP-06    | Memory: full graph + batch fits in 32GB?    | 1 hour   | Synthetic data, full N
```

## Appendix B: Key Code Dependencies

```
Existing (validated):
  topology.py         → build_topology(), load_topology(), get_neighbors(),
                        get_disturbance_terminals(), get_neighbor_terminal_ids()

To Build:
  extract_events.py   → Event window extraction pipeline (Phase 1)
  features.py         → Physics feature computation (Phase 0-1)
  dataset.py          → PyTorch Geometric dataset + dataloaders (Phase 1)
  model.py            → PI-STGNN: TCN + GAT + prediction head (Phase 2)
  losses.py           → Huber + L_KCL + L_power (Phase 2-3)
  scoring.py          → Anomaly scoring + EVT thresholding (Phase 2)
  baselines.py        → 4 required baseline implementations (Phase 1)
  evaluate.py         → 6-tier evaluation framework (Phase 3)
  visualize.py        → Attention maps, case studies, ablation plots (Phase 3)

Libraries:
  PyTorch + PyTorch Geometric (GAT, graph utils)
  networkx (topology, already used)
  openpyxl (Excel parsing, already used)
  scipy (EVT fitting, signal processing)
  scikit-learn (PCA baseline, HDBSCAN)
  pandas + pyarrow (data pipeline)
  matplotlib (visualization)
```

## Appendix C: Monthly Milestone Calendar

```
Month  | Milestone                                          | Gate
====== | ================================================== | ============
  1    | CSV profiling + Tier-1 spike + angle validation    | —
  2    | DG1 decided; KCL/L_power spikes; topology→PyG     | DG1
  3    | Manifests built; extraction pipeline operational   | —
  4    | Event extraction complete; normal windows cleaned  | V2-V4
  5    | Dataset packaged; all 4 baselines running          | V5
  6    | PI-STGNN v1 (pred only) training + scoring         | V6-V7
  7    | Hyperparameter search; iterative cleaning          | —
  8    | DG2; physics losses integrated (if validated)      | DG2, V8
  9    | Node-masking experiment; feature/arch ablation     | V9
 10    | Synthetic injection; attention visualization       | —
 11    | Manual validation (50 alerts); final test eval     | V10
 12    | Clustering analysis; case study figures            | —
 13    | Paper draft; internal review                       | —
 14    | Revisions + submission to IEEE T-PS or T-SG        | SUBMIT
```
