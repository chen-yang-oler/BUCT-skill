#!/usr/bin/env python3
"""graph_validate.py — 图谱机器校验：schema/证据回查/词表/对齐/冲突。

用法: python3 graph_validate.py graph.json <语料目录(含各文全文txt)> --vocab references/relations.csv --out report.json

graph.json: {"nodes":[{"id","name","type","aliases":[],"source_doc","evidence_quote","loc"}],
             "edges":[{"id","subject","predicate","object","qualifier","source_doc",
                        "evidence_quote","evidence_type":"direct|indirect","confidence"}]}
检查:
  schema        必填字段与类型枚举（node.type ∈ 受控实体类型；edge.evidence_type ∈ direct/indirect）;
  verbatim      evidence_quote 逐字命中其 source_doc 对应文本（空白归一）;
  relation      predicate 在受控词表内；
  entity_real   节点 name 或 alias 须出现在其 source_doc 文本中（防模型凭常识补全）;
  direction     subject/object 均须存在于节点表（引用完整性）;
  conflict      同一 (subject,predicate) 在不同文档中 object 矛盾 → 冲突清单（不擅自裁决）;
  merge_check   规范化名归一后多节点同形 → 合并候选（附依据）。
"""
import argparse
import json
import os
import re
from collections import Counter, defaultdict

ENTITY_TYPES = {"researcher", "method", "material", "task", "dataset", "metric", "conclusion", "concept", "tool", "institution"}


def norm_name(raw_name):
    """Normalize entity names or aliases by folding case and stripping non-word characters."""
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", (raw_name or "").lower())


def load_corpus(corpus_root):
    """Load and whitespace-normalize all .txt/.md source documents keyed by filename stem."""
    doc_map = {}
    if not os.path.isdir(corpus_root):
        return doc_map
    for current_dir, _, file_list in os.walk(corpus_root):
        for filename in file_list:
            if filename.lower().endswith((".txt", ".md")):
                doc_path = os.path.join(current_dir, filename)
                with open(doc_path, encoding="utf-8", errors="replace") as doc_file:
                    doc_stem = os.path.splitext(filename)[0]
                    doc_map[doc_stem] = " ".join(doc_file.read().split())
    return doc_map


def build_arg_parser():
    """Construct the CLI argument parser for knowledge graph validation."""
    arg_parser = argparse.ArgumentParser()
    arg_parser.add_argument("graph_json")
    arg_parser.add_argument("corpus_dir")
    arg_parser.add_argument("--vocab", required=True)
    arg_parser.add_argument("--out", required=True)
    return arg_parser


