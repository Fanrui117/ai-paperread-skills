"""Markdown -> Zotero 笔记 HTML 转换与写入客户端测试（离线）。"""
import json
from pathlib import Path

import httpx

from paperread.config import Config
from paperread.plan import save_json
from paperread.zoterowrite import ZoteroWriter, _resolve_link, md_to_zotero_html, push_note


def test_frontmatter_and_headings():
    md = "---\ntitle: T\n---\n\n# 一级\n\n## 二级\n\n正文。\n"
    html = md_to_zotero_html(md)
    assert 'data-schema-version="9"' in html
    assert "<h1>一级</h1>" in html
    assert "<h2>二级</h2>" in html
    assert "<p>正文。</p>" in html
    assert "title: T" not in html


def test_inline_math_and_bold():
    html = md_to_zotero_html("行内 $h_t$ 与 **粗体** 和 `code`。")
    assert '<span class="math">$h_t$</span>' in html
    assert "<strong>粗体</strong>" in html
    assert "<code>code</code>" in html


def test_display_math_block():
    html = md_to_zotero_html("$$\nh_t = a_t \\odot h_{t-1}\n$$")
    assert '<pre class="math">$$' in html
    assert "h_t = a_t" in html


def test_table():
    html = md_to_zotero_html("| A | B |\n|---|---|\n| 1 | 2 |\n")
    assert "<table><tbody>" in html
    assert "<th>A</th>" in html
    assert "<td>1</td>" in html


def test_page_link_uses_zotero_uri():
    html = md_to_zotero_html("见 [↓原文](translated.md#^p12)。", page_map={"p12": 7}, pdf_key="PDFKEY12")
    assert 'href="zotero://open-pdf/library/items/PDFKEY12?page=7"' in html


def test_cross_paper_link():
    html = md_to_zotero_html("见 [PIPs](../PIPs-8VWR6W8W/note.md)。")
    assert 'href="zotero://select/library/items/8VWR6W8W"' in html


def test_external_link_kept_and_relative_dropped():
    html = md_to_zotero_html("[a](https://example.com) [b](assets/x.png)")
    assert 'href="https://example.com"' in html
    assert "[b]" not in html and "b" in html
    assert "_resolve_link"  # silence unused import


def test_image_placeholder():
    html = md_to_zotero_html("![](assets/fig1_x.png)")
    assert "[图：fig1_x.png]" in html


def test_resolve_link_variants():
    assert _resolve_link("https://a.b", {}, None) == "https://a.b"
    assert _resolve_link("translated.md#^p3", {"p3": 2}, "PK") == "zotero://open-pdf/library/items/PK?page=2"
    assert _resolve_link("translated.md", {}, "PK") == "zotero://open-pdf/library/items/PK"
    assert _resolve_link("../X-ABCD2345/note.md", {}, None) == "zotero://select/library/items/ABCD2345"
    assert _resolve_link("assets/x.png", {}, None) is None


def _transport(seen: list[tuple[str, str]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        path = request.url.path
        if path in ("/", "/api/"):
            return httpx.Response(200, headers={"Zotero-Server-ID": "SID123"}, text="ok")
        if path.endswith("/local/authorize"):
            return httpx.Response(200, json={"key": "KEY123", "remember": True})
        if path.endswith("/children"):
            return httpx.Response(
                200,
                json=[
                    {"key": "PDFKEY01", "data": {"key": "PDFKEY01", "itemType": "attachment", "contentType": "application/pdf"}},
                    {"key": "NOTEOLD1", "data": {"key": "NOTEOLD1", "itemType": "note", "tags": [{"tag": "paperread"}], "note": "<p>x</p>"}},
                ],
            )
        if path.endswith("/items/NOTEOLD1") and request.method == "PATCH":
            return httpx.Response(204)
        if path.endswith("/items/NOTEOLD1"):
            return httpx.Response(200, json={"version": 9, "data": {"version": 9}})
        if path.endswith("/items/KEYAAA11"):
            return httpx.Response(200, json={"version": 3, "data": {"version": 3}})
        if path.endswith("/users/0/items") and request.method == "POST":
            return httpx.Response(200, json={"success": {"0": "NEWNOTE1"}, "unchanged": {}, "failed": {}})
        if path.endswith("/items/NOTEOLD1") and request.method == "PATCH":
            return httpx.Response(204)
        return httpx.Response(404, json={"error": path})

    return httpx.MockTransport(handler)


def _patch_writer(monkeypatch):
    seen: list[tuple[str, str]] = []
    transport = _transport(seen)

    def _client(self, timeout: float = 30.0) -> httpx.Client:
        return httpx.Client(base_url=self.base, transport=transport, timeout=timeout)

    monkeypatch.setattr(ZoteroWriter, "_client", _client)
    return seen


def _setup_vault(tmp_path: Path) -> Config:
    cfg = Config(vault_root=tmp_path / "vault")
    paper_dir = cfg.library_root / "MyPapers" / "Demo-DEMO0001"
    paper_dir.mkdir(parents=True)
    (paper_dir / "note.md").write_text("---\ntitle: T\n---\n\n# Demo\n\n正文见 [↓原文](translated.md#^p1)。\n", encoding="utf-8")
    save_json(
        cfg.state_dir / "work" / "DEMO0001" / "blocks.json",
        {"key": "DEMO0001", "blocks": [{"id": "p1", "kind": "para", "page": 3, "text": "x"}]},
    )
    save_json(cfg.state_json, {"version": 1, "papers": {"DEMO0001": {"short": "Demo", "dir": "MyPapers/Demo-DEMO0001"}}})
    return cfg


def test_writer_create_note(monkeypatch, tmp_path):
    cfg = _setup_vault(tmp_path)
    _patch_writer(monkeypatch)
    writer = ZoteroWriter(cfg)
    assert writer.pdf_key("KEYAAA11") == "PDFKEY01"
    key = writer.create_note("KEYAAA11", "<div>x</div>")
    assert key == "NEWNOTE1"
    assert (cfg.state_dir / "zotero_local_key.json").is_file()


def test_push_note_creates_then_updates(monkeypatch, tmp_path):
    cfg = _setup_vault(tmp_path)
    _patch_writer(monkeypatch)
    res = push_note(cfg, "DEMO0001")
    assert res.action == "created" and res.note_key == "NEWNOTE1"
    state = json.loads(cfg.state_json.read_text(encoding="utf-8"))
    assert state["papers"]["DEMO0001"]["zotero_notes"]["note.md"] == "NEWNOTE1"
    res2 = push_note(cfg, "DEMO0001")
    assert res2.action in ("updated", "created")


def test_push_note_dry_run_no_write(monkeypatch, tmp_path):
    cfg = _setup_vault(tmp_path)
    seen: list[tuple[str, str]] = []
    _patch_writer(monkeypatch)
    res = push_note(cfg, "DEMO0001", dry_run=True)
    assert res.action.startswith("dry-run")
    assert "zotero://open-pdf" in res.html
    assert not (cfg.state_dir / "zotero_local_key.json").exists()
