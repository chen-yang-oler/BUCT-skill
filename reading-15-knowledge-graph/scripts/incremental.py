#!/usr/bin/env python3
"""incremental.py — 增量更新：新论文图谱并入既有图谱，保留既有编号。

用法: python3 incremental.py base_graph.json new_graph.json --out merged.json --report merge_report.json

规则:
  - 新节点 id 冲突时自动重编（N001→Nxxx），既有节点 id 永不改变;
  - 对齐：name 或 alias 规范化相同 → 合并为新节点的 alias，edge 端点重指（merge 记录依据）;
  - 冲突：同 (subject,predicate) 不同 object 且来自不同文档 → 保留双边，标 conflict，不裁决;
  - 输出 added_nodes/added_edges/merged_nodes/conflicts 四类清单。
"""
import argparse
import json
import os
import re


def norm(raw_name):
    """Normalize an entity name or alias by lowercasing and removing punctuation/spaces."""
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", (raw_name or "").lower())


def build_arg_parser():
    """Construct the CLI argument parser for incremental graph merging."""
    arg_parser = argparse.ArgumentParser()
    arg_parser.add_argument("base_graph")
    arg_parser.add_argument("new_graph")
    arg_parser.add_argument("--out", required=True)
    arg_parser.add_argument("--report", required=True)
    return arg_parser


def main():
    """Merge an incoming graph fragment into a base graph while preserving existing IDs and recording conflicts."""
    args = build_arg_parser().parse_args()

    with open(args.base_graph, encoding="utf-8") as base_file:
        base_payload = json.load(base_file)
    with open(args.new_graph, encoding="utf-8") as incoming_file:
        incoming_payload = json.load(incoming_file)

    merged_nodes = [dict(node_rec, aliases=list(node_rec.get("aliases", []))) for node_rec in base_payload["nodes"]]
    merged_edges = [dict(edge_rec) for edge_rec in base_payload["edges"]]
    occupied_ids = {node_rec["id"] for node_rec in merged_nodes} | {edge_rec.get("id") for edge_rec in merged_edges}
    norm_to_node_id = {}
    for node_rec in merged_nodes:
        norm_to_node_id.setdefault(norm(raw_name=node_rec.get("name")), node_rec["id"])
        for alias_text in node_rec.get("aliases", []):
            norm_to_node_id.setdefault(norm(raw_name=alias_text), node_rec["id"])

    added_node_ids, merged_node_records, added_edge_ids, conflict_records = [], [], [], []

    def allocate_fresh_id(prefix):
        seq_num = 1
        while f"{prefix}{seq_num:03d}" in occupied_ids:
            seq_num += 1
        candidate_id = f"{prefix}{seq_num:03d}"
        occupied_ids.add(candidate_id)
        return candidate_id

    incoming_id_map = {}
    for incoming_node in incoming_payload.get("nodes", []):
        existing_node_id = norm_to_node_id.get(norm(raw_name=incoming_node.get("name")))
        if not existing_node_id:
            for alias_text in incoming_node.get("aliases", []):
                norm_alias = norm(raw_name=alias_text)
                if norm_alias in norm_to_node_id:
                    existing_node_id = norm_to_node_id[norm_alias]
                    break
        if existing_node_id:
            kept_node = next(existing for existing in merged_nodes if existing["id"] == existing_node_id)
            previous_aliases = set(kept_node.get("aliases", []))
            for alias_text in incoming_node.get("aliases", []):
                if alias_text not in kept_node["aliases"]:
                    kept_node["aliases"].append(alias_text)
            newly_added_aliases = set(kept_node["aliases"]) - previous_aliases
            if newly_added_aliases:
                merged_node_records.append({
                    "kept": existing_node_id,
                    "incoming": incoming_node["id"],
                    "aliases_added": sorted(newly_added_aliases),
                    "basis": "规范化名归一相同（name/alias）",
                })
            incoming_id_map[incoming_node["id"]] = existing_node_id
        else:
            assigned_node_id = (
                incoming_node["id"]
                if incoming_node["id"] not in occupied_ids
                else allocate_fresh_id(prefix="N")
            )
            occupied_ids.add(assigned_node_id)
            copied_node = dict(incoming_node, id=assigned_node_id)
            merged_nodes.append(copied_node)
            norm_to_node_id.setdefault(norm(raw_name=incoming_node.get("name")), assigned_node_id)
            for alias_text in incoming_node.get("aliases", []):
                norm_to_node_id.setdefault(norm(raw_name=alias_text), assigned_node_id)
            incoming_id_map[incoming_node["id"]] = assigned_node_id
            added_node_ids.append(assigned_node_id)

    # Index existing (subject, predicate) pairs to track duplicate vs conflicting objects
    pair_registry = {}
    for edge_rec in merged_edges:
        pair_registry.setdefault((edge_rec["subject"], edge_rec["predicate"]), []).append(
            (edge_rec["object"], edge_rec.get("source_doc"))
        )

    for incoming_edge in incoming_payload.get("edges", []):
        mapped_subject = incoming_id_map.get(incoming_edge["subject"], incoming_edge["subject"])
        mapped_object = incoming_id_map.get(incoming_edge["object"], incoming_edge["object"])
        copied_edge = dict(incoming_edge, subject=mapped_subject, object=mapped_object)
        if copied_edge.get("id") in occupied_ids or not copied_edge.get("id"):
            copied_edge["id"] = allocate_fresh_id(prefix="E")
        occupied_ids.add(copied_edge["id"])

        pair_entries = pair_registry.setdefault((mapped_subject, copied_edge["predicate"]), [])
        if any(existing_obj == mapped_object for existing_obj, _ in pair_entries):
            continue  # 同对象已存在（同文档或已对齐），跳过
        if pair_entries and all(existing_obj != mapped_object for existing_obj, _ in pair_entries):
            conflict_records.append({
                "subject": mapped_subject,
                "predicate": copied_edge["predicate"],
                "existing": [existing_obj for existing_obj, _ in pair_entries],
                "incoming": mapped_object,
                "incoming_doc": copied_edge.get("source_doc"),
                "resolution": "双边保留，标 conflict，不裁决",
            })
        pair_entries.append((mapped_object, copied_edge.get("source_doc")))
        merged_edges.append(copied_edge)
        added_edge_ids.append(copied_edge["id"])

    merged_graph_doc = {"name": base_payload.get("name", "kg"), "nodes": merged_nodes, "edges": merged_edges}
    report_doc = {
        "added_nodes": added_node_ids,
        "added_edges": added_edge_ids,
        "merged_nodes": merged_node_records,
        "conflicts": conflict_records,
        "totals": {"nodes": len(merged_nodes), "edges": len(merged_edges)},
    }
    for out_path, json_payload in ((args.out, merged_graph_doc), (args.report, report_doc)):
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as out_file:
            json.dump(json_payload, out_file, ensure_ascii=False, indent=1)
    print(
        f"added n={len(added_node_ids)} e={len(added_edge_ids)} "
        f"merged={len(merged_node_records)} conflicts={len(conflict_records)}"
    )


if __name__ == "__main__":
    main()
