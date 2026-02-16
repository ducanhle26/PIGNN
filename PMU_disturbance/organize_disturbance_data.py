"""
Organize PMU Time Series Data by SectionID
===========================================
For each SectionID with disturbances on 2020-10-28:
1. Create folder sectionID_xxxx/
2. Generate 3 visualization figures: 1-hop.png, 2-hop.png, 3-hop.png
3. List terminals at each hop level
4. Create manifest of CSV files to gather

Usage:
    python organize_disturbance_data.py
"""

import os
import json
import pandas as pd
import networkx as nx
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from pathlib import Path
from collections import defaultdict

from topology import load_topology, get_section_info, get_neighbors, get_terminals_in_radius

# Configuration
EXCEL_PATH = 'AI SUSTEIN PMU Data Supplement.xlsx'
TARGET_DATE = '2020-10-28'
OUTPUT_BASE = 'disturbance_sections'
TIMESERIES_DIR = Path('PMU_timeseries')

# Load data
print("=" * 80)
print(f"ORGANIZING PMU DATA BY SECTIONID — {TARGET_DATE}")
print("=" * 80)

# Load topology
print("\n1. Loading topology graph...")
G = load_topology(".")
print(f"   Loaded: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges")

# Load disturbances
print("\n2. Loading disturbance log...")
disturbances = pd.read_excel(EXCEL_PATH, sheet_name='Disturbances')
disturbances['Timestamp'] = pd.to_datetime(disturbances['Timestamp'])
dist_oct28 = disturbances[disturbances['Timestamp'].dt.date == pd.to_datetime(TARGET_DATE).date()]
print(f"   Found {len(dist_oct28)} disturbances on {TARGET_DATE}")
print(f"   Unique SectionIDs: {dist_oct28['SectionID'].nunique()}")

# Check available time series files
print("\n3. Checking available time series files...")
available_csvs = list(TIMESERIES_DIR.glob(f'* {TARGET_DATE}.csv'))
available_term_ids = {int(f.name.split()[0]) for f in available_csvs}
print(f"   Found {len(available_csvs)} CSV files")
print(f"   Terminal IDs: {sorted(available_term_ids)}")

# Create output directory
os.makedirs(OUTPUT_BASE, exist_ok=True)
print(f"\n4. Creating section folders in {OUTPUT_BASE}/...")


