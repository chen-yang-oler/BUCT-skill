#!/usr/bin/env python3
"""graph_export.py — 图谱导出：JSON → nodes/edges CSV + GraphML + JSON-LD。

用法: python3 graph_export.py graph.json --outdir /app/output [--base https://example.org/kg]
"""
import argparse
import csv
import json
import os
import re


def slug(raw_name):
    """Build a URL-safe lowercase slug identifier capped at 40 characters."""
    cleaned_slug = re.sub(r"[^A-Za-z0-9]+", "-", (raw_name or "kg"))[:40].strip("-").lower()
    return cleaned_slug or "kg"


def _escape_xml(raw_text):
    """Escape XML special characters for safe GraphML attribute and text output."""
    return (raw_text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_arg_parser():
    """Construct the CLI argument parser for exporting knowledge graph artifacts."""
    arg_parser = argparse.ArgumentParser()
    arg_parser.add_argument("graph_json")
    arg_parser.add_argument("--base", default="https://example.org/kg")
    arg_parser.add_argument("--outdir", required=True)
    return arg_parser


def main():
    """Load graph JSON and export nodes.csv, edges.csv, graph.graphml, and graph.jsonld."""
    args = build_arg_parser().parse_args()

    with open(args.graph_json, encoding="utf-8") as graph_file:
        graph_data = json.load(graph_file)
    node_list = graph_data.get("nodes", [])
    edge_list = graph_data.get("edges", [])
    os.makedirs(args.outdir, exist_ok=True)

    # Export node table as CSV
    with open(os.path.join(args.outdir, "nodes.csv"), "w", encoding="utf-8", newline="") as nodes_csv_file:
        nodes_writer = csv.writer(nodes_csv_file)
        nodes_writer.writerow(["id", "name", "type", "aliases", "source_doc", "loc"])
        for node_rec in node_list:
            nodes_writer.writerow([
                node_rec.get("id"),
                node_rec.get("name"),
                node_rec.get("type"),
                "|".join(node_rec.get("aliases", [])),
                node_rec.get("source_doc"),
                json.dumps(node_rec.get("loc", {}), ensure_ascii=False),
            ])

    # Export edge table as CSV
    with open(os.path.join(args.outdir, "edges.csv"), "w", encoding="utf-8", newline="") as edges_csv_file:
        edges_writer = csv.writer(edges_csv_file)
        edges_writer.writerow([
            "id", "subject", "predicate", "object", "qualifier",
            "source_doc", "evidence_type", "confidence",
        ])
        for edge_rec in edge_list:
            edges_writer.writerow([
                edge_rec.get("id"),
                edge_rec.get("subject"),
                edge_rec.get("predicate"),
                edge_rec.get("object"),
                edge_rec.get("qualifier"),
                edge_rec.get("source_doc"),
                edge_rec.get("evidence_type"),
                edge_rec.get("confidence"),
            ])

    # Export directed GraphML representation
    graphml_rows = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
        '  <key id="t" for="node" attr.name="type" attr.type="string"/>',
        '  <key id="s" for="edge" attr.name="source_doc" attr.type="string"/>',
        '  <graph id="G" edgedefault="directed">',
    ]
    for node_rec in node_list:
        escaped_node_id = _escape_xml(raw_text=node_rec.get("id"))
        escaped_node_type = _escape_xml(raw_text=node_rec.get("type"))
        graphml_rows.append(f'    <node id="{escaped_node_id}"><data key="t">{escaped_node_type}</data></node>')
    for edge_rec in edge_list:
        escaped_edge_id = _escape_xml(raw_text=edge_rec.get("id", "e"))
        escaped_source = _escape_xml(raw_text=edge_rec.get("subject"))
        escaped_target = _escape_xml(raw_text=edge_rec.get("object"))
        escaped_doc = _escape_xml(raw_text=edge_rec.get("source_doc"))
        graphml_rows.append(
            f'    <edge id="{escaped_edge_id}" source="{escaped_source}" target="{escaped_target}">'
            f'<data key="s">{escaped_doc}</data></edge>'
        )
    graphml_rows += ["  </graph>", "</graphml>"]
    with open(os.path.join(args.outdir, "graph.graphml"), "w", encoding="utf-8") as graphml_file:
        graphml_file.write("\n".join(graphml_rows) + "\n")

    # Export JSON-LD knowledge graph document
    graph_base_uri = f"{args.base}/{slug(raw_name=graph_data.get('name'))}"
    jsonld_payload = {
        "@context": {"kg": f"{args.base}/", "dcterms": "http://purl.org/dc/terms/"},
        "@graph": (
            [
                {
                    "@id": f"{graph_base_uri}/node/{node_rec['id']}",
                    "@type": f"kg:{node_rec.get('type', 'entity')}",
                    "dcterms:title": node_rec.get("name"),
                    "kg:aliases": node_rec.get("aliases", []),
                    "kg:source": node_rec.get("source_doc"),
                }
                for node_rec in node_list
            ]
            + [
                {
                    "@id": f"{graph_base_uri}/edge/{edge_rec.get('id', 'e' + str(edge_idx))}",
                    "@type": "kg:Relation",
                    "kg:subject": {"@id": f"{graph_base_uri}/node/{edge_rec.get('subject')}"},
                    "kg:predicate": edge_rec.get("predicate"),
                    "kg:object": {"@id": f"{graph_base_uri}/node/{edge_rec.get('object')}"},
                    "kg:qualifier": edge_rec.get("qualifier"),
                    "kg:evidence": edge_rec.get("evidence_quote"),
                    "dcterms:source": edge_rec.get("source_doc"),
                }
                for edge_idx, edge_rec in enumerate(edge_list)
            ]
        ),
    }
    with open(os.path.join(args.outdir, "graph.jsonld"), "w", encoding="utf-8") as jsonld_file:
        json.dump(jsonld_payload, jsonld_file, ensure_ascii=False, indent=1)
    print(f"exported nodes={len(node_list)} edges={len(edge_list)} (csv/graphml/jsonld)")


if __name__ == "__main__":
    main()
