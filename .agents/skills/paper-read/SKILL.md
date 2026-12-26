---
name: paper-read
description: 用 paperread CLI 把 Zotero 论文转成 Obsidian 论文笔记库（扫描→规划→抽取→翻译→精读笔记→校验）。当用户要处理/阅读/同步某篇论文、生成中英对照全文或精读笔记时使用。
whenToUse: 用户提到 Zotero 论文、Obsidian 论文笔记、全文翻译、精读笔记、论文库同步时。
---

# PaperRead：Zotero → Obsidian 论文流水线

## 环境与边界

- 项目根：本仓库根目录（所有命令在此执行）
  - Windows：`.venv\Scripts\paperread.exe`；macOS/Linux：`.venv/bin/paperread`
- 配置：`config/settings.toml`（vault 路径、Zotero 路径、API key 都在这里；没有就 `paperread init`）
- vault 写边界：常规流水线只写 `[vault].root` 指定的目录（默认 `~/PaperNotes`），不要写到 vault 之外（用户显式指定 `--html-out` 等导出路径除外）
- **Zotero 写边界**：绝不直接修改 `zotero.sqlite` 或 `[zotero].data_dir` 下的文件；`ingest` / `collect` / `pushnote` / `annotate` 会写 Zotero，执行前需确认用户确实要求写入

## 目录约定

```
<vault>/<集合>/<简称>-<ZoteroKey>/
├── note.md       # 精读笔记
├── summary.md    # 一页速览
├── translated.md # 中英对照全文（段末 ^pN 锚点）
├── src.md        # 英文源（翻译输入）
└── assets/       # 图片（figN_*.png / eqN_*.png / imgNNN.jpg）
```

## 命令

| 命令 | 作用 |
|---|---|
| `paperread init` | 生成 `config/settings.toml` 与 vault 目录 |
| `paperread doctor` | 环境自检（配置 / Zotero / vault / key / 依赖） |
| `paperread scan` | 只读扫描 Zotero → `vault/.paperread/library.json` + 摘要 |
| `paperread find <query>` | 只读查找：key / 标题片段 / DOI / 作者 |
| `paperread search <query> [--limit] [--source]` | 在线检索 arXiv/Crossref 候选（不写库，存 JSON） |
| `paperread collect <search.json> [--indices] [--collection] [--run]` | 候选批量入库 Zotero 并刷新 `library.json`；不加 `--run` 只入库不建目录，`--run` 才建目录并跑流水线 |
| `paperread add <query> [--run]` | 单篇：只建这一篇目录并刷新 `library.json`；`--run` 直接跑流水线（默认 `agent` provider 下只产英文稿） |
| `paperread ingest <arxiv\|doi\|url> [--collection] [--pdf] [--no-process] [--run]` | 写入 Zotero 并默认建该篇目录（`--no-process` 不建）；`--run` 接着跑流水线（默认 `agent` 下先产英文稿） |
| `paperread plan` | 目录规划预览；`--apply` 创建目录并写 state |
| `paperread extract <key> [--force] [--backend mineru]` | PDF → `src.md` + `assets/` + blocks.json；`--backend mineru` 用云端 API（LaTeX 公式 + HTML 表格） |
| `paperread translate <key> [--dry-run] [--provider deepseek\|baidu\|agent] [--main-only]` | 生成中英对照 `translated.md`（裸 `--provider agent` 须配合 `--emit-tasks` / `--import-json` / `--dry-run`） |
| `paperread translate <key> --emit-tasks` | 导出待翻译块（`work/<key>/translate_tasks/partNN.json`） |
| `paperread translate <key> --provider agent --import-json <file>` | 导入 agent 译文 `{block_id: 中文}` 并渲染全文（不调用外部 API） |
| `paperread packet <key>` | 写作包（大纲+锚点+图清单+摘要）→ `vault/.paperread/packets/<key>.md` |
| `paperread formulas <key> --emit-tasks` | 导出待识别公式（`assets/eq*.png` + 短宽条图 → LaTeX 任务） |
| `paperread formulas <key> --import-json <f>` | 导入 `{block_id: latex}`，原地替换公式并重渲染 `translated.md`（保留锚点） |
| `paperread tables <key>` | 用 MinerU 的 HTML 表格升级管道表格（保留 rowspan/colspan 与锚点），自动转成 Markdown 表格（Obsidian 表格内 `$...$` 才能渲染） |
| `paperread tables <key> --emit-tasks` | 导出疑似「表头被拍平」的表格（含页图），agent 看原页后 `--import-json` 写回正确表格 |
| `paperread tables <key> --import-json <f>` | 手工/agent 提供 `{block_id: 表格文本}` 并重渲染 |
| `paperread fixsrc <key> --import-json <f>` | 修正被 PDF 抽取破坏的源段落：`{block_id: {src, zh}}`，自动重映射译文缓存 |
| `paperread notesync <key> \| --all [--dry-run]` | 把笔记里已升级为 LaTeX 的公式图替换成 `$$...$$`（其它图保留） |
| `paperread imggrid <key> --emit-tasks \| --import-json <f>` | 同图多裁片排版：导出图片组+页图，agent 看原图决定并排/竖排/自定义 |
| `paperread pushnote <key> [--file note.md] [--dry-run] [--force]` | 把笔记内容写入 Zotero 该论文的「笔记」栏（Zotero 10+；页链接跳 PDF） |
| `paperread annotate <key> [--dry-run] [--limit N] [--force] [--color #hex] [--recolor]` | 把 note.md 的批注写成 Zotero PDF 高亮注释（左侧注释栏；默认随机配色） |
| `paperread page <key> <page>` | 把 PDF 某页渲染成 PNG（`work/<key>/pages/pNNN.png`），供 agent 核对公式/表格 |
| `paperread verify <key> \| --all` | 校验链接/锚点/图片/frontmatter/引文 |
| `paperread audit` | 审计库：可用 / 缺 PDF / 孤儿 / 已忽略 |
| `paperread run <key> \| --collection X` | extract → translate → packet 一条龙 |
| `paperread index` | 生成 vault 根目录 `_索引.md` |
| `paperread status` | vault 覆盖率（F/f/N/S） |

