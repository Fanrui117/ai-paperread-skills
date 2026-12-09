"""把 Obsidian 笔记推进 Zotero 的「笔记」栏（子笔记）。

只依赖 Zotero 10+ 的本地 API（http://127.0.0.1:23119/api）：
  POST /local/authorize  -> 弹窗授权，得到本地 API key（选 Always Allow 可复用）
  POST /users/0/items    -> 创建 itemType=note 的子笔记
  PATCH /users/0/items/<noteKey> -> 更新已有笔记

笔记内容是 HTML（Zotero 专用 schema），这里负责把 note.md 转过去：
  - 标题 / 段落 / 列表 / 引用 / 代码块 / 表格 / 公式
  - [↓原文](translated.md#^pN) -> zotero://open-pdf/library/items/<PDF附件>?page=N
  - 跨论文 ../PaperB-KEY/note.md -> zotero://select/library/items/KEY
  - 图片暂以文字占位（Zotero 内嵌图片需要附件上传，见 --images 未来项）
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from .config import Config
from .plan import load_json, load_state, save_json

NOTE_TAG = "paperread"
KEY_FILE = "zotero_local_key.json"


class ZoteroWriteError(RuntimeError):
    """本地 API 写入失败（未授权、Zotero 版本过低等）。"""


# ---------------- Markdown -> Zotero note HTML ----------------


def _strip_frontmatter(md: str) -> str:
    if md.startswith("---"):
        end = md.find("\n---", 3)
        if end != -1:
            return md[end + 4 :].lstrip("\n")
    return md


def _key_from_folder(target: str) -> str | None:
    m = re.search(r"\.\./[^/]*?-([A-Z0-9]{8})/", target)
    return m.group(1) if m else None


def _resolve_link(target: str, page_map: dict[str, int], pdf_key: str | None) -> str | None:
    target = target.strip()
    if target.startswith(("http://", "https://")):
        return target
    m = re.search(r"translated\.md#\^([A-Za-z0-9]+)", target)
    if m and pdf_key:
        page = page_map.get(m.group(1))
        if page:
            return f"zotero://open-pdf/library/items/{pdf_key}?page={page}"
    if target.startswith("translated.md") and pdf_key:
        return f"zotero://open-pdf/library/items/{pdf_key}"
    key = _key_from_folder(target)
    if key:
        return f"zotero://select/library/items/{key}"
    return None


def _inline(text: str, page_map: dict[str, int], pdf_key: str | None) -> str:
    # 图片：Zotero 笔记里不能直接引用 Obsidian 相对路径，先文字占位
    text = re.sub(
        r"!\[[^\]]*\]\(([^)]+)\)",
        lambda m: f"[图：{Path(m.group(1)).name}]",
        text,
    )

    def link(m: re.Match) -> str:
        label, target = m.group(1), m.group(2)
        href = _resolve_link(target, page_map, pdf_key)
        return f'<a href="{href}">{label}</a>' if href else label

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"(?<![A-Za-z0-9])_([^_\n]+)_(?![A-Za-z0-9])", r"<em>\1</em>", text)
    text = re.sub(
        r"(?<!\$)\$([^$\n]+)\$(?!\$)",
        lambda m: f'<span class="math">${m.group(1)}$</span>',
        text,
    )
    return text.strip()


def _table(lines: list[str], page_map: dict[str, int], pdf_key: str | None) -> str:
    rows = []
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue  # 分隔行
        rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    out = ["<table><tbody>"]
    for idx, row in enumerate(rows):
        row = row + [""] * (width - len(row))
        tag = "th" if idx == 0 else "td"
        cells = "".join(f"<{tag}>{_inline(c, page_map, pdf_key)}</{tag}>" for c in row)
        out.append(f"<tr>{cells}</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def md_to_zotero_html(md: str, *, page_map: dict[str, int] | None = None, pdf_key: str | None = None) -> str:
    """把 note.md 转成 Zotero 笔记 HTML（data-schema-version=9 包裹）。"""
    page_map = page_map or {}
    lines = _strip_frontmatter(md).splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if s.startswith("```"):
            i += 1
            code: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + "\n".join(code).replace("&", "&amp;").replace("<", "&lt;") + "</code></pre>")
            continue
        if s.startswith("$$"):
            body = s[2:]
            if body.endswith("$$"):
                body = body[:-2]
                i += 1
            else:
                i += 1
                parts = [body]
                while i < len(lines) and not lines[i].strip().endswith("$$"):
                    parts.append(lines[i])
                    i += 1
                if i < len(lines):
                    parts.append(lines[i].strip()[:-2])
                    i += 1
                body = "\n".join(parts)
            out.append(f'<pre class="math">$${body.strip()}$$</pre>')
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            level = len(m.group(1))
            out.append(f"<h{level}>{_inline(m.group(2), page_map, pdf_key)}</h{level}>")
            i += 1
            continue
        if s.startswith("|"):
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i].strip())
                i += 1
            out.append(_table(block, page_map, pdf_key))
            continue
        if s.startswith(">"):
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append("<blockquote>" + "".join(f"<p>{_inline(q, page_map, pdf_key)}</p>" for q in quote) + "</blockquote>")
            continue
        m = re.match(r"^([-*])\s+(.*)$", s)
        if m:
            items = []
            while i < len(lines):
                mm = re.match(r"^\s*([-*])\s+(.*)$", lines[i])
                if not mm:
                    break
                items.append(f"<li>{_inline(mm.group(2), page_map, pdf_key)}</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        m = re.match(r"^\d+[.)]\s+(.*)$", s)
        if m:
            items = []
            while i < len(lines):
                mm = re.match(r"^\s*\d+[.)]\s+(.*)$", lines[i])
                if not mm:
                    break
                items.append(f"<li>{_inline(mm.group(1), page_map, pdf_key)}</li>")
                i += 1
            out.append("<ol>" + "".join(items) + "</ol>")
            continue
        para = [s]
        i += 1
        while i < len(lines):
            t = lines[i].strip()
            if not t or re.match(r"^(#{1,6}\s|[-*]\s|\d+[.)]\s|\||>|```|\$\$)", t):
                break
            para.append(t)
            i += 1
        out.append("<p>" + "<br>".join(_inline(p, page_map, pdf_key) for p in para) + "</p>")

    body = "\n".join(x for x in out if x)
    return f'<div data-schema-version="9">{body}</div>'


# ---------------- Zotero 本地 API 写入 ----------------


@dataclass
class PushResult:
    note_key: str
    action: str  # created / updated
    html_len: int
    html: str = ""


class ZoteroWriter:
    def __init__(self, cfg: Config, *, app_name: str = "paperread"):
        self.cfg = cfg
        self.app_name = app_name
        self.base = cfg.local_api.rstrip("/")
        self._server_id: str | None = None

    def _client(self, timeout: float = 30.0) -> httpx.Client:
        return httpx.Client(base_url=self.base, timeout=timeout, trust_env=False)

    def _key_file(self) -> Path:
        return self.cfg.state_dir / KEY_FILE

    def server_id(self) -> str:
        if self._server_id:
            return self._server_id
        try:
            with self._client(5) as c:
                r = c.get("/")
        except Exception as exc:  # noqa: BLE001
            raise ZoteroWriteError(f"Zotero 未运行：{exc}") from exc
        sid = r.headers.get("Zotero-Server-ID")
        if not sid:
            raise ZoteroWriteError("Zotero 版本过低（需要 Zotero 10+ 才支持本地写操作）")
        self._server_id = sid
        return sid

    def _load_key(self) -> dict | None:
        try:
            data = json.loads(self._key_file().read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None
        if data.get("server_id") != self.server_id():
            return None
        return data

    def authorize(self) -> str:
        sid = self.server_id()
        print("[zotero] 请在 Zotero 弹窗中允许写入（建议选「Always Allow」）…")
        with self._client(120) as c:
            r = c.post("/local/authorize", json={"appName": self.app_name}, headers={"Zotero-Server-ID": sid})
        if r.status_code == 403:
            raise ZoteroWriteError("授权被拒绝：请在 Zotero 中允许 paperread 写入")
        if r.status_code == 429:
            raise ZoteroWriteError("授权请求过于频繁，请稍后再试")
        r.raise_for_status()
        data = r.json()
        key = data.get("key")
        if not key:
            raise ZoteroWriteError(f"授权响应异常：{data}")
        save_json(self._key_file(), {"server_id": sid, "key": key, "remember": bool(data.get("remember")), "app": self.app_name})
        return key

    def key(self) -> str:
        data = self._load_key()
        if data and data.get("key"):
            return str(data["key"])
        return self.authorize()

    def _headers(self) -> dict[str, str]:
        return {"Zotero-Server-ID": self.server_id(), "Zotero-API-Key": self.key()}

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        with self._client() as c:
            r = c.request(method, path, headers=self._headers(), **kwargs)
            if r.status_code == 401:
                # 单次授权 key 已用完：重新授权后重试一次
                self.authorize()
                r = c.request(method, path, headers=self._headers(), **kwargs)
        return r

    def children(self, item_key: str) -> list[dict]:
        with self._client() as c:
            r = c.get(f"/users/0/items/{item_key}/children", params={"format": "json"})
        r.raise_for_status()
        return r.json()

    def pdf_key(self, paper_key: str) -> str | None:
        try:
            for it in self.children(paper_key):
                data = it.get("data", {})
                if data.get("itemType") == "attachment" and data.get("contentType") == "application/pdf":
                    return str(data.get("key"))
        except Exception:  # noqa: BLE001
            return None
        return None

    def note_keys(self, paper_key: str) -> dict[str, str]:
        out = {}
        for it in self.children(paper_key):
            data = it.get("data", {})
            if data.get("itemType") != "note":
                continue
            tags = {t.get("tag") for t in data.get("tags", []) if isinstance(t, dict)}
            if NOTE_TAG in tags:
                out[str(data.get("key"))] = data.get("note") or ""
        return out

    def create_note(self, paper_key: str, html: str) -> str:
        payload = [
            {
                "itemType": "note",
                "parentItem": paper_key,
                "note": html,
                "tags": [{"tag": NOTE_TAG}],
            }
        ]
        r = self._request("POST", "/users/0/items", json=payload)
        if r.status_code >= 400:
            raise ZoteroWriteError(f"创建笔记失败 HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        result = data.get("success") or data.get("successful") or {}
        value = result.get("0")
        if isinstance(value, dict):
            value = value.get("key")
        if not value:
            raise ZoteroWriteError(f"创建笔记响应异常：{data}")
        return str(value)

    def update_note(self, note_key: str, html: str) -> None:
        with self._client() as c:
            r = c.get(f"/users/0/items/{note_key}", params={"format": "json"})
        if r.status_code == 404:
            raise ZoteroWriteError(f"笔记 {note_key} 不存在（可能已被删除）")
        r.raise_for_status()
        version = r.json().get("version") or r.json().get("data", {}).get("version")
        r = self._request("PATCH", f"/users/0/items/{note_key}", json={"note": html, "version": version})
        if r.status_code >= 400:
            raise ZoteroWriteError(f"更新笔记失败 HTTP {r.status_code}: {r.text[:300]}")


def _page_map(cfg: Config, key: str) -> dict[str, int]:
    work = cfg.state_dir / "work" / key / "blocks.json"
    if not work.is_file():
        return {}
    blocks = (load_json(work, {}) or {}).get("blocks", [])
    return {b["id"]: int(b.get("page") or 0) for b in blocks if b.get("id") and b.get("page")}


def push_note(
    cfg: Config,
    key: str,
    *,
    filename: str = "note.md",
    dry_run: bool = False,
    force: bool = False,
) -> PushResult:
    state = load_state(cfg)
    rec = state.get("papers", {}).get(key)
    if not rec or not rec.get("dir"):
        raise ZoteroWriteError(f"{key} 没有目录记录，先跑 scan/plan")
    path = cfg.library_root / rec["dir"] / filename
    if not path.is_file():
        raise ZoteroWriteError(f"找不到笔记文件：{path}")

    writer = ZoteroWriter(cfg)
    pdf_key = writer.pdf_key(key) if not dry_run else None
    if dry_run:
        # 干跑时用只读接口拿 PDF key（无需授权）
        try:
            with writer._client(5) as c:  # noqa: SLF001
                r = c.get(f"/users/0/items/{key}/children", params={"format": "json"})
                for it in r.json():
                    d = it.get("data", {})
                    if d.get("itemType") == "attachment" and d.get("contentType") == "application/pdf":
                        pdf_key = d.get("key")
                        break
        except Exception:  # noqa: BLE001
            pdf_key = None

    html = md_to_zotero_html(path.read_text(encoding="utf-8"), page_map=_page_map(cfg, key), pdf_key=pdf_key)
    if dry_run:
        return PushResult(note_key="(dry-run)", action=f"dry-run:{len(html)}", html_len=len(html), html=html)

    notes = rec.setdefault("zotero_notes", {})
    note_key = notes.get(filename)
    if note_key and not force:
        try:
            writer.update_note(note_key, html)
            return PushResult(str(note_key), "updated", len(html), html)
        except ZoteroWriteError:
            note_key = None
    note_key = writer.create_note(key, html)
    notes[filename] = note_key
    save_json(cfg.state_json, state)
    return PushResult(note_key, "created", len(html), html)