def plot_section_subgraph(G, section_id, section_info, n_hops, output_path, available_terms):
    """
    Plot subgraph for a section at n_hops distance.

    Args:
        G: NetworkX MultiDiGraph
        section_id: SectionID
        section_info: Section metadata from topology
        n_hops: Number of hops to expand
        output_path: Where to save figure
        available_terms: Set of terminal IDs with CSV files
    """
    # Get substations for this section
    section_subs = section_info.get('substations', [])
    if not section_subs:
        print(f"      Warning: No substations found for Section {section_id}")
        return None, []

    # Get all terminals in n-hop radius from section substations
    all_terminals = set()
    subgraph_nodes = set(section_subs)

    for sub in section_subs:
        if sub in G:
            # Get neighbors
            neighbors = get_neighbors(G, sub, n_hops=n_hops)
            subgraph_nodes.update(neighbors)

            # Get all terminals in radius
            radius_terms = get_terminals_in_radius(G, sub, n_hops=n_hops)
            all_terminals.update(radius_terms)

    if not subgraph_nodes:
        return None, []

    # Create subgraph
    SG = G.subgraph(subgraph_nodes).copy()

    # Get positions (lat/lon)
    pos = {}
    for node in SG.nodes():
        if 'lon' in G.nodes[node] and 'lat' in G.nodes[node]:
            pos[node] = (G.nodes[node]['lon'], G.nodes[node]['lat'])

    if not pos:
        pos = nx.spring_layout(SG.to_undirected(), seed=42, k=2, iterations=50)

    # Categorize nodes by hop distance and section membership
    node_colors = []
    node_sizes = []
    for node in SG.nodes():
        if node in section_subs:
            # Disturbance location (section substation)
            node_colors.append('#e74c3c')  # Red
            node_sizes.append(900)
        else:
            # Calculate minimum hop distance from section substations
            min_hops = min(
                nx.shortest_path_length(G.to_undirected(), source=node, target=sec_sub)
                if nx.has_path(G.to_undirected(), node, sec_sub) else float('inf')
                for sec_sub in section_subs if sec_sub in G
            )
            if min_hops == 1:
                node_colors.append('#3498db')  # Blue for 1-hop
                node_sizes.append(600)
            elif min_hops == 2:
                node_colors.append('#2ecc71')  # Green for 2-hop
                node_sizes.append(400)
            else:
                node_colors.append('#95a5a6')  # Gray for 3+ hop
                node_sizes.append(300)

    # Create figure
    fig, ax = plt.subplots(figsize=(16, 12))

    # Draw edges (convert to simple undirected for visualization)
    SG_simple = nx.Graph()
    SG_simple.add_nodes_from(SG.nodes())
    for u, v in SG.edges():
        if not SG_simple.has_edge(u, v):
            SG_simple.add_edge(u, v)

    nx.draw_networkx_edges(
        SG_simple, pos,
        edge_color='#bdc3c7',
        width=1.5,
        alpha=0.6,
        ax=ax
    )

    # Draw nodes
    nx.draw_networkx_nodes(
        SG, pos,
        node_color=node_colors,
        node_size=node_sizes,
        alpha=0.9,
        edgecolors='black',
        linewidths=2,
        ax=ax
    )

    # Draw labels
    if len(SG.nodes()) > 30:
        # Only label section nodes and 1-hop neighbors
        label_nodes = set(section_subs)
        for sub in section_subs:
            if sub in G:
                label_nodes.update(get_neighbors(G, sub, n_hops=1))
        labels = {node: node for node in SG.nodes() if node in label_nodes}
    else:
        labels = {node: node for node in SG.nodes()}

    nx.draw_networkx_labels(
        SG, pos,
        labels=labels,
        font_size=9,
        font_weight='bold',
        font_color='black',
        ax=ax
    )

    # Title
    section_substations_str = ", ".join(section_subs)
    ax.set_title(
        f'Section {section_id}: {n_hops}-Hop Subgraph — {TARGET_DATE}\n'
        f'Disturbance Location: {section_substations_str}\n'
        f'{len(SG.nodes())} substations, {len(list(all_terminals))} terminals '
        f'({len([t for t in all_terminals if t in available_terms])} CSVs available)',
        fontsize=13, fontweight='bold', pad=20
    )

    # Legend
    from matplotlib.patches import Patch
    legend_elements = [
        Patch(facecolor='#e74c3c', edgecolor='black', label=f'Disturbance Section ({len(section_subs)} substations)'),
        Patch(facecolor='#3498db', edgecolor='black', label='1-Hop Neighbors'),
        Patch(facecolor='#2ecc71', edgecolor='black', label='2-Hop Neighbors'),
        Patch(facecolor='#95a5a6', edgecolor='black', label='3+ Hop Neighbors')
    ]
    ax.legend(handles=legend_elements, loc='upper left', fontsize=10, framealpha=0.9)

    ax.axis('off')
    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches='tight')
    plt.close()

    return SG, sorted(all_terminals)


# Process each unique SectionID
section_ids = sorted(dist_oct28['SectionID'].dropna().unique())
print(f"\nProcessing {len(section_ids)} unique SectionIDs...")

summary_data = []