## 单篇标准流程

1. **定位论文**：`paperread find <关键词/DOI/key>`（只读）；找不到时让用户先入库（浏览器插件或 `paperread ingest`）。
2. **建目录并刷新快照**：`paperread add <key>`（只建这一篇目录，同时刷新 `library.json`；即使目录已存在也会刷新元数据）。
3. **抽取**：`paperread extract <key>`；抽查 `assets/fig1_*` 是否切对。
3.5 **公式升级（标准步骤）**：`paperread formulas <key> --emit-tasks` → 逐张看公式图识别 → 写 `{block_id: latex}` → `--import-json` 替换。（`extract --backend mineru` 解析的论文自带 LaTeX，可跳过）
4. **翻译（agent 工作流，推荐）**：
   - `paperread translate <key> --emit-tasks` 导出待译块；
   - 逐块翻译成中文，写 `{"<block_id>": "<中文>"}` JSON（标题不带 `##` 前缀，公式/术语原样保留）；
   - `paperread translate <key> --import-json <file>` 渲染 `translated.md`（导入分支自动使用 agent 缓存）。
5. **写作包与写笔记**：`paperread packet <key>`（确保在翻译/公式升级之后重新生成写作包）→ 读 `templates/note-template.md` 与写作包，写 `note.md` 和 `summary.md`。
6. **笔记同步**：`paperread notesync <key>`（把笔记里已由 `formulas` 识别过的公式图换成 LaTeX）。
7. **校验**：`paperread verify <key>`（需 0 error，WARN 逐条确认），并确认 `translated.md` 已包含中文译文再交付。
8. **推进 Zotero（可选）**：`paperread pushnote <key>`（整篇笔记写入 Zotero 笔记栏）；`paperread annotate <key>`（把笔记批注写成 PDF 左侧高亮注释，先 `--dry-run` 看计划）。

> 全库场景（首次建库/批量）：`paperread scan` → `paperread plan --apply` → `paperread status`。

## 按主题找论文并整理

用户说「帮我找 xxx 主题的论文，入库并整理」时：

