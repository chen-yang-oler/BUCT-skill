#!/usr/bin/env python3
"""query_graph.py — 图谱查询：按实体/关系/文档取子图，全部结果带证据。

用法: python3 query_graph.py graph.json <查询文件 queries.json> --out answers.json

queries.json: [{"id","question","type":"entity|relation|document|path2","param":"..."}]
  entity    param=实体名或id → 其一跳邻居子图（入+出），每边带证据与置信度;
  relation  param=关系词 → 该关系类型的全部边（示例至多 20 条）;
  document  param=文档名 → 该文档贡献的全部节点与边;
  path2     param="A::B" → A 到 B 的两跳路径（A→X→B），每段带证据;
无法回答的查询如实标 answerable:false + 原因（实体不存在/无路径/关系无实例）。
"""
import argparse
import json
import os


def neighbors(graph_doc, query_key):
    """Resolve an entity by ID, name, or alias and return its 1-hop incoming/outgoing subgraphs."""
    known_ids = {node_rec["id"] for node_rec in graph_doc["nodes"]}
    name_to_id = {}
    for node_rec in graph_doc["nodes"]:
        # First occurrence wins when unmerged duplicate names exist (flagged by graph_validate).
        name_to_id.setdefault(node_rec["name"], node_rec["id"])
        for alias_text in node_rec.get("aliases", []):
            name_to_id.setdefault(alias_text, node_rec["id"])
    resolved_id = query_key if query_key in known_ids else name_to_id.get(query_key)
    if not resolved_id:
        return None
    outgoing_edges = [edge_rec for edge_rec in graph_doc["edges"] if edge_rec["subject"] == resolved_id]
    incoming_edges = [edge_rec for edge_rec in graph_doc["edges"] if edge_rec["object"] == resolved_id]
    return {
        "entity": resolved_id,
        "out": [
            {
                "predicate": edge_rec["predicate"],
                "to": edge_rec["object"],
                "evidence": (edge_rec.get("evidence_quote") or "")[:120],
                "source": edge_rec.get("source_doc"),
                "confidence": edge_rec.get("confidence"),
            }
            for edge_rec in outgoing_edges
        ],
        "in": [
            {
                "predicate": edge_rec["predicate"],
                "from": edge_rec["subject"],
                "evidence": (edge_rec.get("evidence_quote") or "")[:120],
                "source": edge_rec.get("source_doc"),
                "confidence": edge_rec.get("confidence"),
            }
            for edge_rec in incoming_edges
        ],
    }


def build_arg_parser():
    """Construct the CLI argument parser for executing structured graph queries."""
    arg_parser = argparse.ArgumentParser()
    arg_parser.add_argument("graph_json")
    arg_parser.add_argument("queries_json")
    arg_parser.add_argument("--out", required=True)
    return arg_parser


def main():
    """Execute entity, relation, document, and path2 graph queries and write structured answers."""
    args = build_arg_parser().parse_args()

    with open(args.graph_json, encoding="utf-8") as graph_file:
        graph_data = json.load(graph_file)
    with open(args.queries_json, encoding="utf-8") as queries_file:
        query_items = json.load(queries_file)

    answer_rows = []
    for query_item in query_items:
        query_type = query_item.get("type")
        query_param = query_item.get("param", "")
        answer_entry = {"id": query_item.get("id"), "question": query_item.get("question"), "type": query_type}

        if query_type == "entity":
            subgraph = neighbors(graph_doc=graph_data, query_key=query_param)
            if not subgraph:
                answer_entry.update(answerable=False, reason=f"实体「{query_param}」不在图谱中（含别名检索）")
            else:
                answer_entry.update(answerable=True, **subgraph)
        elif query_type == "relation":
            matched_edges = [edge_rec for edge_rec in graph_data["edges"] if edge_rec.get("predicate") == query_param][:20]
            answer_entry.update(
                answerable=bool(matched_edges),
                reason=None if matched_edges else f"关系「{query_param}」无实例",
                edges=[
                    {field_name: edge_rec.get(field_name) for field_name in ("subject", "predicate", "object", "source_doc", "confidence")}
                    for edge_rec in matched_edges
                ],
            )
        elif query_type == "document":
            doc_node_ids = [node_rec["id"] for node_rec in graph_data["nodes"] if node_rec.get("source_doc") == query_param]
            doc_edges = [edge_rec for edge_rec in graph_data["edges"] if edge_rec.get("source_doc") == query_param]
            answer_entry.update(
                answerable=bool(doc_node_ids or doc_edges),
                nodes=len(doc_node_ids),
                edges=len(doc_edges),
                reason=None if (doc_node_ids or doc_edges) else f"文档「{query_param}」无贡献记录",
                edge_list=[
                    {field_name: edge_rec.get(field_name) for field_name in ("id", "subject", "predicate", "object")}
                    for edge_rec in doc_edges[:30]
                ],
            )
        elif query_type == "path2":
            start_key, _, end_key = query_param.partition("::")
            start_subgraph = neighbors(graph_doc=graph_data, query_key=start_key)
            end_subgraph = neighbors(graph_doc=graph_data, query_key=end_key)
            if not start_subgraph or not end_subgraph:
                answer_entry.update(answerable=False, reason="路径端点实体不存在")
            else:
                bridge_node_ids = {item["to"] for item in start_subgraph["out"]} & {item["from"] for item in end_subgraph["in"]}
                discovered_paths = []
                for bridge_id in bridge_node_ids:
                    first_edge = next(
                        edge_rec
                        for edge_rec in graph_data["edges"]
                        if edge_rec["subject"] == start_subgraph["entity"] and edge_rec["object"] == bridge_id
                    )
                    second_edge = next(
                        edge_rec
                        for edge_rec in graph_data["edges"]
                        if edge_rec["subject"] == bridge_id and edge_rec["object"] == end_subgraph["entity"]
                    )
                    discovered_paths.append({
                        "via": bridge_id,
                        "step1": {
                            "predicate": first_edge["predicate"],
                            "evidence": (first_edge.get("evidence_quote") or "")[:120],
                        },
                        "step2": {
                            "predicate": second_edge["predicate"],
                            "evidence": (second_edge.get("evidence_quote") or "")[:120],
                        },
                    })
                answer_entry.update(
                    answerable=bool(discovered_paths),
                    reason=None if discovered_paths else "两跳内无路径",
                    paths=discovered_paths[:10],
                )
        else:
            answer_entry.update(answerable=False, reason=f"未知查询类型 {query_type}")
        answer_rows.append(answer_entry)

    result_payload = {
        "answers": answer_rows,
        "stats": {"total": len(answer_rows), "answerable": sum(1 for row in answer_rows if row.get("answerable"))},
    }
    _write(dest_path=args.out, payload=result_payload)
    print(f"queries={result_payload['stats']['total']} answerable={result_payload['stats']['answerable']}")


def _write(dest_path, payload):
    """Ensure parent directory exists and write JSON output in UTF-8."""
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    with open(dest_path, "w", encoding="utf-8") as out_file:
        json.dump(payload, out_file, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
