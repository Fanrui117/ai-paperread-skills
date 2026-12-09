"""把 note.md 里的批注写成 Zotero PDF 高亮注释（左侧注释栏）。

思路：
  note.md 的每个段落如果带 [↓原文](translated.md#^pN)，就对应 blocks.json 里的
  英文段落 pN；在 PDF 上把这段文字找出来，创建一条 highlight 注释，
  annotationComment = 该段中文笔记。

用法：
  paperread annotate <key> [--dry-run] [--limit N] [--force]
"""
from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .config import Config
from .plan import load_json, load_state, save_json
from .zoterowrite import ZoteroWriteError, ZoteroWriter

ANCHOR_RE = re.compile(r"translated\.md#\^([A-Za-z0-9]+)")
DEFAULT_COLOR = "#ffd400"
# Zotero 阅读器默认的 8 种注释颜色
COLOR_PALETTE = ["#ffd400", "#ff6666", "#5fb236", "#2ea8e5", "#a28ae5", "#e56eee", "#f19837", "#aaaaaa"]


def color_sequence(spec: str | None, count: int) -> list[str]:
    """固定颜色时全部用它；否则从调色板随机打乱后循环，保证相邻颜色不同。"""
    if spec:
        return [spec] * count
    palette = list(COLOR_PALETTE)
    random.shuffle(palette)
    return [palette[i % len(palette)] for i in range(count)]


@dataclass
class NoteComment:
    text: str
    anchors: list[str] = field(default_factory=list)


def _strip_frontmatter(md: str) -> str:
    if md.startswith("---"):
        end = md.find("\n---", 3)
        if end != -1:
            return md[end + 4 :].lstrip("\n")
    return md


def _clean_comment(text: str) -> str:
    """去掉 markdown/链接语法，保留可读文字。"""
    text = re.sub(r"\[↓原文\]\([^)]*\)", "", text)
    text = re.sub(r"!\[[^\]]*\]\(([^)]*)\)", r"", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"（\s*）|\(\s*\)", "", text)
    text = re.sub(r"^>\s*", "", text, flags=re.M)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip(" \t-*")


def parse_note_comments(md: str) -> list[NoteComment]:
    """按段落/列表项切分 note.md，返回带原文锚点的批注。"""
    lines = _strip_frontmatter(md).splitlines()
    blocks: list[str] = []
    buf: list[str] = []
    for line in lines:
        s = line.strip()
        if not s:
            if buf:
                blocks.append("\n".join(buf))
                buf = []
            continue
        if s.startswith(("#", "|", "$$", "![")):
            if buf:
                blocks.append("\n".join(buf))
                buf = []
            continue
        if re.match(r"^[-*]\s+", s) or re.match(r"^\d+[.)]\s+", s):
            if buf:
                blocks.append("\n".join(buf))
                buf = []
            blocks.append(s)
            continue
        buf.append(s)
    if buf:
        blocks.append("\n".join(buf))

    out: list[NoteComment] = []
    for block in blocks:
        anchors = ANCHOR_RE.findall(block)
        if not anchors:
            continue
        text = _clean_comment(block)
        if len(text) < 2:
            continue
        out.append(NoteComment(text=text, anchors=anchors))
    return out


