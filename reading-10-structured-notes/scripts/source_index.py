"""Build addressable evidence blocks. Offsets and page numbers are one-based in locators."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET


def clean(s):
    """Normalize Unicode NFC and collapse consecutive whitespace."""
    return " ".join(unicodedata.normalize("NFC", s).split())


def tag(node):
    """Return the local XML tag name without any namespace prefix."""
    return node.tag.rsplit("}", 1)[-1]


def mixed_text(node):
    """Extract inline text from XML/MathML nodes while preserving basic superscript/subscript notation."""
    tag_name = tag(node=node)
    if tag_name == "alternatives":
        alt_children = list(node)
        selected = next((child for child in alt_children if tag(node=child) == "tex-math"), None)
        if selected is None:
            selected = next((child for child in alt_children if tag(node=child) == "math"), None)
        if selected is not None:
            return mixed_text(node=selected)
    raw_text = (node.text or "") + "".join(mixed_text(node=child) + (child.tail or "") for child in node)
    if tag_name in {"sup", "sub"}:
        return ("^(" if tag_name == "sup" else "_(") + raw_text + ")"
    if tag_name in {"msup", "msub", "mfrac", "msubsup", "mroot", "msqrt"}:
        child_texts = [mixed_text(node=child) for child in node]
        if len(child_texts) == 2 and tag_name in {"msup", "msub"}:
            return child_texts[0] + ("^(" if tag_name == "msup" else "_(") + child_texts[1] + ")"
        if len(child_texts) == 2 and tag_name == "mfrac":
            return "(" + child_texts[0] + ")/(" + child_texts[1] + ")"
        if len(child_texts) == 3 and tag_name == "msubsup":
            return child_texts[0] + "_(" + child_texts[1] + ")^(" + child_texts[2] + ")"
        if tag_name == "msqrt":
            return "sqrt(" + raw_text + ")"
        if len(child_texts) == 2 and tag_name == "mroot":
            return "root(" + child_texts[1] + ", " + child_texts[0] + ")"
    if tag_name in {"semantics", "annotation-xml"} and len(node):
        return mixed_text(node=node[0])
    if tag_name in {"mtable", "munder", "mover", "munderover", "menclose", "mmultiscripts"}:
        return "[MathML: inspect original " + tag_name + " layout]"
    return raw_text


def content(node):
    """Extract and normalize text content from an XML node."""
    return clean(s=mixed_text(node=node))


def heading(text):
    """Return True if a plain line matches common section heading patterns."""
    return bool(
        re.fullmatch(
            r"(?i)(?:abstract|introduction|materials and methods|methods|results|discussion|conclusions?|limitations|references|摘要|引言|方法|结果|讨论|结论|局限性|参考文献)",
            text,
        )
    ) or (
        len(text) < 95
        and bool(re.match(r"^(?:\d+(?:\.\d+)*\.?\s+[A-Z\u3400-\u9fff]|第[一二三四五六七八九十0-9]+[章节])", text))
    )


def xml_blocks(path):
    """Yield (section_path, xpath_locator, kind, text) tuples from a JATS XML article."""
    root = ET.parse(path).getroot()
    if tag(node=root) not in {"article", "article-set"}:
        raise ValueError("Expected JATS article XML; supply readable text or the original PDF.")

    def walk(node, sections, loc):
        tag_name = tag(node=node)
        if tag_name in {"ref-list", "permissions", "history", "journal-meta", "custom-meta-group"}:
            return
        if tag_name in {"sec", "abstract", "boxed-text", "ack", "supplementary-material"}:
            section_label = next((content(node=child) for child in node if tag(node=child) == "title"), None)
            sections = sections + [section_label or {"abstract": "Abstract", "ack": "Acknowledgments"}.get(tag_name, tag_name)]
        if tag_name in {"fig", "table-wrap"}:
            section_label = next((content(node=child) for child in node if tag(node=child) == "label"), tag_name)
            sections = sections + [section_label]
        if tag_name in {"p", "article-title", "tr", "disp-formula", "caption"}:
            if tag_name == "tr":
                block_text = " | ".join(content(node=child) for child in node if tag(node=child) in {"th", "td"})
            elif tag_name in {"p", "caption"}:
                # A floated figure, table or nested box has its own locator.
                block_text = clean(
                    s=(node.text or "")
                    + "".join(
                        ("" if tag(node=child) in {"fig", "table-wrap", "boxed-text"} else mixed_text(node=child))
                        + (child.tail or "")
                        for child in node
                    )
                )
            else:
                block_text = content(node=node)
            if block_text:
                yield sections, loc, tag_name, block_text
            for child_pos, child in enumerate(node, 1):
                if tag(node=child) in {"fig", "table-wrap", "boxed-text"}:
                    yield from walk(node=child, sections=sections, loc=f"{loc}/{tag(node=child)}[{child_pos}]")
            return
        sibling_counts = Counter()
        for child in node:
            child_tag = tag(node=child)
            sibling_counts[child_tag] += 1
            if child_tag == "title":
                continue
            yield from walk(node=child, sections=sections, loc=f"{loc}/{child_tag}[{sibling_counts[child_tag]}]")

    yield from walk(node=root, sections=[], loc="/" + tag(node=root))


def text_blocks(path):
    """Yield (section_path, line_range_locator, kind, text) tuples from Markdown or plain text."""
    sections, buffer = [], []
    first_line = 1
    raw_lines = path.read_text(encoding="utf-8-sig").splitlines()
    for line_num, line in enumerate(raw_lines + [""], 1):
        md_header = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line)
        is_plain_heading = not md_header and heading(text=line.strip())
        if not line.strip() or md_header or is_plain_heading:
            if buffer:
                yield sections[:], f"lines {first_line}-{line_num - 1}", "paragraph", clean(s=" ".join(buffer))
                buffer = []
            if md_header:
                heading_depth = len(md_header[1])
                sections = sections[: heading_depth - 1] + [md_header[2]]
            elif is_plain_heading:
                sections = [line.strip()]
        else:
            if not buffer:
                first_line = line_num
            buffer.append(line)


def word_blocks(path):
    """Yield (section_path, docx_locator, kind, text) tuples from a DOCX file."""
    word_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path) as docx_zip:
        body_elem = ET.fromstring(docx_zip.read("word/document.xml")).find(word_ns + "body")
    sections = []

    def extract_paragraph(node):
        return clean(s="".join(text_elem.text or "" for text_elem in node.iter(word_ns + "t")))

    for body_idx, body_child in enumerate(body_elem, 1):
        if tag(node=body_child) == "tbl":
            for row_idx, row_elem in enumerate(body_child.findall(word_ns + "tr"), 1):
                cells = [
                    " / ".join(extract_paragraph(node=para_elem) for para_elem in cell_elem.findall(word_ns + "p"))
                    for cell_elem in row_elem.findall(word_ns + "tc")
                ]
                yield sections[:], f"body item {body_idx}, table row {row_idx}", "table-row", " | ".join(cells)
        elif tag(node=body_child) == "p":
            para_text = extract_paragraph(node=body_child)
            style_elem = body_child.find(f"{word_ns}pPr/{word_ns}pStyle")
            style_val = style_elem.get(word_ns + "val", "") if style_elem is not None else ""
            heading_match = re.search(r"(?i)(?:heading|标题)\s*([1-9])$", style_val)
            if heading_match:
                sections = sections[: int(heading_match[1]) - 1] + [para_text]
            elif para_text:
                yield sections[:], f"body paragraph {body_idx}", "paragraph", para_text


def pdf_blocks(path, warnings, document=None):
    """Yield text blocks with page and bounding-box locators via pdftotext or pdfplumber."""
    sections = []
    if shutil.which("pdftotext"):
        command = ["pdftotext", "-bbox-layout", "-enc", "UTF-8", str(path.resolve()), "-"]
        result = subprocess.run(command, capture_output=True, timeout=180)
        if result.returncode:
            raise ValueError(result.stderr.decode(errors="replace")[:300])
        root = ET.fromstring(result.stdout)
        for page_num, page_elem in enumerate((elem for elem in root.iter() if tag(node=elem) == "page"), 1):
            if document is not None:
                document["pages"] = page_num
            char_count = 0
            for block_num, block_elem in enumerate((elem for elem in page_elem.iter() if tag(node=elem) == "block"), 1):
                lines = [
                    clean(s=" ".join(content(node=word_elem) for word_elem in line_elem if tag(node=word_elem) == "word"))
                    for line_elem in block_elem
                    if tag(node=line_elem) == "line"
                ]
                lines = [line_text for line_text in lines if line_text]
                if not lines:
                    continue
                if heading(text=lines[0]):
                    sections = [lines[0]]
                bbox_str = ",".join(block_elem.get(attr, "?") for attr in ("xMin", "yMin", "xMax", "yMax"))
                yield sections[:], f"PDF p.{page_num} block {block_num} bbox [{bbox_str}] pt, top-left", "text-layer", clean(
                    s=" ".join(lines)
                )
                char_count += sum(map(len, lines))
            if char_count < 30:
                warnings.append(f"PDF p.{page_num}: sparse text layer; render and inspect, OCR if necessary.")
        return

    try:
        import pdfplumber
    except ImportError as exc:
        raise ValueError("PDF text backend unavailable. Use Poppler pdftotext or pdfplumber.") from exc

    warnings.append("pdfplumber line-order fallback; check multi-column pages against a rendering.")
    with pdfplumber.open(path) as pdf_doc:
        if document is not None:
            document["pages"] = len(pdf_doc.pages)
        for page_num, page in enumerate(pdf_doc.pages, 1):
            lines = page.extract_text_lines(return_chars=False)
            if sum(len(line["text"]) for line in lines) < 30:
                warnings.append(f"PDF p.{page_num}: sparse text layer; inspect original.")
            for line_num, line in enumerate(lines, 1):
                line_text = clean(s=line["text"])
                if heading(text=line_text):
                    sections = [line_text]
                bbox_str = ",".join(f"{line[coord]:.1f}" for coord in ("x0", "top", "x1", "bottom"))
                yield sections[:], f"PDF p.{page_num} line {line_num} bbox [{bbox_str}] pt, top-left", "text-layer", line_text


def transcription_header(path):
    """Parse optional Parent PDF filename and SHA-256 declaration from a transcription file header."""
    with path.open(encoding="utf-8-sig") as reader:
        header_text = reader.read(2400)
    # Only interpret labelled source metadata. A digest quoted in research prose
    # is not a declaration that the entire file is an OCR/visual transcription.
    parent_match = re.search(r"(?im)^\s*(?:Parent|原件)\s*[:：]\s*([^\r\n]+?\.pdf)(?=[.。；;\s]|$)", header_text)
    if not parent_match:
        return None
    digest_match = re.search(r"(?i)\bSHA[- ]?256\s*[:：=]\s*([a-f0-9]{64})(?![a-f0-9])", header_text)
    return dict(filename=parent_match[1].strip(), sha256=digest_match[1].lower() if digest_match else "")


def link_transcriptions(docs, blocks):
    """Verify transcription documents against indexed PDF originals and attach physical page metadata."""
    for doc_entry in docs:
        declared_parent = doc_entry.get("transcription_of")
        if not declared_parent:
            continue
        matched_docs = [
            candidate
            for candidate in docs
            if candidate.get("filename") == declared_parent["filename"]
            and candidate.get("sha256") == declared_parent["sha256"]
            and declared_parent["sha256"]
        ]
        if not matched_docs:
            doc_entry["transcription_error"] = "Transcription parent filename and SHA-256 do not match an indexed original."
            doc_entry["warnings"].append(doc_entry["transcription_error"])
            doc_entry["status"] = "review"
            continue
        parent_doc = matched_docs[0]
        for block in blocks:
            if not block["id"].startswith(doc_entry["sha256"][:12] + "-"):
                continue
            block["original"] = dict(declared_parent)
            section_path = " / ".join(block.get("section", []))
            page_match = re.search(r"(?i)\bphysical (?:page|p\.)\s*(\d+)|物理页(?:码)?\s*(\d+)", section_path)
            if page_match:
                page_num = int(page_match[1] or page_match[2])
                block["original"]["page"] = page_num
                if not 1 <= page_num or (parent_doc.get("pages") and page_num > parent_doc["pages"]):
                    block["origin_error"] = "Physical page does not exist in the declared original."
            else:
                block["origin_error"] = "Supply a physical page heading for this transcription passage."


def index(paths):
    """Index one or more source documents into deduplicated, SHA-256 anchored evidence blocks."""
    source_docs, indexed_blocks = [], []
    seen_digests = set()
    for input_path in paths:
        doc_warnings = []
        doc_record = {"filename": input_path.name, "warnings": doc_warnings}
        source_docs.append(doc_record)
        try:
            file_sha256 = hashlib.sha256(input_path.read_bytes()).hexdigest()
            doc_record["sha256"] = file_sha256
            if file_sha256 in seen_digests:
                doc_record["status"] = "duplicate"
                continue
            seen_digests.add(file_sha256)
            file_suffix = input_path.suffix.lower()
            if file_suffix == ".pdf":
                block_iter = pdf_blocks(path=input_path, warnings=doc_warnings, document=doc_record)
            elif file_suffix in {".xml", ".nxml"}:
                block_iter = xml_blocks(path=input_path)
            elif file_suffix == ".docx":
                block_iter = word_blocks(path=input_path)
            elif file_suffix in {".md", ".txt"}:
                parent_meta = transcription_header(path=input_path)
                if parent_meta:
                    doc_record["transcription_of"] = parent_meta
                block_iter = text_blocks(path=input_path)
            else:
                raise ValueError("Unsupported format; supply a traceable transcription or a supported source.")
            block_count = 0
            for section_path, locator_str, block_kind, block_text in block_iter:
                if not block_text:
                    continue
                block_count += 1
                indexed_blocks.append(
                    {
                        "id": f"{file_sha256[:12]}-{block_count:04d}",
                        "source": input_path.name,
                        "section": section_path,
                        "locator": locator_str,
                        "kind": block_kind,
                        "text": block_text,
                    }
                )
            doc_record["blocks"] = block_count
            doc_record["status"] = "review" if doc_warnings else "indexed"
            if not block_count:
                doc_record["status"] = "unreadable"
        # Third-party PDF parsers have different exception types for encryption and damage.
        # Isolate errors per document so another supplied source can still be indexed.
        except Exception as exc:
            doc_record["status"] = "partial" if any(blk["source"] == input_path.name for blk in indexed_blocks) else "unreadable"
            doc_warnings.append(str(exc)[:400])
    link_transcriptions(docs=source_docs, blocks=indexed_blocks)
    return {"version": 1, "sources": source_docs, "blocks": indexed_blocks}


def build_arg_parser():
    """Construct the CLI argument parser for building an evidence index."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    return parser


def main():
    """CLI entrypoint for indexing source documents into JSON."""
    parser = build_arg_parser()
    parsed_args = parser.parse_args()
    indexed_data = index(paths=parsed_args.files)
    parsed_args.output.parent.mkdir(parents=True, exist_ok=True)
    parsed_args.output.write_text(json.dumps(indexed_data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"blocks": len(indexed_data["blocks"]), "sources": indexed_data["sources"]}, ensure_ascii=True))
    return 0 if indexed_data["blocks"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
