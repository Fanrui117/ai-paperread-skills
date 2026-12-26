"""CLI 工作流回归：doctor 可选检查、add/collect 刷新 library.json 的时机。"""
import json
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from paperread import cli
from paperread.config import Config
from paperread.search import Candidate
from paperread.zotero import Attachment, Collection, Paper, ZoteroLibrary


def _pdf_attachment(tmp_path: Path, name: str, item_id: int, key: str) -> Attachment:
    pdf = tmp_path / name
    pdf.write_bytes(b"%PDF-1.4\n" + name.encode() + b"\n")
    st = pdf.stat()
    return Attachment(item_id, key, "application/pdf", pdf, st.st_size, st.st_mtime)


def test_doctor_mineru_key_optional(tmp_path, monkeypatch, capsys):
    zdir = tmp_path / "zotero"
    zdir.mkdir()
    (zdir / "zotero.sqlite").write_bytes(b"")
    settings = tmp_path / "settings.toml"
    settings.write_text("", encoding="utf-8")
    cfg = Config(
        vault_root=tmp_path / "vault",
        zotero_data_dir=zdir,
        translate_provider="agent",
        mineru_api_key="",
        source_path=settings,
    )

    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", offline)

    rc = cli.cmd_doctor(cfg, SimpleNamespace())
    out = capsys.readouterr().out
    assert rc == 0
    assert "[WARN] MinerU key（可选）" in out
    assert "[FAIL] MinerU" not in out

    cfg.mineru_api_key = "token"
    rc = cli.cmd_doctor(cfg, SimpleNamespace())
    out = capsys.readouterr().out
    assert rc == 0
    assert "MinerU key（可选） — 已配置" in out


def test_add_refreshes_snapshot_without_creating_other_dirs(tmp_path, monkeypatch):
    pdf_a = _pdf_attachment(tmp_path, "a.pdf", 10, "ATTAAAAA")
    pdf_b = _pdf_attachment(tmp_path, "b.pdf", 20, "ATTBBBBB")
    lib = ZoteroLibrary(
        data_dir=tmp_path,
        collections={1: Collection(1, "COLL0001", "Robotics", None, ("Robotics",))},
        papers=[
            Paper(
                item_id=1, key="AAAA1111", item_type="preprint",
                title="Alpha: A Paper", creators=["Doe, Jane"], abstract="Alpha abstract",
                date="2024", collection_ids=[1], attachments=[pdf_a],
            ),
            Paper(
                item_id=2, key="BBBB2222", item_type="preprint",
                title="Beta Paper", collection_ids=[1], attachments=[pdf_b],
            ),
        ],
    )
    monkeypatch.setattr(cli, "load_library_auto", lambda cfg: lib)
    cfg = Config(vault_root=tmp_path / "vault", zotero_data_dir=tmp_path)
    args = SimpleNamespace(query="AAAA1111", run=False, backend=None, dry_run=False, formulas=False)

    assert cli.cmd_add(cfg, args) == 0

    snap = json.loads(cfg.library_json.read_text(encoding="utf-8"))
    assert {p["key"] for p in snap["papers"]} == {"AAAA1111", "BBBB2222"}
    assert snap["stats"]["papers"] == 2

    state = json.loads(cfg.state_json.read_text(encoding="utf-8"))
    assert "AAAA1111" in state["papers"]
    assert "BBBB2222" not in state["papers"]  # 只为指定论文登记 state / 建目录
    assert not any(p.name.endswith("-BBBB2222") for p in cfg.library_root.rglob("*"))

    # 目录已存在时再次 add，也应刷新快照里的最新元数据
    lib.papers[0].abstract = "Updated abstract"
    assert cli.cmd_add(cfg, args) == 0
    snap2 = json.loads(cfg.library_json.read_text(encoding="utf-8"))
    pa = next(p for p in snap2["papers"] if p["key"] == "AAAA1111")
    assert pa["abstract"] == "Updated abstract"


