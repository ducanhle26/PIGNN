# Paper 1: Physics-Informed Spatial-Temporal GNN for Disturbance Detection on Real PMU Data

## Revised Research Plan — Feasibility-Checked Version

---

## 0. One-Sentence Pitch

Learn normal grid behavior via graph-structured prediction over known physical topology with physics-informed features, then detect anomalies as deviations — and prove that events on unmonitored sections are detectable through graph propagation.

---

## 1. Precise Problem Formulation

### 1.1 What We Are Solving

We have three data sources describing the same physical system at different levels of fidelity. The PMU time series provides high-frequency (30Hz) electrical measurements at 533 terminals across 145 substations. The grid topology, built from the PMU metadata sheet via shared SectionIDs and terminal naming conventions, gives us the physical connectivity as a graph with 145 nodes and 195 edges. The disturbance log provides 3,027 event records within the time-series window (2020-01 to 2022-08), but these labels are unreliable: 86% of signal-detectable anomalies are unlabeled, timestamps lag signals by ~170 seconds on average, the same root cause receives 6+ different label strings, and 52.5% of logged events occur on sections without PMU coverage.

The detection task is: given the graph and multivariate time series, identify when and where anomalous grid behavior occurs, without relying on clean labels for training. The key differentiator is demonstrating that events on unmonitored sections (no PMU) can be detected through signal propagation to neighboring monitored terminals.

### 1.2 Formal Task Definition

This is a prediction-based anomaly detection problem. At each time step t, the model uses the graph structure and multi-hop neighborhood to predict the next step's physics features for each node. Anomaly score equals prediction error.

The input consists of X(t) in R^{N × F × W} representing N nodes, F features, and W window length, along with A in R^{N × N} as the adjacency matrix from the known grid topology, and E_attr in R^{|E| × D_e} as edge attributes (voltage ratio, hop count, shared-section indicator). The output is X_hat(t+1) in R^{N × F}, the predicted next-step features for each node. The anomaly score for node v at time t is the normalized prediction error: a_v(t) = ||X_hat_v(t+1) - X_v(t+1)||_2 / sigma_v.

**Why prediction-based rather than reconstruction-based:** Prediction forces the model to learn causal relationships between nodes. If Woodward EHV's current changes, the model must predict how Tatonga's voltage responds. Reconstruction-based autoencoders can compress without learning inter-node causality — they can memorize local patterns without understanding spatial dependencies.

### 1.3 Scope Boundaries

This paper does NOT attempt to fix the label problem (that is a separate label-engineering paper), discover novel event types through clustering (that is a future paper), or build a production-ready streaming system. It DOES attempt to demonstrate that physics-informed GNNs on known topology outperform topology-unaware baselines, prove that unmonitored-section events are detectable via graph propagation, and validate on the largest real PMU dataset in the published literature.

---

## 2. Architecture Design

### 2.1 High-Level Architecture: PI-STGNN (Physics-Informed Spatial-Temporal GNN)

The architecture has four sequential components. First, a Physics Feature Extraction module (offline, pre-computed) transforms raw PMU signals into physically meaningful features. Second, a Per-Node Temporal Encoder (1D-CNN/TCN) processes the time-series window for each node independently. Third, a Graph Attention Layer (GAT on known topology) aggregates information from neighboring nodes using learned attention weights on the fixed graph structure. Fourth, a Prediction Head (MLP per node) generates next-step feature predictions, with the training loss combining standard prediction error with physics-informed penalty terms for KCL and power balance violations.

### 2.2 Component 1: Physics Feature Extraction (Offline, Pre-computed)

This component is not learned. It transforms the 20 raw PMU channels into a smaller set of physically interpretable features computed before training.

**Feature Set — Tiered by Computational Reliability:**

The features are organized into two tiers based on how confidently they can be derived from the raw data.

**Tier 1 features (confirmed computable, use from the start):** These are the six features that can be computed directly and reliably from the raw PMU data.

Feature 1 is VP_M normalized, computed as VP_M divided by VP_nominal (where VP_nominal comes from the Voltage column in the PMU metadata: 199,186V for 345kV, 79,674V for 138kV, 39,837V for 69kV). This captures voltage deviation from nominal in per-unit terms, making it comparable across voltage levels. The EDA confirms steady-state VP_M values are consistent with these nominals (e.g., Terminal 112 at 345kV shows VP_M mean of 205,034V).

Feature 2 is IP_M normalized, computed as IP_M divided by IP_baseline, where IP_baseline is a rolling 1-hour mean. Current lacks a universal nominal value (it depends on loading), so the rolling baseline provides a relative reference. The EDA case study shows IP_M ranges from 70A (light load) to 816A (post-cascade overload) on the same terminal, confirming the need for adaptive normalization.

Feature 3 is real power P, computed as VP_M × IP_M × cos(VP_A − IP_A). The EDA Section 3.4.1 provides this exact formula and confirms it is computable from our columns. VP_A and IP_A are both measured relative to GPS-synchronized UTC, so the angle difference (VP_A − IP_A) is the actual power factor angle.

Feature 4 is reactive power Q, computed as VP_M × IP_M × sin(VP_A − IP_A). Same data requirements as P, confirmed computable.

Feature 5 is ROCOF (DF), taken directly from the raw PMU data — no computation needed. The EDA identifies DF as "the fastest disturbance indicator, system-wide" and notes it responds within one cycle (16.7ms).

Feature 6 is frequency deviation, computed as F − 60.0. Direct from raw data. The EDA confirms F is in Hz with 60 Hz nominal.

**⚠️ VALIDATION CHECKPOINT (before adding Tier 2):** Before trusting Tier 1 features, run the following checks on 10 randomly selected terminals spanning 345kV, 138kV, and 69kV.

Check 1: Verify VP_A and IP_A angle reference consistency. Compute P = VP_M × IP_M × cos(VP_A − IP_A) for a known heavy-load period. If P is positive and in the expected MW range for that line's rating, the angle references are consistent. If P is consistently negative or nonsensical, the angles may use different conventions. This is a blocking issue — if angles are inconsistent, P, Q, Z, and R/X are all invalid.

Check 2: Verify VP_M normalization. Compare VP_M / VP_nominal for terminals at the same substation but different voltage levels. The per-unit values should be similar (both near 1.0 under normal conditions). If they diverge significantly, the VP_nominal lookup may be wrong for some terminals.

Check 3: Verify IP_M baseline stability. Plot the 1-hour rolling mean of IP_M for a clean day. It should be smooth and track daily load patterns. If it is erratic, the baseline window may need to be longer (4 hours, 24 hours) or use a more robust estimator (median instead of mean).

**Tier 2 features (require validation before use):** These six features involve more complex derivations and are numerically sensitive.

Feature 7 is V2/V1 ratio (negative-to-positive sequence voltage ratio), computed via the Fortescue transform from phase voltages VA_M, VA_A, VB_M, VB_A, VC_M, VC_A. The EDA Section 3.3.2 provides the exact formula. This ratio should be ~0 during normal balanced operation and spike during unbalanced faults. Validation: compute V2/V1 during a known single-line-to-ground fault from the disturbance log. It should spike above 0.05. If it stays near zero or is noisy during known faults, the phase angle data may have quality issues.

Feature 8 is I2/I1 ratio (negative-to-positive sequence current ratio), computed identically to V2/V1 but for currents. More sensitive than voltage for remote faults. Same validation approach.

Feature 9 is impedance magnitude Z, computed as VP_M / IP_M. Numerically unstable when IP_M approaches zero (open breaker, lightly loaded line). Mitigation: clamp IP_M to a minimum of 1A before dividing. When IP_M < 5A, set Z to NaN and use a missing-data indicator feature instead. Validate by checking Z during a known fault — it should drop sharply (low-impedance fault path).