for section_id in section_ids:
    section_id = int(section_id)

    # Get section info
    section_info = get_section_info(G, section_id)
    if not section_info:
        print(f"\n  Section {section_id}: No topology info found, skipping")
        continue

    # Create section folder
    section_dir = os.path.join(OUTPUT_BASE, f'sectionID_{section_id}')
    os.makedirs(section_dir, exist_ok=True)

    print(f"\n  Section {section_id}:")
    print(f"    Substations: {section_info.get('substations', [])}")
    print(f"    Terminals: {section_info.get('terminal_ids', [])}")

    # Get disturbances for this section
    section_disturbances = dist_oct28[dist_oct28['SectionID'] == section_id]

    # Generate 1-hop, 2-hop, 3-hop visualizations
    terminals_by_hop = {}

    for n_hops in [1, 2, 3]:
        output_path = os.path.join(section_dir, f'{n_hops}hop.png')

        SG, terminals = plot_section_subgraph(
            G, section_id, section_info,
            n_hops=n_hops,
            output_path=output_path,
            available_terms=available_term_ids
        )

        if SG:
            terminals_by_hop[n_hops] = terminals
            available = [t for t in terminals if t in available_term_ids]
            missing = [t for t in terminals if t not in available_term_ids]

            print(f"      {n_hops}-hop: {len(SG.nodes())} nodes, {len(terminals)} terminals "
                  f"({len(available)} available, {len(missing)} missing)")

    # Save terminal manifest
    manifest = {
        'section_id': section_id,
        'date': TARGET_DATE,
        'substations': section_info.get('substations', []),
        'section_terminals': section_info.get('terminal_ids', []),
        'disturbances_count': len(section_disturbances),
        'terminals_by_hop': {
            f'{n}hop': {
                'terminals': terminals_by_hop.get(n, []),
                'count': len(terminals_by_hop.get(n, [])),
                'available': [t for t in terminals_by_hop.get(n, []) if t in available_term_ids],
                'missing': [t for t in terminals_by_hop.get(n, []) if t not in available_term_ids],
            }
            for n in [1, 2, 3]
        }
    }

    manifest_path = os.path.join(section_dir, 'manifest.json')
    with open(manifest_path, 'w') as f:
        json.dump(manifest, f, indent=2)

    # Create CSV file list for easy copying
    for n_hops in [1, 2, 3]:
        csv_list_path = os.path.join(section_dir, f'{n_hops}hop_csvs.txt')
        with open(csv_list_path, 'w') as f:
            for term_id in terminals_by_hop.get(n_hops, []):
                csv_name = f'{term_id} {TARGET_DATE}.csv'
                status = 'AVAILABLE' if term_id in available_term_ids else 'MISSING'
                f.write(f'{csv_name}\t{status}\n')

    # Add to summary
    summary_data.append({
        'SectionID': section_id,
        'Substations': ', '.join(section_info.get('substations', [])),
        'Section_Terminals': len(section_info.get('terminal_ids', [])),
        'Disturbances': len(section_disturbances),
        '1hop_Terminals': len(terminals_by_hop.get(1, [])),
        '2hop_Terminals': len(terminals_by_hop.get(2, [])),
        '3hop_Terminals': len(terminals_by_hop.get(3, [])),
        '1hop_Available': len([t for t in terminals_by_hop.get(1, []) if t in available_term_ids]),
        '2hop_Available': len([t for t in terminals_by_hop.get(2, []) if t in available_term_ids]),
        '3hop_Available': len([t for t in terminals_by_hop.get(3, []) if t in available_term_ids]),
    })

# Save summary
print("\n" + "=" * 80)
print("SUMMARY")
print("=" * 80)

df_summary = pd.DataFrame(summary_data)
summary_path = os.path.join(OUTPUT_BASE, 'summary.csv')
df_summary.to_csv(summary_path, index=False)

print(f"\nTotal sections processed: {len(df_summary)}")
print(f"\nSummary saved to: {summary_path}")
print(df_summary.to_string(index=False))

# Overall statistics
print("\n" + "=" * 80)
print("OVERALL STATISTICS")
print("=" * 80)

for n_hops in [1, 2, 3]:
    total_terminals = df_summary[f'{n_hops}hop_Terminals'].sum()
    total_available = df_summary[f'{n_hops}hop_Available'].sum()
    print(f"{n_hops}-hop: {total_terminals} terminals needed, {total_available} available "
          f"({100*total_available/total_terminals:.1f}% coverage)")

print(f"\n✓ Created {len(section_ids)} section folders in {OUTPUT_BASE}/")
print(f"✓ Each folder contains:")
print(f"  - 1hop.png, 2hop.png, 3hop.png (visualizations)")
print(f"  - manifest.json (terminal lists)")
print(f"  - 1hop_csvs.txt, 2hop_csvs.txt, 3hop_csvs.txt (file lists)")

print("\n" + "=" * 80)
print("NEXT STEPS")
print("=" * 80)
print("1. Review summary.csv to see terminal coverage")
print("2. Copy CSV files into each section folder using the *hop_csvs.txt lists")
print("3. Run section-specific analysis on each folder")