def test_collect_refreshes_snapshot_before_pipeline(tmp_path, monkeypatch):
    pdf_c = _pdf_attachment(tmp_path, "c.pdf", 30, "ATTCCCCC")
    paper_c = Paper(
        item_id=3, key="CCCC3333", item_type="preprint",
        title="Gamma Paper", collection_ids=[], attachments=[pdf_c],
    )
    lib = ZoteroLibrary(data_dir=tmp_path, collections={}, papers=[paper_c])
    cfg = Config(vault_root=tmp_path / "vault", zotero_data_dir=tmp_path)

    fake_cand = SimpleNamespace(title="Gamma Paper", to_meta=lambda: {"title": "Gamma Paper"})
    monkeypatch.setattr(Candidate, "from_dict", classmethod(lambda cls, d: fake_cand))
    monkeypatch.setattr("paperread.ingest.ingest_metadata", lambda cfg, meta, collection=None: ("CCCC3333", None))
    monkeypatch.setattr("paperread.ingest.resolve_one", lambda lib, q: (paper_c, [paper_c]))
    monkeypatch.setattr(cli, "load_library_auto", lambda cfg: lib)

    seen = {}

    def fake_pipeline(cfg, key, **kwargs):
        snap = json.loads(cfg.library_json.read_text(encoding="utf-8"))
        state = json.loads(cfg.state_json.read_text(encoding="utf-8"))
        seen[key] = {
            "in_library_json": key in {p["key"] for p in snap["papers"]},
            "in_state": key in state["papers"],
        }
        return 0

    monkeypatch.setattr(cli, "_pipeline_one", fake_pipeline)

    search_file = tmp_path / "search.json"
    search_file.write_text(json.dumps({"candidates": [{"title": "Gamma Paper"}]}), encoding="utf-8")
    args = SimpleNamespace(
        file=str(search_file), indices=None, limit=5, collection=None,
        run=True, dry_run=False, backend=None, formulas=False,
    )

    assert cli.cmd_collect(cfg, args) == 0
    assert seen == {"CCCC3333": {"in_library_json": True, "in_state": True}}


def test_collect_partial_failure_returns_nonzero(tmp_path, monkeypatch):
    cfg = Config(vault_root=tmp_path / "vault", zotero_data_dir=tmp_path)

    def fake_cand(title):
        return SimpleNamespace(title=title, to_meta=lambda: {"title": title})

    monkeypatch.setattr(
        Candidate, "from_dict",
        classmethod(lambda cls, d: fake_cand(d["title"])),
    )

    def fake_ingest(cfg, meta, collection=None):
        if meta["title"] == "Bad":
            raise RuntimeError("connector offline")
        return "DDDD4444", None

    monkeypatch.setattr("paperread.ingest.ingest_metadata", fake_ingest)
    lib = ZoteroLibrary(data_dir=tmp_path, collections={}, papers=[])
    monkeypatch.setattr(cli, "load_library_auto", lambda cfg: lib)

    search_file = tmp_path / "search.json"
    search_file.write_text(json.dumps({"candidates": [{"title": "Good"}, {"title": "Bad"}]}), encoding="utf-8")
    args = SimpleNamespace(
        file=str(search_file), indices=None, limit=5, collection=None,
        run=False, dry_run=False, backend=None, formulas=False,
    )

    assert cli.cmd_collect(cfg, args) == 1  # 继续完成 Good 的入库，但报告部分失败
    non_state_entries = [p for p in cfg.library_root.iterdir() if p.name != ".paperread"]
    assert non_state_entries == []  # 不加 --run 不建论文目录（只写 .paperread/library.json）

    # run=True 时流水线抛异常也应计入失败、继续后续 key，并最终返回非零（而不是 traceback 中断）
    calls = []

    def boom_pipeline(cfg, key, **kwargs):
        calls.append(key)
        raise RuntimeError("extract failed")

    monkeypatch.setattr(cli, "_pipeline_one", boom_pipeline)
    monkeypatch.setattr("paperread.ingest.resolve_one", lambda lib, q: (SimpleNamespace(key=q), []))
    args.run = True
    assert cli.cmd_collect(cfg, args) == 1
    assert calls == ["DDDD4444"]  # Bad 入库失败未进流水线，Good 进流水线失败后命令返回 1