Feature 10 is R/X ratio, computed from the complex impedance Z_complex = (VP_M × exp(j×VP_A)) / (IP_M × exp(j×IP_A)), then R = Re(Z_complex) and X = Im(Z_complex). Requires valid angle data (same caveat as P and Q). Numerically unstable when X approaches zero. The R/X ratio distinguishes resistive faults (vegetation, high-impedance faults: high R/X) from bolted faults (low R/X). Validate on known fault types if available.

Feature 11 is VP_M rate of change, computed as the first difference d(VP_M)/dt. Straightforward computation, but sensitive to noise at high sampling rates. At 1Hz, this is simply VP_M(t) − VP_M(t−1), which is stable. At 30Hz, apply a small smoothing filter first (3-point moving average).

Feature 12 is phase imbalance, computed as max(VA_M, VB_M, VC_M) − min(VA_M, VB_M, VC_M). This is a simpler alternative to V2/V1 that doesn't require angle data. It captures the same physical phenomenon (asymmetric faults) with lower numerical risk. The EDA shows normal phase imbalance at Terminal 112 is ~1,972V (~1% of 205kV). Values exceeding 5% indicate a significant unbalanced condition.

**⚠️ KEY DECISION POINT:** If the Tier 1 validation checks fail (particularly the angle consistency check), fall back to a reduced feature set: VP_M normalized, IP_M normalized, DF, F−60, phase imbalance, and VP_M rate of change. These six features require only magnitude data and frequency, avoiding all angle-dependent computations. This is a viable fallback — the model loses P, Q, Z, and sequence components, but retains the core detection capability. Document this decision and the validation results in the paper regardless of outcome. "We validated angle consistency across 10 terminals and found [result]" is a contribution in itself.

**Feature Addition: IP_M rate of change.** Add d(IP_M)/dt as Feature 13. The EDA case study shows that current changes precede voltage changes by 30-90 seconds in some events (Section 8.2.2: "Current precedes voltage for some events: IP_M changes 30–90 seconds before VP_M drops, suggesting protection relay operation"). This is a strong early-warning indicator that the original plan omitted. Same computation as VP_M rate of change but applied to normalized IP_M.

**Summary:** Start with 6-7 Tier 1 features. After validation, expand to 11-13 features if the angle data is reliable. If not, stay with Tier 1. The ablation study (Section 5) will quantify the contribution of each tier.

### 2.3 Component 2: Per-Node Temporal Encoder

Architecture: 1D Temporal Convolutional Network (TCN) with dilated causal convolutions.

The input is x_v in R^{F × W} (F features × W timesteps for node v), and the output is h_v in R^{d_model} (temporal embedding for node v).

The TCN has 4 residual blocks with dilation factors [1, 2, 4, 8], kernel size 3, and d_model = 64. This gives a receptive field of 2 × (1 + 2 + 4 + 8) × (3 − 1) = 60 timesteps. At 1Hz sampling, that is 60 seconds — sufficient to capture fault clearing (50-83ms at full rate, but the cleared/unclearedstate is visible at 1Hz), auto-reclose sequences (0.3-30s), and post-event redistribution (1-10s).

The TCN is chosen over LSTM because it is parallelizable across nodes (LSTM is sequential), causal (no future leakage), and scales linearly with window length (Transformer is O(W²)). It is chosen over Transformers because the window lengths we use (60-300 timesteps) are small enough that the TCN's fixed receptive field is sufficient, and the positional encoding overhead of Transformers adds complexity without benefit at this scale.

**Weight sharing:** The TCN weights are shared across all nodes. This is critical for generalization — the model learns temporal patterns that are universal (fault signatures, load patterns) rather than node-specific. Node-specific behavior is captured by the graph attention layer in the next component.

### 2.4 Component 3: Graph Attention Layer (on Known Topology)

Architecture: 2-layer GAT operating on the known grid topology A.

The input consists of H = {h_v : v in V} (node embeddings from the temporal encoder), A in {0,1}^{N×N} (adjacency from topology.py, fixed and not learned), and E_attr in R^{|E| × D_e} (edge attributes). The output is Z = {z_v : v in V} (graph-contextualized embeddings).

**Critical design choice — known topology vs. learned graph:** GDN (Deng & Hooi, 2021) learns the graph from data via embedding similarity. We use the known physical topology as the graph and learn only attention weights. This is motivated by three considerations. First, electricity follows Kirchhoff's laws along physical conductors, not arbitrary statistical correlations. Second, the known graph eliminates O(N²) graph-learning overhead and the risk of learning spurious correlations. Third, attention weights on known edges are directly interpretable — "during this event, the model attended most to the Tatonga→Woodward EHV edge" has operational meaning.

**Edge attributes (D_e = 3, with one optional):**

Attribute 1 is voltage ratio: V_nominal_u / V_nominal_v. This captures transformer connections between voltage levels. A 345kV-to-138kV edge has ratio 2.5. Same-voltage edges have ratio 1.0. This is computable from the PMU metadata Voltage column — no external data needed.

Attribute 2 is shared-section indicator: 1 if nodes u and v share a SectionID (meaning a PMU terminal monitors the line between them), 0 if the edge is inferred from terminal naming only. This tells the model whether the edge has direct measurement coverage.

Attribute 3 is hop count: always 1 for direct neighbors in the base graph, but becomes >1 if you add virtual edges for multi-hop shortcuts. For the base model, this is trivially 1 for all edges. It becomes informative in the node-masking experiment where you evaluate detection at different hop distances.