1. **检索**：`paperread search "<主题>" --limit 10`，把候选列表（标题/年份/arXiv ID/DOI）给用户确认；用户没指定就取前 3–5 篇。
2. **入库**：`paperread collect <search.json> --indices 1,3-5 --collection "<已存在的 Zotero 集合>"`（写 Zotero 并刷新 `library.json`；**不加 `--run` 只入库、不建目录**）。记录日志里打印的 8 位 key；Crossref-only 候选不会自动下载 PDF，需先在 Zotero 补齐 PDF。**切勿为了补跑后续步骤而重跑 `collect`**（会重复入库）。
3. **建目录、流水线与翻译**（对每篇确认已有本地 PDF 的 key 执行）：
   - 先 `paperread add <key>`（只为这篇建目录/登记 state 并刷新 `library.json`）。
   - 默认 `provider=agent` 时不要靠 `--run` 期待中文稿（它只渲染英文）；直接走 `extract`（或 `--backend mineru`）→ `translate --emit-tasks` → agent 翻译 → `translate --import-json` → `formulas`（需要时）。
   - 若用户配置了 `baidu`/`deepseek`，可用 `add <key> --run`（在已入库的 key 上用 `add`，不要重跑 `collect`）或后续 `translate <key> --provider ...`。
   - 翻译和公式升级完成后运行 `paperread packet <key>`。
4. **写笔记**：按 `templates/note-template.md` 与最新 packet 写 `note.md` + `summary.md`，再跑 `paperread notesync <key>`。
5. **校验**：`paperread verify <key>`（0 error 且人工确认 WARN）并确认全文含中文后，告诉用户结果与目录位置。

注意：`search` 只写检索 JSON；`collect` 会写 Zotero、访问 Connector，并在执行前向用户确认。若出现部分失败，命令会返回非零退出码并继续处理其余候选；如实报告失败项，不要伪造入库结果。

## 笔记硬规则

- 出处用相对链接：`[↓原文](translated.md#^pN)`；图片 `![](assets/figN_xxx.png)`；同一图的多个裁片用并排表格（每行 3 张）；跨论文 `[PaperB](../PaperB-YYYYYYYY/note.md)`。
- 公式统一用 Markdown 数学语法：**行内 `$...$`**、**行间 `$$...$$`**（不要用图片或 `_x_` 模拟上下标）。
- 不编造数字；原文没有的不写；不确定处标注「原文未明确」。
- 不覆盖已有笔记：写前检查文件是否存在，存在则先问用户。
- 中文为主，专业术语保留英文原词。

## 公式处理

- 抽取后的公式图：`paperread formulas <key> --emit-tasks` → agent 看图写 LaTeX → `--import-json` 原地替换成 `$$...$$`（保留锚点）。
  - 候选包括 `eq*.png`，也包括**短宽条图**（高≤200、宽高比≥2.2）——抽取器有时把公式裁成 `fig*.png`，别漏。
  - **同一张图里的多行公式组**（如式 (3)(4) 在一张图）用 `\begin{aligned}...\end{aligned}` 保留为一个 `$$` 块，不能因为行多就跳过。
- 中文译文里的行内数学片段：`paperread mathfix <key> --emit-tasks` → agent 把片段包成 `$...$` → `--import-json` 更新译文并重渲染。

## 图片排版（复杂组合图）

默认渲染会把「同尺寸的同一图裁片」并排（每行 3 张）；组合图、带 (a)(b)(c) 标签条的图不会被自动并排。
需要更精细的版式时：

1. `paperread imggrid <key> --emit-tasks` → 得到 `imggrid_tasks.json`（每组：`group_id`、`block_ids`、`images`、`page`、`page_png`、`caption`）。
2. 用 read_image 看 `page_png` 原页，判断每组的正确版式，写：
   ```json
   {"g1": {"mode": "grid"}, "g2": {"mode": "stack"}, "g3": {"mode": "raw", "text": "<自定义 HTML/Markdown>"}}
   ```
3. `paperread imggrid <key> --import-json <布局.json>` → 应用并重渲染 `translated.md`。

## 常见故障

- 日志出现 `[warn] Zotero 本地 API 不可用（…），回退 sqlite 只读副本` → 已自动回退 sqlite 只读副本，可继续；若想用本地 API，检查 Zotero 是否运行、通信开关及 `prefer_local_api = true`。
- Zotero 运行中库被锁 → 工具会先拷贝 db/wal/shm 到临时目录再以只读模式连接；仍失败时需手动重跑命令（代码不会自动重试 SQLite）。
- Obsidian 里图片显示「找不到」→ 统一用 `![](assets/x)` 相对路径并核对文件是否在论文目录的 `assets/` 下。
- 换解析后端（pymupdf ↔ mineru）可能改变块编号与段落锚点 → 已有笔记链接可能失效，需重跑 `extract`/`translate` 并更新 `note.md` / `summary.md` 中的锚点链接。