def _clean_pdf_text(s: str) -> str:
    s = re.sub(r"\*\*|__", "", s)
    s = re.sub(r"\$[^$]*\$", " ", s)
    s = re.sub(r"`[^`]*`", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def block_rects(doc: pymupdf.Document, page_no: int, block_text: str) -> list[list[float]]:
    """在 PDF 页上找出属于该段落的行，返回 rect 列表。"""
    text = _clean_pdf_text(block_text)
    if len(text) < 20 or page_no < 1 or page_no > doc.page_count:
        return []
    page = doc[page_no - 1]
    height = page.rect.height
    target = text.lower()
    rects: list[list[float]] = []
    for blk in page.get_text("dict")["blocks"]:
        for line in blk.get("lines", []):
            line_text = _clean_pdf_text("".join(span["text"] for span in line["spans"]))
            if len(line_text) < 10:
                continue
            tokens = [t for t in re.findall(r"[A-Za-z0-9]+", line_text.lower()) if len(t) >= 3]
            if not tokens:
                continue
            hit = sum(1 for t in tokens if t in target)
            if hit / len(tokens) >= 0.8:
                x0, y0, x1, y1 = (float(v) for v in line["bbox"])
                # Zotero 的 annotationPosition 用 PDF 坐标（左下原点），PyMuPDF 是左上原点
                rects.append([round(x0, 2), round(height - y1, 2), round(x1, 2), round(height - y0, 2)])
    # 去重并按阅读顺序排序
    seen = set()
    uniq = []
    for r in rects:
        key = tuple(r)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    uniq.sort(key=lambda r: (round(r[1], 1), r[0]))
    return uniq


def _sort_index(page_no: int, rects: list[list[float]], page_height: float) -> str:
    top = 0
    if rects:
        top = int(max(0.0, page_height - max(r[3] for r in rects)))
    return f"{(page_no - 1):05d}|000000|{top:05d}"


def _pdf_path(cfg: Config, key: str) -> Path:
    lib = load_json(cfg.state_dir / "library.json", {}) or {}
    paper = next((p for p in lib.get("papers", []) if p.get("key") == key), None)
    if not paper:
        raise ZoteroWriteError(f"library.json 里没有 {key}")
    for att in paper.get("attachments", []):
        if att.get("content_type") == "application/pdf" and att.get("path"):
            return Path(att["path"])
    raise ZoteroWriteError(f"{key} 没有 PDF 附件")


@dataclass
class AnnotationPlan:
    block_id: str
    page: int
    rects: list[list[float]]
    text: str
    comment: str


def build_plans(cfg: Config, key: str, *, filename: str = "note.md") -> tuple[list[AnnotationPlan], int]:
    """返回 (计划, 被跳过的锚点数)。"""
    state = load_state(cfg).get("papers", {}).get(key, {})
    if not state.get("dir"):
        raise ZoteroWriteError(f"{key} 没有目录记录")
    paper_dir = cfg.library_root / state["dir"]
    note = (paper_dir / filename).read_text(encoding="utf-8")
    comments = parse_note_comments(note)
    blocks = (load_json(cfg.state_dir / "work" / key / "blocks.json", {}) or {}).get("blocks", [])
    by_id = {b.get("id"): b for b in blocks if b.get("id")}
    doc = pymupdf.open(_pdf_path(cfg, key))
    grouped: dict[str, list[str]] = {}
    skipped = 0
    for c in comments:
        for anchor in c.anchors:
            b = by_id.get(anchor)
            if not b or b.get("kind") not in ("para", "caption"):
                skipped += 1
                continue
            page = int(b.get("page") or 0)
            rects = block_rects(doc, page, b.get("text", ""))
            if not rects:
                skipped += 1
                continue
            grouped.setdefault(anchor, [])
            if c.text not in grouped[anchor]:
                grouped[anchor].append(c.text)
    plans = []
    for anchor, texts in grouped.items():
        b = by_id[anchor]
        page = int(b.get("page") or 0)
        rects = block_rects(doc, page, b.get("text", ""))
        plans.append(
            AnnotationPlan(
                block_id=anchor,
                page=page,
                rects=rects,
                text=_clean_pdf_text(b.get("text", "")),
                comment="\n\n".join(texts),
            )
        )
    plans.sort(key=lambda p: (p.page, p.rects[0][1] if p.rects else 0))
    return plans, skipped


def push_annotations(
    cfg: Config,
    key: str,
    *,
    dry_run: bool = False,
    limit: int | None = None,
    force: bool = False,
    color: str | None = None,
    recolor: bool = False,
) -> tuple[int, int]:
    """创建/更新注释，返回 (创建数, 更新数)。color 为 None 时随机配色。"""
    plans, skipped = build_plans(cfg, key)
    if limit:
        plans = plans[:limit]
    if dry_run:
        return 0, 0

    colors = color_sequence(color, len(plans))
    writer = ZoteroWriter(cfg)
    pdf_key = writer.pdf_key(key)
    if not pdf_key:
        raise ZoteroWriteError(f"{key} 没有 PDF 附件（无法创建 PDF 注释）")
    state = load_state(cfg)
    rec = state["papers"][key]
    existing: dict[str, str] = rec.setdefault("zotero_annotations", {})
    doc = pymupdf.open(_pdf_path(cfg, key))
    created = updated = 0
    for i, plan in enumerate(plans):
        page_height = doc[plan.page - 1].rect.height
        payload = {
            "itemType": "annotation",
            "parentItem": pdf_key,
            "annotationType": "highlight",
            "annotationText": plan.text[:4000],
            "annotationComment": plan.comment,
            "annotationColor": colors[i],
            "annotationPageLabel": str(plan.page),
            "annotationSortIndex": _sort_index(plan.page, plan.rects, page_height),
            "annotationPosition": json.dumps({"pageIndex": plan.page - 1, "rects": plan.rects}),
            "tags": [{"tag": "paperread"}],
        }
        note_key = existing.get(plan.block_id)
        try:
            if note_key and not force:
                item = writer._request("GET", f"/users/0/items/{note_key}").json()
                version = item.get("version")
                body: dict = {"annotationComment": plan.comment, "version": version}
                if recolor:
                    body["annotationColor"] = colors[i]
                r = writer._request("PATCH", f"/users/0/items/{note_key}", json=body)
                if r.status_code >= 400:
                    raise ZoteroWriteError(f"HTTP {r.status_code}: {r.text[:200]}")
                updated += 1
                continue
            r = writer._request("POST", "/users/0/items", json=[payload])
            if r.status_code >= 400:
                raise ZoteroWriteError(f"HTTP {r.status_code}: {r.text[:200]}")
            data = r.json()
            result = data.get("success") or data.get("successful") or {}
            value = result.get("0")
            if isinstance(value, dict):
                value = value.get("key")
            if not value:
                raise ZoteroWriteError(f"响应异常：{data}")
            existing[plan.block_id] = str(value)
            created += 1
        except ZoteroWriteError:
            raise
    save_json(cfg.state_json, state)
    return created, updated