**⚠️ DROPPED ATTRIBUTE: Electrical distance (1/Z_line).** The original plan proposed using line impedance as an edge attribute, but this requires power flow model data (line impedance values from SPP's network model) that may not be available. Geographic distance (from lat/lon) is a poor proxy because electrical impedance depends on conductor type, bundling, and tower configuration, not just length. Drop this attribute unless you can obtain line impedance data from SPP. Document the omission and its potential impact.

**Multi-head attention with edge features:**

```
e_ij = LeakyReLU(a^T · [W·h_i || W·h_j || edge_attr_ij])
alpha_ij = softmax_j(e_ij)      # normalize over neighbors of i
z_i = sigma(sum_j alpha_ij · W · h_j)
```

4 attention heads, concatenated, then fed through a linear layer to produce d_model = 64 dimensional output. Two GAT layers: the first layer captures direct neighbor interactions (1-hop), the second captures 2-hop effects (parallel path redistribution, as seen in the ice storm case study where Badger absorbed load when the Woodward EHV-Tatonga lines tripped).

### 2.5 Component 4: Prediction Head and Loss

Per-node MLP predicting next timestep's features: x_hat_v(t+1) = MLP(z_v(t)), mapping from R^{d_model} to R^{F}.

**Loss function:**

L_total = L_pred + lambda_1 × L_KCL + lambda_2 × L_power

**L_pred (standard prediction loss):** Huber loss per node, averaged across nodes. Huber loss (delta=1.0) is preferred over MSE because it is robust to outliers — if a few training windows are contaminated with unlabeled anomalies (which is likely given the 86% unlabeled rate), Huber loss will down-weight their contribution rather than letting them dominate the gradient. L_pred = (1/N) × sum_v HuberLoss(x_hat_v(t+1), x_v(t+1)).

**L_KCL (Kirchhoff's Current Law — physics constraint):**

At each substation, the sum of currents entering must equal the sum leaving. For substation s with terminals T_s that monitor lines connected to it, the predicted currents should approximately conserve: L_KCL = sum_s (sum_{v in T_s} sign_v × I_v_predicted)^2, where sign_v indicates the current direction convention (into or out of the substation).

**⚠️ IMPLEMENTATION CONCERN:** Computing sign_v requires knowing the current direction convention for each terminal. The terminal naming convention "SubA-SubB" at SubA suggests current flows from SubA toward SubB (positive direction). However, this needs validation — check whether IP_M is consistently positive for power flowing in the expected direction. If the convention is inconsistent across terminals, L_KCL becomes unreliable.

**Practical validation for L_KCL:** Pick a hub substation like Woodward EHV (8 connections, terminals 112, 281, 434 and others). During steady state, compute sum of signed currents across all its monitored terminals. If this sum is near zero (relative to the individual current magnitudes), the convention is consistent and KCL is enforceable. If not, investigate the sign convention or drop L_KCL.

**L_power (power flow conservation — physics constraint):**

For two terminals on the same SectionID (monitoring both ends of the same line), the power leaving one end should approximately equal the power arriving at the other: L_power = sum_{(u,v) in same_section} (P_u_predicted + P_v_predicted)^2. This neglects line losses (typically 1-3% for transmission lines), which introduces a small bias but does not invalidate the constraint.

**⚠️ COVERAGE CHECK:** How many SectionIDs have PMU terminals at both ends? The EDA reports 146 multi-substation SectionIDs, but not all have PMUs at both ends. Check: for each multi-substation SectionID, count the number of terminals. Those with exactly 2 terminals at different substations are usable for L_power. If this count is small (<20), L_power may have too few supervision signals to be effective.

**Why KCL and power balance, and not other physics equations:**

These are chosen because they are (a) computable from our features without external data, (b) fundamental conservation laws (not heuristics), (c) constraints that hold during normal operation and are violated during faults, making violations informative as anomaly indicators.

Other physics equations were considered and excluded for specific reasons. Kirchhoff's Voltage Law (KVL) requires knowing loop topology and accurate line impedances, which we may not have. The swing equation (frequency dynamics) requires generator inertia constants, which are not in our dataset. Ohm's law (V = IZ on a line) is essentially captured by the impedance feature (Feature 9), making a separate loss term redundant.

**Precedent in the literature:** Physics-informed neural networks (PINNs) for power systems have been explored by Misyris et al. (2020) for dynamic simulation and by Huang et al. (2022) for power flow. Zamzam and Baker (2020) used physics constraints in learning optimal power flow. The specific combination of KCL + power balance as soft constraints in a GNN anomaly detection framework has not been published, which is part of our novelty claim. However, the physics principles are textbook (Glover, Sarma & Overbye, "Power Systems Analysis and Design"), and the soft-constraint approach follows directly from the PINN methodology established by Raissi et al. (2019).

**How to convince reviewers:** The ablation study (Section 5.4) directly tests whether physics losses improve detection and localization. If L_KCL and L_power improve localization accuracy or detection of specific event types, that is empirical evidence. Additionally, visualizing the KCL violation magnitude across nodes during a known event should show that the violation pattern localizes the fault — this becomes a figure in the paper.

**Lambda tuning:** Start with lambda_1 = lambda_2 = 0.1 (physics losses at 10% of prediction loss). Sweep [0.01, 0.05, 0.1, 0.5, 1.0] on the validation set. If optimal lambdas are near zero, the physics losses are not helping and should be reported honestly.

### 2.6 Total Parameter Count Estimate

The TCN with 4 blocks, d=64, k=3 contributes approximately 50K parameters (shared across all nodes). The GAT with 2 layers, 4 heads, d=64 adds roughly 35K. The edge MLP for edge attribute processing contributes about 5K. The prediction head mapping from d_model to F features adds less than 1K (shared across nodes). The total is approximately 90K parameters.

This is small. Training will be fast — the bottleneck is data loading, not computation. A single GPU (even a mid-range one) is sufficient.

---

## 3. Data Pipeline

### 3.1 Data Volume Strategy

The full dataset is ~230TB. We do not need it. The strategy is event-window extraction, which extracts focused time segments around known events plus matched normal periods.

**Scope:** 3,027 known disturbances (2020-2022) in the time-series window. For each, extract ±5 minutes (not ±10 minutes as in the original plan — see Section 3.5 for justification) from the affected terminals and their k-hop neighborhood.

**Practical extraction approach:**

For each disturbance event: (1) Get its SectionID from the disturbance log. (2) Map SectionID to affected substation(s) via the PMU metadata. (3) Get the 3-hop neighborhood substations from the topology graph. (4) Get all TermIDs for these substations. (5) Load the relevant CSV files for that day and extract the ±5 minute window around the signal-anchored event time (log timestamp minus 170 seconds). (6) Compute Tier 1 physics features immediately during extraction.

**Additionally, extract continuous "normal" segments:** For each of the 145 substations, extract 4 hours of clean continuous data per month (48 hours per substation total over the 2.7-year window). This provides the training data for learning normal behavior. Selection criteria: no log entries within ±2 hours, no STAT != 0 flags, no physics-threshold violations (see Section 3.4).

**Data volume after extraction:**

Event windows: 3,027 events × ~25 terminals per neighborhood × 10 min × 60 sec/min × 1 Hz × 13 features × 4 bytes/float = approximately 5.7 GB at 1Hz.

Normal segments: 145 substations × 48 hours × 3,600 sec/hr × 1 Hz × 13 features × 4 bytes = approximately 1.3 GB at 1Hz.

Total: approximately 7 GB. Fits comfortably in RAM.

### 3.2 Temporal Resolution

The primary resolution is 1 Hz (downsampled from 30 Hz by taking every 30th sample, or by computing 1-second statistics such as mean and max). This captures event onset, protection clearing results (breaker opened or not), reclose sequences, and current redistribution. It does NOT capture the fault transient itself (which lasts 50-100ms and requires 30Hz or higher). This is acceptable for event detection but insufficient for fault-type classification from transient waveforms.

**⚠️ DOWNSAMPLING METHOD MATTERS:** Simple decimation (take every 30th sample) can miss transient spikes that fall between samples. Better approach: for each 1-second window, compute both the mean and the max absolute deviation from the mean. Use the mean as the primary feature value and the max deviation as an auxiliary "within-second variability" feature. This captures transient activity even at 1Hz resolution. Test both approaches on 5 known fault events and compare detection sensitivity.

### 3.3 Node Granularity: Substation-Level

Aggregate terminals to substation-level nodes (N=145 rather than N=533). Multiple terminals at one substation are physically at the same bus — they share the same voltage and frequency. Aggregation rules:

For frequency features (F, DF): Average across terminals at the substation. These should be identical; averaging reduces noise.

For voltage features (VP_M normalized, phase imbalance, VP_M rate of change): Use the terminal with the highest voltage level. At multi-voltage substations (39 of 145), the EHV terminal is most representative of bulk system behavior.

For current features (IP_M normalized, IP_M rate of change): Sum across terminals. This directly implements KCL — total current into the substation.

For power features (P, Q): Sum across terminals. Total power injection/withdrawal at the substation.

For sequence component features (V2/V1, I2/I1): Use the terminal with the highest value (max across terminals). This captures the worst-case imbalance indicator.

**Exception for the parallel-line experiment:** The parallel lines between Woodward EHV and Tatonga (Sections 1620/1621) require terminal-level resolution. Handle this as a special case in the evaluation section, not in the main model.

### 3.4 Normal Window Cleaning

The 86% unlabeled anomaly rate means "normal" windows will likely contain unlabeled events. The cleaning strategy has three layers.

Layer 1 (physics-based hard filters, reject window if any trigger): VP_M drops more than 1% from the window mean, IP_M changes more than 20% from the window mean, |DF| exceeds 0.05 Hz/s at any point, STAT is not equal to 0 at any point.

Layer 2 (temporal exclusion): Reject any window within ±2 hours of any disturbance log entry (not just the offset-corrected time — use the raw log time ± 2 hours to account for timing uncertainty).

Layer 3 (iterative cleaning, applied after initial model training): Train an initial model on Layer 1+2 cleaned data. Run inference on all "normal" windows. Any window with anomaly score exceeding the 99th percentile is flagged as potentially contaminated. Remove flagged windows and retrain. One iteration of this process is sufficient — further iterations risk removing legitimate but unusual normal patterns (like peak-load periods).

**Expected contamination after Layer 1+2:** Some unlabeled events will survive the filters — particularly slow-developing events (voltage degradation, gradual overloading) that don't trigger the sharp-change thresholds. The Huber loss (Section 2.5) provides robustness against these residual contaminants.

### 3.5 Time Window Selection

The primary window is ±5 minutes around the event onset at 1Hz, yielding 600 timesteps per window. The model's input window (what it sees at once) should be shorter — 60 seconds (60 timesteps), matching the TCN receptive field. The model slides this 60-second window across the ±5 minute extraction window during both training and evaluation.

**Why ±5 minutes instead of the original ±10 minutes:** The EDA case study shows that transmission fault sequences (fault → protection → reclose → stable) typically complete within 1-2 minutes. A 5-minute buffer on each side captures the full sequence plus sufficient pre-event baseline and post-event recovery context. The extra 5 minutes in the original plan adds data volume without proportional benefit, and increases the risk of including a second unrelated event in the same window.

**Why a 60-second sliding window instead of loading the full 10-minute extraction:** The model needs to learn "what does the next second look like given the past 60 seconds?" This is a local prediction task. Providing 10 minutes of history at once would require a much larger TCN receptive field (more parameters, slower training) and dilute the model's attention across a longer context that is mostly steady-state.

**Sliding window stride:** During training, slide by 1 second (stride=1). This maximizes training samples but creates highly correlated adjacent samples. An alternative is stride=10 (10-second stride), which reduces training set size by 10× but ensures more diverse samples. Test both and compare convergence speed and final performance on validation.

**For events far from their log timestamp:** The sliding-window approach naturally handles this. The model doesn't need to know the event timestamp — it processes the entire extraction window and the anomaly score spike will occur whenever the actual event happens, regardless of the log timestamp. This is a strength of the prediction-based approach: it discovers event timing from the signal, not from the label.

### 3.6 Graph Construction

The graph is built from topology.py using the already-validated code from the EDA. Convert to PyTorch Geometric format.

```python
from topology import load_topology
from torch_geometric.utils import from_networkx

G_nx = load_topology(".")
# Remove isolated nodes (4 substations with SectionID=0 only)
G_nx = G_nx.subgraph([n for n in G_nx if G_nx.degree(n) > 0])
# Convert to PyG
data = from_networkx(G_nx)
# Add edge attributes: voltage_ratio, shared_section, hop_count
data.edge_attr = compute_edge_features(G_nx)
```

Result: 141 active nodes, ~380 directed edges (195 undirected × 2), 1 main component of 139 nodes plus a small 3-node component ({Fixico, Forest Hills, Maud Tap}) and a 2-node component ({Howe Int, Tarby}).

**⚠️ COMPONENT HANDLING:** The 5 nodes outside the main 139-node component have no path to the rest of the graph. The GAT cannot propagate information to/from them. Options: (a) drop them entirely (simplest, lose 5 nodes), (b) add virtual edges connecting them to their geographically nearest main-component neighbor (preserves nodes but introduces artificial connectivity), or (c) process them as independent nodes without graph context (they still get temporal features but no spatial aggregation). Recommend option (a) for the main experiments and option (c) as a sensitivity check.

### 3.7 Train/Validation/Test Split

Temporal split to prevent data leakage.

Train: 2020-01 to 2021-06 (18 months). Approximately 1,700 events in the log for this period. Used for learning normal behavior — train on normal windows only.

Validation: 2021-07 to 2021-12 (6 months). Approximately 550 events. Used for threshold calibration, hyperparameter selection, and early stopping.

Test: 2022-01 to 2022-08 (8 months). Approximately 777 events. Used for final evaluation. No model tuning on this split.

**The ice storm case study (2020-10-28) falls in the training period.** Use it for development, debugging, and illustrative visualization, but do NOT report it as a test result. This is a departure from the original plan, which noted this but didn't enforce it clearly.

**Seasonal considerations:** The train period covers two full seasons (winter 2020 → summer 2021). The validation period covers summer-to-winter 2021. The test period covers winter-to-summer 2022. This means the model trains on diverse seasonal patterns, but the test set's seasonal distribution differs from training. Monitor whether detection performance varies by season in the test set — if it does, report performance stratified by season.

---

## 4. Anomaly Scoring and Thresholding

### 4.1 Raw Anomaly Scores

At inference time, for each node v at time t:

Compute the raw prediction error per feature: err_v(t) = |x_hat_v(t+1) − x_v(t+1)|. Normalize robustly per-feature and per-node: a_v_f(t) = (err_v_f(t) − median_v_f) / (IQR_v_f + epsilon), where median and IQR are computed on the training set's normal predictions. Take the node-level anomaly score as the max across features: score_v(t) = max_f(a_v_f(t)). Take the system-level score as the max across nodes: score_sys(t) = max_v(score_v(t)).

### 4.2 Threshold Selection

The original plan proposed setting the threshold at the max score on a "clean" validation period. This is fragile — if any unlabeled event contaminates the clean period, the threshold is too high. Instead, use three complementary approaches.

**Approach 1: Extreme Value Theory (EVT).** Fit a Generalized Pareto Distribution (GPD) to the tail of the anomaly score distribution on training data using the Peaks Over Threshold (POT) method. This provides a principled threshold corresponding to a desired false alarm rate without knowing the true anomaly rate. Reference: Siffer et al. (2017), "Anomaly Detection in Streams with Extreme Value Theory." The EVT threshold gives a probability statement: "the probability of observing this score under normal conditions is < p." Set p = 0.001 (expect 1 false alarm per 1000 timesteps, which at 1Hz is ~1 per 17 minutes). This is conservative for operational use but reasonable for a research evaluation.

**Approach 2: Dynamic thresholding.** Compute a rolling mean and standard deviation of the anomaly score over a trailing 1-hour window. Flag anything exceeding mu + k×sigma. The parameter k replaces the absolute threshold and adapts to changing baseline conditions (load patterns, seasonal effects). Sweep k in [3, 4, 5, 6] on the validation set.

**Approach 3: Threshold-free evaluation.** Report precision-recall curves and ROC curves across all thresholds. The area under these curves (AUPRC, AUROC) is threshold-independent and more informative than any single-threshold metric. This is the primary metric for comparing models.

**Recommendation:** Report AUPRC as the primary comparison metric, EVT-derived threshold results as the principled single-threshold result, and dynamic thresholding as the operationally motivated result. All three tell different parts of the story.

### 4.3 Event-Level Aggregation

The raw anomaly score is per-timestep and per-node. For event-level evaluation, aggregate consecutive above-threshold timesteps into a single "alert." Two alerts separated by fewer than 30 seconds are merged into one (to handle intermittent threshold crossings during a single event). Each alert has a start time, end time, peak score, and location (the node with the highest score during the alert).

---

## 5. Evaluation Design

### 5.1 The Core Evaluation Problem

With 86% unlabeled anomalies and ~170s timestamp offset, standard precision/recall against the disturbance log is misleading. "False positives" are likely real events the log missed. "False negatives" may result from timestamp misalignment rather than detection failure. The evaluation strategy must account for this.

### 5.2 Evaluation Tier 1: Physics-Based Self-Consistency (No Labels Needed)

For each model alert, compute the actual physics violation at the alert time: voltage sag depth (VP_M drop from baseline), current spike ratio (IP_M / baseline), ROCOF magnitude (|DF|), sequence component ratio (V2/V1 if available), and power flow disruption (|delta_P| from baseline).

An alert is "physics-confirmed" if at least two of these indicators exceed their respective thresholds (VP_M drop > 0.5%, IP_M change > 10%, |DF| > 0.02 Hz/s). Report the fraction of model alerts that are physics-confirmed. A high fraction (>80%) indicates the model is detecting real electrical events, regardless of what the log says.

This metric has no dependency on labels. It validates that the model is detecting physically meaningful events, not statistical noise.

### 5.3 Evaluation Tier 2: Agreement with Disturbance Log (Primary Reported Metric)

Match model alerts to disturbance log entries using a ±5 minute window around the signal-anchored event time (log timestamp minus 170 seconds).

**Metrics to report:**

Log-agreement recall: Fraction of test-period log entries where the model raises an alert within ±5 minutes.

Explained-alert rate: Fraction of model alerts that correspond to a log entry within ±5 minutes.

Detection latency: For matched alerts, the time difference between the model's alert and the signal-anchored event onset. This should be near zero (not −170s like the log).

Localization accuracy at k hops: Fraction of detected events where the highest-scoring node is within k hops of the actual faulted section (report for k = 0, 1, 2, 3).

**Critical framing for the paper:** Do NOT present 1 − explained_alert_rate as "false positive rate." Instead, call it "unexplained alert rate" and devote a section to analyzing what these alerts actually are. The EDA establishes that the log misses 86% of events, so many unexplained alerts are real. Validate a random sample of 50 unexplained alerts manually by inspecting the raw signals at each alert time. Report what fraction are confirmed real events, measurement artifacts, or genuine false positives.

### 5.4 Evaluation Tier 3: Synthetic Fault Injection (Perfect Ground Truth)

Take confirmed-clean windows (those that pass all three cleaning layers from Section 3.4 and have low anomaly scores from the trained model). Inject synthetic faults with known parameters.

**Injection types:** Voltage sag: reduce VP_M by X% for Y seconds (vary X in [1, 2, 5, 10, 20]%, Y in [0.1, 1, 5] seconds). Current spike: multiply IP_M by K for Y seconds (vary K in [1.5, 2, 3, 5]). Frequency excursion: add a DF pulse of magnitude M Hz/s (vary M in [0.01, 0.05, 0.1, 0.5]). The injection is applied to a single node, and the surrounding nodes are left unmodified — this tests whether the model can detect a local anomaly from the prediction error at the injected node and, more importantly, whether it can detect a local anomaly at the neighboring nodes whose predictions should now fail because their neighbor's behavior changed.

This gives perfect ground truth (known injection time, location, and severity) and enables true precision/recall/F1 computation. Report a detection sensitivity curve: recall vs. injection severity.

### 5.5 Evaluation Tier 4: Unmonitored Section Detection (The Differentiator)

This is the experiment that justifies the GNN approach and separates this paper from non-graph baselines.

**Design: Node-masking experiment.** For each test event on a section with PMU coverage, mask the directly affected node (zero out its features during inference, or equivalently, remove it from the graph). Run the model using only neighboring nodes. Measure whether the model still detects the event.

Report as a curve: detection recall vs. minimum hop distance to the nearest unmasked monitored terminal. This directly simulates the 52.5% of events on unmonitored sections.

Expected results based on the EDA case study (Section 8.3.3, where all top unlabeled events were visible at all 11 terminals across 0-5 hops): At 0 hops (directly monitored), recall should be 85-95%. At 1 hop, 70-85%. At 2 hops, 50-70%. At 3 hops, 30-50%. Beyond 3 hops, detection is likely limited to severe system-wide events (generator trips that cause ROCOF spikes everywhere).

**Stratify by event severity:** Report the hop-distance curve separately for severe events (|DF| > 0.1 Hz/s or VP_M drop > 5%) and mild events (below those thresholds). Severe events should propagate farther.

### 5.6 Evaluation Tier 5: Feature and Architecture Ablations

**Feature ablation (quantifies physics-feature contribution):**

Experiment A uses raw positive-sequence signals only (VP_M, IP_M, F, DF — 4 features). Experiment B adds derived power features (P, Q — 6 features). Experiment C adds rate-of-change features (dVP_M/dt, dIP_M/dt — 8 features). Experiment D adds sequence components and impedance (V2/V1, I2/I1, Z — 11 features, only if Tier 2 validation passes). Experiment E uses the full physics set (all validated features). Experiment F uses full features but removes the physics losses (L_pred only, no L_KCL or L_power).

**Architecture ablation (quantifies graph contribution):**

Experiment G uses no graph — per-node independent TCN prediction (removes the GAT entirely). Experiment H uses GDN-style learned graph (replace known topology with learned adjacency). Experiment I uses fully connected graph (all N×N edges, no topology). Experiment J uses the known topology GAT (our full model). Experiment K uses the known topology with GCN instead of GAT (tests whether attention matters).

### 5.7 Evaluation Tier 6: Breaker Pattern and Event Lifecycle Analysis

This is an analysis tier, not a metric tier. It validates that the model captures physically meaningful event dynamics.

For 20 representative test events, plot the anomaly score trajectory over the full ±5 minute window alongside the raw signals (VP_M, IP_M, DF). Annotate the physical phases: pre-event (normal), fault inception (VP_M drop, IP_M spike), protection operation (breaker opens, IP_M drops to ~0), dead time (line de-energized), reclose attempt (if IP_M returns), and post-event (new steady state or lockout).

The EDA Section 4.4 documents breaker operation patterns: 2 operations = trip + successful reclose (most common, 3,054 events), 3 operations = trip + reclose + re-trip, 4+ operations = persistent fault. The Operations column in the disturbance log provides this for logged events. Verify that the anomaly score trajectory shape correlates with operation count: events with 2 operations should show a single spike followed by recovery; events with 4+ operations should show multiple spikes.

Also visualize the normal → event → resilience → stable trajectory described in your concern #9. Plot 3-4 examples showing how the anomaly score rises at event onset, oscillates during protection operations and reclose attempts, and decays during recovery. Note qualitative differences between fault types (if visible). This analysis sets up a future paper on event characterization without overloading this paper's scope.

---

## 6. Baselines

### 6.1 Required Baselines

**Baseline 1: Physics-threshold detector (industry standard).** Alert when DF > 0.1 Hz/s OR VP_M drop > 5% OR IP_M spike > 3× baseline. This is the bar that ML must clear. If the GNN doesn't beat this convincingly on at least detection recall or localization accuracy, the paper's value proposition is weak.

**Baseline 2: Per-node LSTM autoencoder (unsupervised, no graph).** Standard reconstruction-based anomaly detection. Trains an LSTM encoder-decoder per node to reconstruct the input window. Anomaly score = reconstruction error. This isolates the value of the graph structure — if the GNN doesn't outperform per-node autoencoders, the graph contribution is marginal.

**Baseline 3: GDN (Deng & Hooi, 2021 — GNN, learned graph).** The most-cited GNN anomaly detection method. Learns the graph from data via embedding similarity, then uses graph attention for prediction. This directly tests the known-topology hypothesis: does using the real grid topology beat learning the graph from correlation?

**Baseline 4: Anomaly Transformer (Xu et al., 2022 — Transformer, no graph).** A strong general-purpose time-series anomaly detection method. Uses an "association discrepancy" mechanism. This represents the best non-graph deep learning approach.

### 6.2 Optional But Valuable Baselines

**GDN with known topology (ablation).** GDN's architecture but with our fixed graph instead of a learned one. This isolates whether the performance difference between our model and GDN comes from the graph (known vs. learned) or the architecture (TCN+GAT vs. GDN's architecture).

**PCA on spatially concatenated features (linear, no graph).** Concatenate all nodes' features into one vector and apply PCA. Detect anomalies as deviations from the top principal components. This is surprisingly strong in some sensor-network settings and serves as a sanity check — if PCA matches the GNN, the graph structure and deep learning are not adding value.

---

## 7. Handling the Class Imbalance Concern

You raised this as concern #2. In a prediction-based anomaly detection setup, class imbalance manifests differently than in supervised classification. There is no "anomaly class" in training — the model trains on normal data only and detects anomalies as prediction failures. The imbalance-related risks are:

**Risk 1: Training set contamination.** Normal windows contaminated with unlabeled anomalies bias the model toward tolerating anomalous patterns. Mitigated by the three-layer cleaning strategy (Section 3.4) and Huber loss (Section 2.5).

**Risk 2: Threshold sensitivity.** Because anomalies are rare, the anomaly score distribution is heavily right-skewed. A small change in threshold dramatically changes the number of alerts. Mitigated by using EVT-based thresholding and reporting threshold-free metrics (AUPRC, AUROC) as primary comparisons.

**Risk 3: Evaluation metric inflation.** With rare events, accuracy is useless (a model that never alerts achieves >99% accuracy). Mitigated by using event-level recall and precision rather than sample-level metrics, and by the multi-tier evaluation framework that doesn't depend on a single metric.

**Risk 4: Under-representation of rare event types.** Some fault types (e.g., oscillation events with only 22 logged instances, generator trips) may be too rare for the model to generalize to them. Mitigated by the prediction-based approach — the model doesn't need to have seen an event type to detect it. Any deviation from predicted normal behavior registers as an anomaly, regardless of the deviation type. The synthetic injection experiment (Tier 3) specifically tests detection of event types not seen in training.

---

## 8. Graph Size Considerations

You raised this as concern #6. The key insight is that different event types have different spatial footprints, so the "right" graph size depends on what you're trying to detect.

**For training:** Use the full graph (141 nodes). This is small enough to fit trivially in memory (the GAT operates on 141 × 64-dimensional embeddings, which is ~36KB). Training on the full graph lets attention weights learn the complete spatial dependency structure.

**For inference and anomaly scoring:** Compute scores at three spatial scales.

Local score: anomaly score at each individual node. Captures nearby faults that primarily affect the local terminal.

Regional score: maximum anomaly score within a k-hop neighborhood (k=2). Captures events that affect a substation cluster but not the whole grid.

System score: maximum anomaly score across all nodes. Captures grid-wide events (generator trips, frequency excursions).

Report detection results at each scale. Local scoring should detect more events but with lower precision (more false positives from local measurement noise). System scoring should have higher precision but lower recall (misses localized events that don't propagate). Regional scoring should offer the best tradeoff.

**For the node-masking experiment:** The hop distance is the experimental variable, not a design choice. You sweep from 1 to 5 hops and report how detection degrades.

**Computational note:** A 141-node graph with 380 edges is trivially small for any GNN library. Even with PyTorch Geometric's message-passing, a forward pass through the 2-layer GAT takes microseconds. The bottleneck is the TCN processing 141 × 60 × 13 tensors per batch, which is still fast. Do not optimize graph size — it is not the bottleneck.

---

## 9. Clustering and Semi-Supervised Evaluation (Concern #10)

You asked whether to use unsupervised clustering followed by selective labeling. This is a viable supplementary analysis but should not be the main contribution of Paper 1. Here is the recommended scope.

**What to include in Paper 1 (supplementary analysis):**

After training the PI-STGNN, extract the learned embeddings (z_v vectors from the GAT output) for all detected events in the test set. Apply HDBSCAN clustering to these embeddings (HDBSCAN is preferred over K-means because it doesn't require specifying the number of clusters and handles noise/outliers). Visualize the clusters using t-SNE or UMAP. Check qualitatively whether clusters correspond to known event types: do all generator trips cluster together? Do weather-related faults separate from equipment failures?

Report this as one subsection in the Results: "The unsupervised embeddings cluster into K groups, of which M are qualitatively interpretable as [event type categories]." Include a 2D visualization with color-coded labels (for the fraction of events that have labels). This demonstrates that the model learns physically meaningful representations, which strengthens the paper's contribution without overloading its scope.

**What to defer to a future paper:**

Full semi-supervised classification (labeling exemplars in each cluster and training a classifier) is a separate contribution. Systematic label correction using the clustering structure is the scope of the label-engineering paper. Quantitative evaluation of cluster purity against fault-type labels requires more reliable labels than currently available.

---

## 10. Data Quality and Preprocessing

### 10.1 Missing Data Handling

The EDA reports 64,655 gaps in the time-series data with a median gap duration of 10ms. At 1Hz resolution, gaps shorter than 1 second are invisible (the 1-second average fills them in). Gaps longer than 1 second appear as NaN values.

**Handling strategy:**

Gaps shorter than 5 seconds: Forward-fill (use the last valid value). This is safe because power system quantities change slowly under normal conditions, and 5-second gaps are shorter than any event we aim to detect.

Gaps between 5 seconds and 60 seconds: Linear interpolation for magnitude features (VP_M, IP_M). Set angle-derived features (P, Q, Z) to NaN and use a missing-data indicator feature (an additional binary feature that is 1 when data is interpolated and 0 otherwise). The model can learn to reduce prediction confidence during gaps.

Gaps longer than 60 seconds: Reject the entire window. A 60-second gap within a 600-second extraction window means too much context is missing for reliable prediction. Flag the event as having insufficient data and exclude from evaluation (but count it in reporting: "N events excluded due to data gaps").

**⚠️ QUANTIFY THIS BEFORE PROCEEDING:** Count how many of the 3,027 event windows have gaps >60 seconds. If this number is large (>10%), investigate whether the gaps correlate with event type (do PMUs drop out during severe faults? If so, the gaps themselves are informative and should be modeled, not excluded).

### 10.2 STAT Flag Handling

The STAT column (PMU status word) indicates data quality. STAT = 0 means normal. Non-zero values indicate various data quality issues (communication errors, unlocked GPS, calibration issues).

**Strategy:** During training, exclude any timestep where STAT ≠ 0. During inference, STAT ≠ 0 could itself be an anomaly indicator — PMUs sometimes report quality issues during grid disturbances because the transient conditions stress the measurement algorithms. Include a binary "STAT_abnormal" feature (1 if STAT ≠ 0, 0 otherwise) rather than excluding these timesteps during inference.

### 10.3 CT/PT Saturation

Current transformers (CTs) saturate during very high fault currents, producing distorted waveforms. At 1Hz resolution, saturation appears as IP_M values that are lower than physically expected for a close-in fault (the CT cannot measure the full current). This is a known limitation of PMU data during severe faults. It does not prevent detection (the model still sees a large anomaly) but may affect severity estimation.

No mitigation is needed for Paper 1 — detection still works. Note this limitation in the paper.

---

## 11. Reproducibility and Data Release

The paper claims "the largest real PMU dataset in the published literature." If the raw data cannot be released (likely due to CEII restrictions on transmission-level PMU data), maximize reproducibility through the following.

Release the graph topology in anonymized form (rename substations, remove lat/lon, preserve connectivity). This lets others replicate the GNN architecture experiments on their own data with a comparable graph structure.

Release all code: physics feature extraction, topology construction, PI-STGNN model, training pipeline, evaluation metrics, and baseline implementations. Use a permissive license (MIT or Apache 2.0).

Provide detailed dataset statistics in the paper's supplementary material: node count, edge count, degree distribution, feature distributions (mean, std, min, max per feature), event count per split, event-type distribution (from the log), and temporal distribution of events.

If feasible, release a small anonymized subset (e.g., 10 substations, 1 month of data, 50 events with time-shifted timestamps) that others can use for code validation, even if it's too small for meaningful results.

---

## 12. Risk Matrix and Feasibility Assessment

### 12.1 Technical Risks

**Risk: Angle data quality prevents P, Q, Z computation (probability 25%, impact high).** If the VP_A and IP_A validation (Section 2.2) reveals inconsistent angle conventions, the Tier 2 features and both physics losses (L_KCL and L_power depend on P and Q indirectly through current direction) may be unusable. Mitigation: the model is viable with Tier 1 features only (6-7 features). The physics losses become weaker without directional power flow, but the core prediction-based detection still works. The paper's contribution narrows from "physics-informed GNN" to "GNN with physics-derived features," which is still publishable but less distinctive.

**Risk: Known topology doesn't beat learned graph (probability 15%, impact high).** If GDN's learned graph matches our performance, the central claim weakens. Mitigation: pivot to "known topology achieves comparable performance with zero graph-learning cost and full interpretability." The interpretability advantage (attention weights on physical edges have operational meaning) is still valuable. Also, the known topology requires no training data for graph construction — it works on day one, whereas learned graphs need a warmup period.

**Risk: Detection recall too low on test set (probability 20%, impact medium).** The model may miss many events. Mitigation: distinguish between events the model misses and events that are truly undetectable at 1Hz resolution. Some events (e.g., brief breaker operations with successful reclose in <0.5 seconds) may leave no signature at 1Hz. Report detection recall stratified by event severity (using VP_M drop depth and DF magnitude as severity proxies).

**Risk: Unmonitored section detection drops sharply beyond 1 hop (probability 35%, impact medium).** The node-masking experiment may show poor results at 2+ hops. Mitigation: report honestly. Stratify by event severity — severe events propagate farther. Even showing "events are detectable at 1 hop with 75% recall" is a useful quantitative finding for PMU placement planning.

**Risk: Data extraction pipeline is slow (probability 20%, impact medium-low).** Processing 230TB to extract event windows could take weeks if I/O is limited. Mitigation: the extraction is embarrassingly parallel — each event window can be extracted independently. Parallelize across events, not terminals. Pre-compute an extraction manifest (list of files needed per event) before starting I/O.

**Risk: L_KCL validation fails — current direction conventions inconsistent (probability 30%, impact medium).** If current sign conventions are inconsistent across terminals, KCL cannot be enforced. Mitigation: if KCL fails validation, drop L_KCL and report the model with L_pred + L_power only. If both physics losses fail validation, report the model with L_pred only and discuss the physics loss contribution as a negative result ("physics constraints require consistent measurement conventions that operational datasets may not provide").

### 12.2 Feasibility Verdicts

Data access: FEASIBLE. Full dataset is available. Event extraction is the main effort, estimated at 1-2 weeks of compute time with parallelization.

Compute: FEASIBLE. Approximately 90K parameters on approximately 7GB of data. A single GPU (even a T4 or equivalent) is sufficient. Training should complete in hours, not days.

Implementation: FEASIBLE. PyTorch Geometric provides GAT and graph utilities. TCN is standard 1D convolution. Physics features are NumPy operations. Topology code already exists and is validated.

Novelty: DEFENSIBLE. No published paper combines all three elements (known topology GNN + physics-informed features + real PMU data at transmission scale). This has been verified against IEEE Transactions on Power Systems, IEEE Transactions on Smart Grid, and the proceedings of IEEE PES General Meeting, PSCC, and PowerTech through 2024.

Evaluation: CHALLENGING. The multi-tier evaluation framework is necessary but labor-intensive. The manual validation of 50 unexplained alerts (Tier 2) requires domain expertise and access to the raw data viewer. Budget 2-3 weeks for this step alone.

Timeline: ACHIEVABLE in 10-14 months with focused execution. The critical path is the data pipeline. If event extraction is parallelized and completes in weeks 1-3, the remaining phases can proceed smoothly.

---

## 13. Implementation Timeline

### Phase 1: Data Foundation and Validation (Months 1-3)

Weeks 1-2: Build the event extraction pipeline. Parallel CSV reader targeting ±5 minute windows around signal-anchored timestamps. Compute Tier 1 physics features during extraction. Output as HDF5 partitioned by event. Deliverable: extract_event_windows.py producing events_1hz.h5.

Weeks 3-4: Extract all 3,027 event windows and 145×48=6,960 normal windows at 1Hz. Run Tier 1 feature validation checks (angle consistency, VP_M normalization, IP_M baseline stability) on 10 terminals spanning all three voltage levels. Document results. Deliverable: validated feature dataset and a validation report.

**⚠️ DECISION GATE 1 (end of week 4):** Based on validation results, decide: (a) proceed with all 13 features if angles are consistent, (b) proceed with Tier 1 only (6-7 features) if angles are inconsistent, or (c) investigate angle issues further if results are ambiguous. This decision affects the feature ablation study design and the physics loss formulation. Do not proceed to model development until this is resolved.

Weeks 5-6: Build PyTorch Geometric data loaders. Substation-level aggregation. Edge feature computation. Train/val/test split. Normal-window cleaning (Layers 1 and 2). Deliverable: PMUGraphDataset class with clean data splits.

Weeks 7-8: Validate the pipeline end-to-end on the ice storm case study. Reproduce the EDA's key findings programmatically: confirm that all 11 terminals show signal anomalies during logged events, confirm that unlabeled events are visible in the physics features, confirm that current redistribution is captured by IP_M features. Deliverable: case study validation notebook confirming features match known event signatures.

Weeks 9-10: If proceeding with physics losses, validate L_KCL and L_power. For L_KCL, compute the sum of signed currents at 5 hub substations during steady state and verify it is near zero. For L_power, identify SectionIDs with terminals at both ends and verify power balance. Document results.

**⚠️ DECISION GATE 2 (end of week 10):** Based on KCL/power validation: (a) include both physics losses if both validate, (b) include only the one that validates if one fails, or (c) proceed without physics losses if both fail. This decision affects the paper's "physics-informed" framing.

Weeks 11-12: Implement baselines: physics threshold detector and per-node LSTM autoencoder. Run on validation set to establish baseline performance. Deliverable: baseline results table.

### Phase 2: Model Development (Months 3-6)

Weeks 13-14: Implement the TCN temporal encoder with per-node prediction (no graph yet). Verify it beats the LSTM autoencoder on the validation set. If it doesn't, debug and investigate — the TCN should match or exceed the LSTM due to parallelism advantages.

Weeks 15-16: Add the GAT layer with known topology. Train end-to-end. This is PI-STGNN v1 (prediction loss only, no physics losses yet).

Weeks 17-18: Add physics losses (L_KCL and/or L_power, depending on Decision Gate 2). Sweep lambda values on validation set. This is PI-STGNN v2.

Weeks 19-20: Implement anomaly scoring (raw scores, IQR normalization, EVT threshold, dynamic threshold). Verify detection on validation events.

Weeks 21-22: Hyperparameter search on validation set. Key hyperparameters: d_model (32, 64, 128), number of GAT layers (1, 2, 3), number of attention heads (2, 4, 8), input window length (30, 60, 120 timesteps), learning rate (1e-4 to 1e-2), and sliding window stride (1, 5, 10).

Weeks 23-24: Implement GDN and Anomaly Transformer baselines. Run on validation set. Deliverable: all models trained and validated.

### Phase 3: Evaluation and Experiments (Months 6-9)

Weeks 25-26: Run all models on the test set. Compute Tier 1 (physics consistency) and Tier 2 (log agreement) metrics. Generate main results tables.

Weeks 27-28: Node-masking experiment (Tier 4). Run at hop distances 0-5. Stratify by event severity. Generate detection-vs-distance curves.

Weeks 29-30: Feature ablation (Tier 5, experiments A-F). Architecture ablation (experiments G-K). Generate ablation tables.

Weeks 31-32: Synthetic fault injection experiment (Tier 3). Generate detection sensitivity curves.

Weeks 33-34: Manual validation of 50 unexplained alerts from Tier 2. Inspect raw signals, classify each as confirmed event, measurement artifact, or genuine false positive.

Weeks 35-36: Run iterative cleaning (Layer 3 from Section 3.4) and retrain. Compare performance before and after iterative cleaning.

Weeks 37-38: Case study visualization — attention maps during ice storm events, anomaly score trajectories, current redistribution patterns. Clustering analysis (HDBSCAN on learned embeddings, t-SNE visualization).

### Phase 4: Writing and Submission (Months 9-12)

Weeks 39-42: Draft the paper in IEEE two-column format, approximately 11 pages.

Weeks 43-44: Internal review and revisions.

Weeks 45-46: Prepare supplementary materials: full ablation tables, additional case studies, code documentation, anonymized topology for reproducibility.

Weeks 47-48: Submit to IEEE Transactions on Power Systems or IEEE Transactions on Smart Grid.

---

## 14. Expected Paper Structure

Section I — Introduction (1.5 pages): Problem statement emphasizing the three challenges (86% unlabeled, 170s timestamp offset, 52.5% unmonitored). Motivation for physics-informed GNN with known topology. Three contribution bullets.

Section II — Related Work (1.5 pages): PMU-based event detection (traditional threshold approaches, recent ML approaches). GNN-based anomaly detection in sensor networks (GDN, GANF, etc. — noting they use learned graphs and simulated data). Physics-informed ML for power systems (PINNs for power flow, state estimation, dynamic simulation).

Section III — Dataset and Problem Formulation (1.5 pages): SPP grid description, EDA highlights (data scale, label quality issues, coverage gaps), formal problem statement. This section establishes the dataset's uniqueness and the challenges that motivate the approach.

Section IV — Proposed Method (2.5 pages): Architecture (four components), physics features (with validation discussion), physics-informed loss, anomaly scoring with EVT thresholding.

Section V — Experimental Setup (1.0 pages): Data pipeline, splits, baselines, evaluation metrics (all six tiers, concisely described).

Section VI — Results and Discussion (2.5 pages): Main results table, ablation highlights, node-masking experiment (the key figure), case study visualization, clustering analysis (one subsection), unexplained alert analysis.

Section VII — Conclusion (0.5 pages): Summary, limitations (explicitly: 1Hz resolution misses fast transients; physics losses require measurement consistency; topology is static), future work (label engineering, streaming deployment, dynamic topology).

### 14.1 Three Novelty Claims

Claim 1: First GNN-based anomaly detection on real PMU data with known grid topology at transmission scale (141 substations, 533 terminals, 2.7 years). All prior GNN work uses simulated data (IEEE standard test cases with at most 123 buses) or learned graphs on non-power-system data.

Claim 2: Physics-informed feature engineering combined with physics-constrained loss, encoding domain knowledge as both input representation and training objective. Prior work uses physics for features or loss, not both in a graph-prediction framework.

Claim 3: First quantified demonstration that events on unmonitored grid sections are detectable via graph propagation, validated by the node-masking experiment on real data. This has direct implications for PMU placement optimization.

---

## 15. Reviewer Anticipation

**Q: "How do you handle the label noise and timestamp misalignment?"**
A: We use signal-based event anchoring (ROCOF threshold crossing) rather than log timestamps. We train on normal data only, so label noise in event labels does not affect training. We evaluate with ±5-minute matching windows to accommodate timing uncertainty and report six complementary evaluation tiers, including physics-based validation that requires no labels at all.

**Q: "Why not use the full 230TB?"**
A: Event-window extraction produces equivalent training signal with less than 0.01% of the raw data volume. We validate that our normal windows are representative of steady-state behavior through physics-based filters and iterative cleaning. Continuous processing would require a streaming architecture, which is a deployment contribution, not a detection research contribution.

**Q: "Your graph is static, but the grid topology changes."**
A: The graph represents designed connectivity. Real-time topology changes (line trips, switch operations) are exactly what we detect — they appear as prediction errors because the model expects current/power to flow on a line that is now open. Incorporating real-time topology updates requires SCADA integration, noted as future work.

**Q: "Why GAT instead of GCN?"**
A: GAT's learned attention weights provide interpretability. During an event, the attention pattern reveals which neighboring lines contributed most to the anomaly prediction. We include a GCN ablation (Experiment K in Section 5.6) to quantify whether attention provides detection benefit beyond interpretability.

**Q: "The physics features are just feature engineering."**
A: The features individually are not novel — sequence components and ROCOF are textbook. The contribution is threefold: (a) systematic integration as GNN node inputs in a graph-prediction framework, (b) combination with physics-constrained losses, and (c) comprehensive ablation on real operational data quantifying each feature's contribution to detection and localization.

**Q: "Comparison with FOA 1861 dataset?"**
A: FOA 1861 data is anonymized with no topology and no three-phase measurements, making GNN and physics-feature approaches impossible. We evaluate non-graph baselines that could run on FOA 1861 (per-node LSTM-AE, Anomaly Transformer) and show the graph-based approach outperforms them on our data.

**Q: "Why unsupervised? Wouldn't supervised learning with your 3,027 labels be better?"**
A: The labels are too unreliable for supervised training. 86% of detectable events are unlabeled (training would learn to ignore them), timestamps have 170s error (window alignment is noisy), and 52.5% of events occur on unmonitored sections (no time-series training data). The unsupervised prediction-based approach avoids all these issues. We use labels only for evaluation, with explicit handling of their limitations.

---

## 16. Checklist of Items Requiring Testing or Validation Before Committing

This section consolidates all validation checkpoints mentioned throughout the plan.

**V1 — Angle reference consistency (blocking, week 4):** Compute P = VP_M × IP_M × cos(VP_A − IP_A) for 10 terminals during known heavy-load periods. Verify P is positive and in the expected MW range. If it fails, fall back to Tier 1 features only and drop P, Q, Z-based features and losses.

**V2 — VP_M nominal lookup (blocking, week 4):** Verify VP_M / VP_nominal produces per-unit values near 1.0 for all voltage levels. If the Voltage column in the metadata is in inconsistent units or has errors, the normalization is wrong.

**V3 — IP_M baseline stability (non-blocking, week 4):** Verify 1-hour rolling mean of IP_M is smooth on clean days. If not, adjust baseline window or use median.

**V4 — V2/V1 during known faults (non-blocking, week 6):** If proceeding with Tier 2 features, compute V2/V1 during 5 known single-line-to-ground faults. Should spike above 0.05. If it doesn't, discard sequence component features.

**V5 — KCL validation at hub substations (blocking for L_KCL, week 10):** Sum of signed currents at Woodward EHV and 4 other hubs during steady state should be near zero. If not, drop L_KCL.

**V6 — Power balance validation on dual-terminal sections (blocking for L_power, week 10):** Identify SectionIDs with PMU terminals at both ends. Verify P_u + P_v is near zero on those sections. Count how many such sections exist — if fewer than 20, L_power may lack statistical power.

**V7 — Data gap quantification (non-blocking, week 3):** Count event windows with gaps exceeding 60 seconds. If more than 10%, investigate whether gaps correlate with event severity (PMU dropout during severe faults).

**V8 — Downsampling method comparison (non-blocking, week 5):** Compare simple decimation vs. mean+max-deviation at 1Hz on 5 known fault events. Choose the method that preserves more transient information.

**V9 — Sliding window stride comparison (non-blocking, week 14):** Compare stride=1 vs. stride=10 on training convergence and validation performance. Choose the more efficient option.

**V10 — Normal-window contamination rate (informational, week 8):** After Layer 1+2 cleaning, run the case-study anomaly detector (VP_M change > 80V in 5-second windows) on 100 random "normal" windows. Report the contamination rate. If above 5%, consider more aggressive cleaning thresholds.

---

## 17. What Could Make This Paper Weak (Honest Assessment)

**Weakness 1:** If the model barely beats physics thresholds on standard events. Simple rules (DF > 0.1, VP_M drop > 5%) are powerful for obvious events. The model's value must come from detecting subtle events, providing spatial localization, and handling the unmonitored-section case. If it only matches thresholds on overall detection recall, the paper must lean heavily on localization and the node-masking experiment.

**Weakness 2:** If the graph structure provides marginal improvement. The per-node TCN (no graph) might capture most of the detection performance, with the GAT adding only small gains. This would undermine the paper's central premise. To mitigate: the node-masking experiment is designed to show a capability that per-node models fundamentally cannot have (detecting events at unmeasured locations).

**Weakness 3:** If physics features and losses both fail validation (V1 and V5/V6 all fail). The paper would need to drop the "physics-informed" framing and become "Spatial-Temporal GNN for Disturbance Detection." This is still publishable (the real-data angle and node-masking experiment remain novel) but less distinctive.

**Weakness 4:** If reviewers challenge the "unsupervised" framing. Training on normal data is unsupervised, but threshold selection and evaluation use labels. Be precise: "unsupervised training with semi-supervised threshold calibration." The EVT threshold is fully unsupervised (no labels needed), which strengthens this defense.

**Weakness 5:** The 1Hz resolution prevents fault-type classification from transient waveforms. The paper cannot compete with traditional protection-system approaches on sub-cycle fault analysis. Frame this as a scope limitation, not a weakness: the paper targets event detection and localization at the seconds-to-minutes timescale, not sub-cycle transient analysis.