def main():
    """Parse CLI arguments, execute graph validation checks, and save the report JSON."""
    args = build_arg_parser().parse_args()

    with open(args.graph_json, encoding="utf-8") as graph_file:
        graph_payload = json.load(graph_file)
    corpus_map = load_corpus(corpus_root=args.corpus_dir)
    with open(args.vocab, encoding="utf-8") as vocab_file:
        allowed_relations = {raw_line.split(",")[0].strip().lower() for raw_line in vocab_file if raw_line.strip()}

    node_list = graph_payload.get("nodes", [])
    edge_list = graph_payload.get("edges", [])
    findings = []
    known_node_ids = set()
    norm_name_to_ids = defaultdict(list)

    for node_rec in node_list:
        current_node_id = node_rec.get("id")
        known_node_ids.add(current_node_id)
        if not current_node_id or not node_rec.get("name") or not node_rec.get("type"):
            findings.append({"kind": "schema", "node": current_node_id, "detail": "节点缺 id/name/type"})
        elif node_rec["type"] not in ENTITY_TYPES:
            findings.append({
                "kind": "schema",
                "node": current_node_id,
                "detail": f"type {node_rec['type']} 不在受控类型 {sorted(ENTITY_TYPES)}",
            })

        norm_name_to_ids[norm_name(raw_name=node_rec.get("name"))].append(current_node_id)
        for alias_text in node_rec.get("aliases", []):
            norm_name_to_ids[norm_name(raw_name=alias_text)].append(current_node_id)

        # entity_real: confirm the entity or an alias literally appears in its cited source text
        source_doc_key = node_rec.get("source_doc")
        source_text = corpus_map.get(source_doc_key)
        if source_text is not None:
            candidate_terms = [node_rec.get("name", "")] + node_rec.get("aliases", [])
            norm_source_text = norm_name(raw_name=source_text)
            if not any(term and norm_name(raw_name=term) in norm_source_text for term in candidate_terms):
                findings.append({
                    "kind": "entity_real",
                    "node": current_node_id,
                    "detail": f"名称与别名均未在 {source_doc_key} 中出现，疑似常识补全",
                })
        # verbatim node evidence (weak check: node evidence may be empty)
        node_quote = " ".join((node_rec.get("evidence_quote") or "").split())
        if node_quote and source_text is not None and node_quote not in source_text:
            findings.append({"kind": "verbatim", "node": current_node_id, "detail": "节点证据片段非逐字子串"})

    subject_pred_objects = defaultdict(set)
    for edge_rec in edge_list:
        current_edge_id = edge_rec.get("id", "?")
        for role_name in ("subject", "object"):
            if edge_rec.get(role_name) not in known_node_ids:
                findings.append({
                    "kind": "direction",
                    "edge": current_edge_id,
                    "detail": f"{role_name}={edge_rec.get(role_name)} 不在节点表",
                })

        predicate_norm = (edge_rec.get("predicate") or "").lower()
        if predicate_norm not in allowed_relations:
            findings.append({
                "kind": "relation",
                "edge": current_edge_id,
                "detail": f"predicate「{edge_rec.get('predicate')}」不在受控词表",
            })
        if edge_rec.get("evidence_type") not in ("direct", "indirect"):
            findings.append({"kind": "schema", "edge": current_edge_id, "detail": "evidence_type 须为 direct/indirect"})

        source_doc_key = edge_rec.get("source_doc")
        source_text = corpus_map.get(source_doc_key)
        edge_quote = " ".join((edge_rec.get("evidence_quote") or "").split())
        if not edge_quote:
            findings.append({"kind": "verbatim", "edge": current_edge_id, "detail": "边证据为空"})
        elif source_text is None:
            findings.append({"kind": "verbatim", "edge": current_edge_id, "detail": f"source_doc {source_doc_key} 不在语料目录，无法回查"})
        elif edge_quote not in source_text:
            findings.append({
                "kind": "verbatim",
                "edge": current_edge_id,
                "detail": "边证据片段非逐字子串，禁止改写原文",
            })

        if edge_rec.get("subject") and edge_rec.get("object"):
            subject_pred_objects[(edge_rec["subject"], predicate_norm)].add((edge_rec["object"], source_doc_key))

    # conflict: same (subject, predicate), multiple objects across docs
    conflict_items = []
    for (subj_node_id, predicate_norm), obj_doc_pairs in subject_pred_objects.items():
        obj_to_docs = defaultdict(set)
        for obj_node_id, doc_name in obj_doc_pairs:
            obj_to_docs[obj_node_id].add(doc_name)
        if len(obj_to_docs) > 1:
            conflict_items.append({
                "subject": subj_node_id,
                "predicate": predicate_norm,
                "objects": sorted(obj_to_docs.keys()),
                "note": "不同文献给出不同对象，列入冲突清单，不擅自裁决",
            })
    if conflict_items:
        findings.append({
            "kind": "conflict",
            "detail": f"{len(conflict_items)} 组 (subject,predicate) 存在跨文献冲突",
            "items": conflict_items,
        })

    # merge_candidate: multiple nodes collapsing to the same normalized name/alias
    candidate_merges = [
        {"normalized": norm_key, "node_ids": mapped_node_ids, "basis": "规范化名归一相同"}
        for norm_key, mapped_node_ids in norm_name_to_ids.items()
        if norm_key and len(set(mapped_node_ids)) > 1
    ]
    if candidate_merges:
        findings.append({
            "kind": "merge_candidate",
            "detail": f"{len(candidate_merges)} 组合并候选",
            "items": candidate_merges[:20],
        })

    critical_issue_count = sum(
        1 for finding in findings if finding["kind"] in ("verbatim", "relation", "direction", "entity_real")
    )
    report_payload = {
        "nodes": len(node_list),
        "edges": len(edge_list),
        "by_kind": dict(Counter(finding["kind"] for finding in findings)),
        "issues": findings,
        "pass_rate": round(max(0.0, 1 - critical_issue_count / max(1, len(edge_list))), 3),
        "needs_human": [
            finding for finding in findings if finding["kind"] in ("verbatim", "relation", "entity_real", "conflict")
        ],
    }
    _write(dest_path=args.out, payload=report_payload)
    print(f"nodes={len(node_list)} edges={len(edge_list)} issue_kinds={report_payload['by_kind']} pass={report_payload['pass_rate']}")


def _write(dest_path, payload):
    """Ensure parent directory exists and serialize JSON with UTF-8 encoding."""
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    with open(dest_path, "w", encoding="utf-8") as out_file:
        json.dump(payload, out_file, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
