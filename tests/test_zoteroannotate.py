"""note.md -> Zotero 注释计划的基础测试。"""
import pymupdf

from paperread.zoteroannotate import (
    COLOR_PALETTE,
    _sort_index,
    block_rects,
    color_sequence,
    parse_note_comments,
)


def test_parse_note_comments_links_and_bullets():
    md = """---
title: T
---

# 标题

正文第一段，见 [↓原文](translated.md#^p3)。

- 要点一（[↓原文](translated.md#^p4)）
- 没有锚点的一条

| 表 | 值 |
|---|---|
| a | b |

另一个段落 [↓原文](translated.md#^p5) 和 [↓原文](translated.md#^p6)。
"""
    items = parse_note_comments(md)
    assert len(items) == 3
    assert items[0].anchors == ["p3"]
    assert "正文第一段" in items[0].text
    assert "↓原文" not in items[0].text
    assert items[1].anchors == ["p4"]
    assert items[2].anchors == ["p5", "p6"]


def test_block_rects_uses_pdf_bottom_left_coordinates():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=792)
    text = "Long sequence training requires fitting lengthy computation graphs and activations"
    page.insert_text((72, 100), text, fontsize=11)
    rects = block_rects(doc, 1, text)
    assert rects
    y0, y1 = rects[0][1], rects[0][3]
    assert y0 < y1  # 左下原点：底边 y 小于顶边 y
    assert abs(y1 - (792 - 90)) < 12  # 文本基线 100 附近翻转


def test_sort_index_format():
    assert _sort_index(3, [[0, 100, 10, 110]], 792) == "00002|000000|00682"


def test_color_sequence_fixed_and_random():
    assert color_sequence("#123456", 3) == ["#123456", "#123456", "#123456"]
    seq = color_sequence(None, 20)
    assert len(seq) == 20
    assert all(c in COLOR_PALETTE for c in seq)
    assert set(seq[:8]) == set(COLOR_PALETTE)  # 一轮覆盖全部颜色
    assert all(seq[i] != seq[i + 1] for i in range(len(seq) - 1))  # 相邻不重复
