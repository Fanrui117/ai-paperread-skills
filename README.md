# PaperRead

> 仓库名：**ai-paperread-skills** —— Zotero → Obsidian 论文阅读流水线（Python CLI + Agent Skill）

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**PaperRead** 把 Zotero 论文库转成标准的 Obsidian 阅读库：只读扫描/定位 Zotero → 按主集合路径组织目录 → 抽取 PDF（图 / 公式 / 表格）→ 生成带 `^pN` 块锚点的中英对照全文 → agent 撰写可回链原文的精读笔记 → 结构与链接校验，还可按需把笔记和批注写回 Zotero。

- **形态**：Python CLI（`paperread`，26 个英文子命令 + 26 个等价中文别名）+ Agent Skill（`.agents/skills/paper-read/`，面向 DSH 及其他支持文件读写 / `.agents/skills` 的 agent）。
- **Zotero 读写边界**：读取路径只读（本地 API GET 或 sqlite 临时副本 `mode=ro`）；代码**从不直接修改 `zotero.sqlite`**。写 Zotero 只发生在你显式执行 `ingest` / `collect`（经 Connector 入库）或 `pushnote` / `annotate`（经本地 API 写子项）时。
- **标准产物**：固定短文件名 + 相对 Markdown 链接 + 块锚点，生成后就是一个可以直接用 Obsidian 打开的 vault。

```text
<vault>/[<library_subdir>/]<主集合路径...>/<简称>-<ZoteroKey>/
├── note.md       精读笔记（人 / agent 撰写，引用带 [↓原文](translated.md#^pN) 回链）
├── summary.md    一页速览（人 / agent 撰写）
├── translated.md 中英对照全文（正文段落英文后接中文、段末 ^pN 锚点）
├── src.md        英文源快照（便于阅读；translate 实际读取 blocks.json）
└── assets/       图片（fig* / eq* / tab* / thumb* / img*，扩展名依解析后端，常见 png/jpg）
```

目录归属规则：
- 论文库根目录为 `library_root = <vault>[/<library_subdir>]`；`.paperread/` 状态与缓存目录固定放在 `<vault>/.paperread/`（不受 `library_subdir` 影响）。
- 一篇论文属于多个集合时**只归入一个主集合**（层级最浅者优先，并列时取集合路径字典序最小）；未归集但有 PDF 的条目直接放在 `library_root` 下；无 PDF 或命中 `[ignore]` 规则的条目不建目录。
- 目录名 `<简称>-<8位Key>` 稳定防重名；简称可用 `[names]` 人工覆写，否则从标题自动截取并清洗为无空格 slug（最长 40 字符）。集合路径中的每一段都会做文件名非法字符清洗（单段最长 80 字符）。

---

## 0. 架构与数据流

**Zotero** 是论文与书目的唯一事实来源，**paperread CLI** 负责确定性流水线，**Agent** 负责翻译、精读与公式/表格核对，**Obsidian** 承载可回链原文的阅读产物。Zotero **默认只读**：只有显式执行 `ingest` / `collect`（经 Connector 入库）或 `pushnote` / `annotate`（经本地 API 回写，需 Zotero 10+）才会写库。

[![PaperRead 架构与数据流](docs/architecture.svg)](docs/architecture.svg)

> 点击架构图可打开 SVG 矢量原图。灰色实线为数据流，紫色箭头为 Agent 任务协作，琥珀色虚线为可选写库路径。

| 主体 | 职责 | 读写边界 |
|---|---|---|
| Zotero | 论文元数据、集合树、PDF 附件 | 默认只读；`ingest` / `collect` 经 Connector 入库，`pushnote` / `annotate` 经本地 API 写子笔记/高亮；任何代码都不直接改 `zotero.sqlite` |
| paperread CLI | 扫描规划、抽取与翻译编排、质量修复、校验、同步回写 | 常规写 `<vault>/.paperread/` 与论文目录（`init` 另写仓库 `config/settings.toml`，`pushnote --html-out` 写指定导出文件）；仅显式执行写库命令时写 Zotero |
| DSH Agent | 翻译、公式/表格识别、页图核对、撰写 `note.md` / `summary.md` | 通过 `--emit-tasks` / `--import-json` 与 CLI 协作，并写入 vault 笔记产物；不直接改 Zotero，只有调用 CLI 写库命令时才间接写库 |
| Obsidian | 展示双语全文、精读笔记、双链与公式 | 阅读端，直接打开生成的 vault 即可（在 Obsidian 中的修改保存在 vault 内） |

---

## 1. 环境要求

| 依赖 | 说明 |
|---|---|
| Python | 3.11+（推荐 3.12） |
| [uv](https://docs.astral.sh/uv/) | 包管理（推荐，也可用 pip） |
| [Zotero](https://www.zotero.org/) 7+ | 本地 API 读取面向 Zotero 7+；未开本地 API 时回退 SQLite 只读副本。`pushnote` / `annotate` 需 **Zotero 10+**；`ingest` / `collect` 需桌面版运行并开启外部通信 |
| [Obsidian](https://obsidian.md/) | 打开生成的 vault（可选，但推荐；数学渲染为内置能力） |
| Agent（可选） | 支持文件读写的 agent（如 DSH），用于执行 `--emit-tasks`/`--import-json` 之间的翻译/识别环节，以及撰写 `note.md` / `summary.md`。不绑定特定 agent 运行时 |

PDF 需在本地可访问：可以是 Zotero 存储目录内的附件（`storage/` 下），也可以是路径可解析的本地链接附件。

**跨平台命令约定**：支持 Windows / macOS / Linux。下文统一写 `paperread`，指以下三种等价调用方式之一：
1. **无需激活（最省事、跨平台一致）**：`uv run paperread ...`（跑测试同理用 `uv run pytest`）；
2. **先激活虚拟环境再用 `paperread`**：
   - Windows PowerShell：`.venv\Scripts\Activate.ps1`
   - macOS / Linux bash/zsh：`source .venv/bin/activate`
3. **直接用完整路径**：Windows `.venv\Scripts\paperread.exe`，macOS / Linux `.venv/bin/paperread`。

> 若 PowerShell 因执行策略拦截 `Activate.ps1`，直接用方式 1（`uv run paperread ...`）即可，无需改系统策略。

---

## 2. 安装

```bash
git clone https://github.com/Fanrui117/ai-paperread-skills.git
cd ai-paperread-skills

# 方式 A：uv（推荐；默认同时安装 dev 依赖组里的 pytest）
uv sync
```

若不用 uv，也可以用 pip 安装运行依赖：

```bash
python -m venv .venv
# Windows PowerShell：
.venv\Scripts\pip install -e .
# macOS / Linux：
# .venv/bin/pip install -e .
# pip 方式不会自动安装 pytest；需要跑测试时额外执行：pip install pytest
```

安装后验证（无需激活虚拟环境）：

```bash
uv run paperread --version
uv run paperread --help
```

---

## 3. 初始化与配置

```bash
paperread init           # 生成 config/settings.toml（已存在则不覆盖）并创建 vault 与 .paperread 目录
paperread init --force   # 强制覆盖 config/settings.toml（会丢失手工修改，慎用）
paperread doctor        # 环境自检：Python / 配置 / Zotero / 本地 API / vault 写探测 / 翻译凭据 / MinerU / skill
```

关于 `init` 与 `doctor`：
- `init` 固定写**仓库根目录**的 `config/settings.toml`（不受 `--config` 影响）。
- `doctor` 会在 `<vault>/.paperread/` 下创建并立即删除 `.write-test` 做写权限探测，因此不是纯只读操作。
- `doctor` 对本地 API 和 MinerU key 按可选检查（缺失显示 `[WARN]`，不影响退出码）；对翻译凭据只检查是否已填写（非空），**不会验证 key 是否真实有效**。

`config/settings.toml` 已被 `.gitignore` 忽略。完整配置样例见 `config/settings.example.toml`。

**配置文件查找顺序**（按优先级从高到低，取第一个存在的文件；都不存在则用代码内置默认值）：
1. 全局参数 `--config <路径>`（注意放在子命令**之前**，如 `paperread --config D:\cfg\my.toml scan`）；
2. 环境变量 `PAPERREAD_CONFIG`；
3. `<仓库根>/config/settings.toml`；
4. `<仓库根>/config/settings.example.toml`（未执行 `init` 时默认就会回退用样例配置，因此样例里的 `true` 等值常会直接生效）。

> `<仓库根>` 来自 `config.py` 推导的 `PROJECT_ROOT`（源码 editable 安装时即本仓库根目录）。环境变量方面：`PAPERREAD_VAULT` 优先级**高于** TOML 的 `vault.root`；`ZOTERO_DATA_DIR` 只在 TOML `zotero.data_dir` 留空时生效。

### 3.1 vault 与 Zotero

```toml
[vault]
root = "~/PaperNotes"        # Obsidian vault 根目录（init 会自动创建）
library_subdir = ""          # 论文库放 vault 子目录时填写，如 "Papers"

[zotero]
data_dir = ""                # 留空则先看 ZOTERO_DATA_DIR，再探测 ~/Zotero → ~/Documents/Zotero → D:/Software/Zotero
local_api = "http://127.0.0.1:23119/api"
prefer_local_api = true      # 样例值 true；若自建 TOML 省略该项，代码字段默认是 false（直接走 sqlite 副本）
```

Zotero 侧准备（只需一次）：
1. Zotero → **设置 → 高级 → 勾选「允许其他应用与 Zotero 通信」**（本地 HTTP 服务端口 23119；Zotero 写回还需要在弹窗授权）。
2. 确认要处理的论文 PDF 已在本地可访问。

> **SQLite 读取路径为什么不锁库**：回退时不直接用 SQLite 打开原 `zotero.sqlite`，而是把 `zotero.sqlite`（以及存在的 `-wal`、`-shm`）复制到系统临时目录，对副本以 `mode=ro` 查询，不执行任何写 SQL。注意两点细节：临时副本目录（`paperread_zotero_*`）当前不会自动清理；SQLite 回退查询未按 `libraryID` 过滤，而本地 API 固定读 `/users/0` 个人库——如果你的库里有群库条目，切换数据源时看到的范围可能不同。

### 3.2 翻译：三条路线，任选其一

| provider | 需要什么 | 适用与边界 |
|---|---|---|
| `agent`（默认，推荐） | 不需要任何 key，由 agent 逐块处理导出 JSON | 质量最好、零外部翻译 API 费用；**直接 `translate` 必须配合 `--emit-tasks` 或 `--import-json`**，裸跑 `translate --provider agent` 会报错 |
| `baidu` | TOML 中的 `baidu_appid` + `baidu_secret` | 想全自动批量、接受机翻质量（凭据只从 TOML 读取，不读环境变量/DSH） |
| `deepseek` | DeepSeek API key | 想全自动且质量较好；也可改 `api_base` / `model` 接 OpenAI 兼容端点（provider 名称仍写 `deepseek`） |

```toml
[translate]
provider = "agent"          # agent | baidu | deepseek

# --- deepseek（或 OpenAI 兼容端点） ---
api_base = "https://api.deepseek.com"
model = "deepseek-chat"
api_key = ""
api_key_env = "DEEPSEEK_API_KEY"
use_dsh_credentials = false # true 时才读取 ~/.dsh/.credentials.yaml

# --- baidu ---
baidu_appid = ""
baidu_secret = ""

# --- 通用 ---
batch_chars = 4000          # 切批参考字符数（百度上限更紧，代码会自行收敛；DeepSeek 下限 8000）
glossary = "config/glossary.tsv"
# [translate.post_replace]
# "地面真实" = "真值"
```

- **费用与缓存**：`agent` 路线不调用外部翻译 API；`baidu` / `deepseek` 会在执行前打印「消耗额度/产生费用」提示（**只是打印，没有交互确认**）。翻译缓存按原文 SHA-256 分 provider 存在 `work/<key>/translate_cache_{agent,baidu,deepseek}.json`，每成功一批立即落盘，重跑命中缓存不重复消耗额度。
- **DeepSeek key 来源优先级**：`[translate].api_key` → 环境变量 `${api_key_env}`（默认 `DEEPSEEK_API_KEY`）→ **仅当 `use_dsh_credentials = true`** 时读 `~/.dsh/.credentials.yaml` 的 `refs[api_key_env]`（读取/解析异常会静默视为未找到）。
- **术语表与后替换**：`glossary` 路径相对仓库根目录解析，**当前只注入 DeepSeek prompt**（不会自动注入百度或 agent 导出任务）。`post_replace` 是对所有 provider 译文按顺序执行的字符串 `replace`。
- **哪些块会送翻**：封面/作者信息区（直到出现 Abstract 标题或以 `Abstract` 开头的段落）与参考文献区默认跳过（`--main-only` 会在遇到 `References` 时直接停止、不再恢复；默认模式遇到参考文献后的一级/二级附录标题会恢复送翻）。非标题的 `para` / `caption` 还需满足长度 ≥ 20 且字母占比 ≥ 0.5 才送翻。公式与表格不送翻（保留原内容，见 §6.2 的锚点规则）。未命中缓存或未送翻的块只显示英文。
- 百度免费额度、QPS 等政策可能调整，以其[控制台](https://fanyi-api.baidu.com/)当前公示为准；DeepSeek 计费见[开放平台](https://platform.deepseek.com/)。

### 3.3 可选：MinerU 云端解析（公式 / 表格质量更好）

```toml
[mineru]
api_key = ""                 # https://mineru.net/ → API 管理页创建 Token（只从 TOML 读取）
api_base = "https://mineru.net/api/v4"

[extract]
backend = "pymupdf"          # pymupdf（默认，本地免费）| mineru（云端，需 key）
```

- **哪些命令会调 MinerU**：`extract --backend mineru`（或 `[extract].backend = "mineru"`）会把整份 PDF 上传到 MinerU 云端解析并下载结果；另外，**无参 `paperread tables <key>`（自动表格升级）也会调用 MinerU**——即使 `[extract].backend` 是 `pymupdf`！这两类操作都需要 `mineru.api_key` 并消耗云端额度。
- **隐私提醒**：MinerU 路线会把 PDF 文件上传到第三方云端，未公开或涉密稿件请使用本地 `pymupdf`。
- **锚点风险**：切换解析后端或重新 `extract` 会改变块切分与顺序编号，导致已有 `#^pN` 链接大面积失效。重跑 `translate` 只重建 `translated.md`，不会自动修改 `note.md` / `summary.md` 里的旧链接——仍需人工/agent 更新链接后再 `verify`。建议只对尚未做笔记的新论文换后端。

### 3.4 忽略、简称与图片排版配置

```toml
[ignore]
collections = ["草稿箱"]     # 匹配集合路径中【单段集合名】（精确相等、非子串、大小写敏感）；论文所属集合全部命中时才忽略
items = []                  # 精确的 8 位 Zotero item key

[render]
image_grid = true           # 同图多张裁片的自动并排开关（精确条件见 §6.2）

[names]                     # 人工覆写简称：键为 item key（优先匹配）或完整标题
"Particle Video Revisited: Tracking Through Occlusions Using Point Trajectories" = "PIPs"
# "ABCD1234" = "ShortName"  # 也可以按 8 位 Zotero item key 覆写
```

> `[note]` 下的 `language` 与 `write_tags` 目前在代码中**仅加载、未参与笔记生成**：笔记语言、frontmatter 与 tags 由 `templates/note-template.md` 和撰写者/agent 决定，改这两项配置不会改变笔记产出。

---

## 4. 快速开始与典型流程

两条入口：**全库**（扫描并按集合结构批量规划）和**单篇**（只给当前想读的那篇建目录，不创建其它论文目录）。

在照抄命令前，请先记住三条最容易踩坑的语义：

1. **默认 `provider = "agent"` 下，`--run` 不会产出中文译文**：`add --run` / `ingest --run` / `collect --run` / `run` 跑的是 `extract`（若 `src.md` 不存在）→ `translate` → `packet`；其中 `provider=agent` 时 `translate` 步骤自动只做英文+锚点渲染，随后基于英文稿生成 `packet`。想要中文全文，仍需接着走 `translate --emit-tasks` → agent 翻译 → `translate --import-json`，再重跑 `packet`。因此 **agent 路线日常更推荐按 §4.2 分步执行**。
2. **`--dry-run` 分两类，千万别混用**：
   - `translate --dry-run`、`pushnote --dry-run`、`annotate --dry-run`：不调外部翻译 API / 不写 Zotero，是真正的预览。
   - **`add` / `ingest` / `collect` / `run` 的 `--dry-run` 只控制翻译渲染英文**，**不会阻止建目录，也不会阻止 `ingest` / `collect` 写入 Zotero**！
3. **流水线命令没有 `--provider` 选项**：`run` / `add` / `ingest` / `collect` 使用配置里的 `translate.provider`。要临时换翻译服务，请改配置文件，或分步执行 `paperread translate <key> --provider ...`。

### 4.1 全库流程

```bash
paperread scan                 # 只读加载 Zotero → 写 <vault>/.paperread/library.json（全库元数据快照）
paperread plan                 # 预览目录规划（会更新 .paperread/plan.json；不建论文目录、不写 state）
paperread plan --apply         # 为状态 new / exists / stale 的条目建目录并写 state（跳过无 PDF 与忽略项；不删孤儿目录）
paperread status               # 查看覆盖率与每篇状态
```

- `plan` 预览打印的「未改动 vault」指不建论文目录、不改 `state.json`，但它仍会写 `.paperread/plan.json`。
- `status` 图例：`F` = 全文文件存在且含汉字（启发式，不证明全篇翻完），`f` = 有全文文件但未检出汉字（典型是英文 dry-run 稿），`N` = `note.md` 存在，`S` = `summary.md` 存在，`-` = 未生成。统计分母为未忽略且有可用 PDF 的论文。
- **`stale` 要提前处理**：当 PDF 哈希相对 state 中旧值变化时，`plan` 会标 `stale`；但 `plan --apply` 会把 state 里的 PDF 哈希直接更新成新值而**不重抽文件**（下次 `plan` 就变回 `exists` 了），`run` 看到 `src.md` 已存在也会跳过抽取。所以发现 `stale` 后，请直接跑 `paperread extract <key> --force` 重抽（注意重抽会改变锚点，见 §6.4）。

### 4.2 单篇流程（推荐日常使用，agent 路线）

新论文加进 Zotero 后，不必手动做全库规划；`find` 只读定位，`add` 只为这一篇建目录并**自动刷新 `library.json`**（供后续 `translate` / `packet` 读取完整元数据、`page` / `tables` / `annotate` 查询 PDF 路径）：

```bash
paperread find "point tracking"                  # 只读查找（不写 library.json），多条结果时建议记下 8 位 key
paperread add <key>                              # 只建这一篇目录/写 state + 刷新 library.json

paperread extract <key>                          # PDF → 论文目录 src.md + assets/，以及 .paperread/work/<key>/blocks.json
paperread formulas <key> --emit-tasks            # 可选：导出公式图任务 → agent 看图识别后 formulas <key> --import-json <公式.json>
paperread translate <key> --emit-tasks           # 导出翻译任务（work/<key>/translate_tasks/partNN.json）
paperread translate <key> --import-json <译文.json>   # agent 写 {block_id: 中文} 后导入，渲染中英对照 translated.md
paperread packet <key>                           # 生成写作包 .paperread/packets/<key>.md（务必在翻译/公式升级后生成）
# → 人 / agent 读 packet 与 templates/note-template.md，撰写论文目录下的 note.md 和 summary.md
paperread notesync <key>                         # 把 note.md / summary.md 里已由 formulas 识别过的公式图片引用替换为 $$...$$
paperread verify <key>                           # 结构/链接检查（需 0 error，并人工确认 WARN；另确认全文已含中文）
```

补充说明：
- `add` 若匹配到多篇，会列出候选并要求改用精确 key；若条目无可用 PDF（`no_pdf`）或被 `[ignore]` 忽略，会拒绝执行并返回非零。
- **尽量原地修复，少重抽**：`formulas`、`tables`、`fixsrc`、`mathfix` 都直接修改 `blocks.json` 并重渲染 `translated.md`，保留块 ID 与 `^pN` 锚点。单独运行 `extract <key>` **总是重新抽取**；`--force` 的区别只是**先删除整个 `assets/` 目录再抽**（避免旧图残留）。重抽会重编块 ID，使已有笔记的 `#^pN` 失效。
- `formulas` / `tables` / `imggrid` 修改 `blocks.json` 后**不会改写 `src.md` 的正文内容**（例如 `src.md` 里可能仍保留公式图片引用）；`translate` 读的是 `blocks.json`，所以不影响最终 `translated.md`。
- 若 `add` 之后你又在 Zotero 里更新了 PDF 或摘要，补跑一次 `paperread scan` 即可刷新最新元数据与 PDF 状态。

### 4.3 搜索并入库（按主题找论文）

不确定具体是哪几篇时，先在线检索，确认候选后再入库：

```bash
paperread search "point tracking 2024" --limit 10 --source all
# --source: arxiv | crossref | all（默认 all）；--limit 默认 10（all 时各源先取 limit 条，合并去重后再截成 limit 条）
# 结果保存到 <vault>/.paperread/searches/*.json

paperread collect <上面保存的 json> --indices 1,3-5 --collection "MyPapers"
# 默认只写 Zotero + 刷新 library.json（不建目录、不跑流水线）；日志会逐行打印入库条目的 8 位 key
# 确认这些条目 PDF 已在本地后，对每个新 key 跑：
#   paperread add <新key>
# 再按 §4.2 分步 extract / translate / packet（不要重跑 collect 来补后续步骤，会重复入库！）
```

- **`collect` 默认与 `--run` 的差别**：不加 `--run` 只做「批量写 Zotero → 刷新 `library.json`」，**不建目录、不写 `state.json`**；加 `--run` 才会对每个成功入库的 key 尝试建目录并跑流水线（默认 `agent` provider 下流水线也只产英文稿；无 PDF 的候选在 `--run` 下会因无 state 计入失败并返回 1）。
- `--indices` 支持逗号与闭区间 `1,3-5`（越界序号会被静默忽略）；不给 `--indices` 时取前 `--limit` 条（注意 **`collect` 的 `--limit` 默认是 5**，与 `search` 的默认 10 不同）。
- `--collection` 指定的集合**必须已在 Zotero 中存在**（先精确匹配、再忽略大小写子串匹配），工具**不会自动创建新集合**；不指定 `--collection` 时不调用 `updateSession` 移动集合（落在 Connector 默认保存位置）。
- **去重与 PDF 下载的现实边界**：
  - `search` 按 DOI（优先）/ arXiv ID / 归一化标题前 80 字符去重；跨源标识不同（如 arXiv 预印本与正式发表版 DOI 不同）仍可能出现同一工作的两条候选。
  - **arXiv 候选**带有 `pdf_url`，入库时会尝试下载 PDF 并上传附件；**Crossref 候选 `pdf_url` 为空，CLI 不会自动下载出版社全文 PDF**，通常只写入元数据。无 PDF 条目不会建目录——请先在 Zotero 中补齐 PDF，再 `scan` / `add`。
- **失败与幂等**：`collect` 逐篇独立尝试，某篇入库失败或后续流水线抛异常/返回非零时会继续处理其余候选；只要存在任一失败项，最终返回退出码 `1`（全部成功才返回 `0`）。但已写入 Zotero 的条目不会回滚，且入库不做严格查重，重复执行可能产生重复条目。

### 4.4 入库到 Zotero（单篇 `ingest`）

已有论文优先推荐用 Zotero 浏览器插件保存；想让 CLI / agent 代劳时：

```bash
paperread ingest 2401.12345                            # 新版 arXiv ID：自动查元数据并尝试下载 PDF
paperread ingest https://arxiv.org/abs/2401.12345      # arXiv abs / pdf URL：同样识别
paperread ingest 10.1000/xyz --pdf ./paper.pdf          # 裸 DOI：Crossref 无 PDF 直链，建议配 --pdf 指定本地文件
paperread ingest https://doi.org/10.1000/xyz --pdf ./paper.pdf   # doi.org 链接 / doi:10... 前缀也会规范化为 DOI
paperread ingest 10.1000/xyz --collection "MyPapers"   # 默认：写 Zotero + 刷新 library.json + 尝试建该篇目录（不跑流水线）
paperread ingest 2401.12345 --collection "MyPapers" --run  # 建目录后接着跑流水线（默认 agent provider 只产英文稿）
```

标识符与选项说明：
- **支持的标识符**：新式 arXiv 编号 `YYMM.NNNNN`（4–5 位尾数，支持 `arxiv:` 前缀、`v2` 版本号、`arxiv.org/abs|pdf/...` URL；不支持老式 `cs/XXXXXXX` 分类编号）；DOI（裸 `10.xxx/...`、`doi:10...`、`https?://(dx.)doi.org/...`）；普通 `http(s)` URL（只做最小处理：用 URL 最后一段当标题保存，不抓取网页正文/PDF）。**不支持直接传论文标题文字**（无法识别的输入会报 `无法识别的标识符`）。
- **三种处理深度**：
  - 默认：写 Zotero → 刷新 `library.json` → 若条目有可用 PDF 且未被忽略则建目录写 `state.json`（不跑 `extract`/`translate`）。
  - `--no-process`：只写 Zotero 并刷新 `library.json`，不建 Obsidian 论文目录。
  - `--run`：建目录后接着跑流水线（行为见本节开头避坑提示 1）。若条目无 PDF 没建成目录，不带 `--run` 时命令仍返回 `0`（打印创建 0 个目录），带 `--run` 时因 state 无记录返回 `1`。
- `--pdf <路径>`：提供本地 PDF（会校验 `%PDF` 头及 `%%EOF` 或 PyMuPDF 页数），跳过自动下载——适合 Crossref/裸 DOI 无直链或 arXiv 下载限流时。

实现方式与**非事务风险（重要）**：
- 通过 Zotero 桌面版自带的 **Connector 接口**写入：`/connector/saveItems` 保存元数据 →（指定了有效集合时）`/connector/updateSession` 移动到集合 →（拿到 PDF 字节时）`/connector/saveAttachment` 上传 PDF。需要 Zotero 正在运行并已开启「允许其他应用与 Zotero 通信」。客户端只调用创建/保存接口，不更新或删除已有文献条目；代码注释面向个人库，但是否群库 target 可用以 Connector 实际返回为准。
- **非幂等、非事务**：`saveItems` 在第一步就先写入 Zotero；随后的下载 PDF、上传附件、20 秒内回查定位条目任何一步报错退出，**都不会回滚已写入的元数据**（报错≠没入库）。重复 `ingest` 不做入库前去重，可能新建重复条目；回查按 DOI 或标题前 60 字符包含匹配，也可能命中库里原有的旧条目。遇到报错请先到 Zotero 里确认实际状态再重试。

### 4.5 把笔记推进 Zotero 的「笔记」栏（`pushnote`）

```bash
paperread pushnote <key>                     # 把 note.md 写成该论文的子笔记（首次弹授权）
paperread pushnote <key> --file summary.md   # 推速览（--file 也可传相对论文目录的其他 .md 文件名）
paperread pushnote <key> --dry-run --html-out note.html   # 只生成本地 HTML 检查，不写 Zotero
```

- 需要 **Zotero 10+** 正在运行并开启通信（代码检查本地 API 根响应是否带 `Zotero-Server-ID` 头）。首次走 `/local/authorize` 弹窗授权（建议选 **Always Allow**）。授权 key 缓存在 `<vault>/.paperread/zotero_local_key.json`（含本地 API 凭据，勿公开分享）。若没选 Always Allow，单次授权 key 用完后下一次请求返回 401 时，工具会自动重新弹窗授权并重试一次。
- **链接转换条件**：
  - `[↓原文](translated.md#^pN)`（只识别 `translated.md`，不认 `full.md`）且该块在 `blocks.json` 中有页码时，转成 `zotero://open-pdf/library/items/<附件>?page=N` 跳转到 PDF 对应页（缺页码/附件时退化处理）。
  - 单层相对链接 `../<简称>-<8位KEY>/...` 转成 `zotero://select/library/items/KEY`；跨集合的多层路径（如 `../OtherCol/PaperB-KEY/note.md`）不匹配这条转换规则，会保留原样。
- **更新与去重边界**：按 `state.json` 中 `zotero_notes[<文件名>]` 记录的 key 去 PATCH 原笔记（`note.md` 与 `summary.md` 分别记录）。若 state 丢失/换 vault，或原笔记在 Zotero 里已被删掉导致更新失败，会**新建一条**；`--force` 也总是新建并覆盖 state 记录——**旧笔记不会被自动删除**。
- `--dry-run` 不授权、不写 Zotero，但会只读尝试 GET 子项以解析 PDF key；`--html-out` 把生成的 HTML 写到指定路径（该路径由你指定，可在 vault 外）。
- 图片暂以 `[图：figX.png]` 文本占位（Zotero 内嵌图片附件上传暂未实现）。

### 4.6 把批注写成 Zotero PDF 高亮注释（`annotate`）

```bash
paperread annotate <key>              # 写高亮注释（新建项默认从 8 色板随机打乱循环，相邻不重色）
paperread annotate <key> --dry-run    # 打印计划总数（未应用 --limit）与前 8 条预览，不写 Zotero / state
paperread annotate <key> --limit 5    # 只处理前 5 条计划
paperread annotate <key> --color "#ffd400"              # 指定【本次新建】注释的颜色
paperread annotate <key> --recolor --color "#ffd400"    # 把【已有注释也一起改色】为指定色（不加 --color 则重染随机色）
```

- **生成逻辑**：解析 `note.md`，按空行/列表项切分并跳过标题、表格、`$$`、图片行；取带 `translated.md#^...` 锚点且清洗后文本 ≥ 2 字的块，只匹配 `blocks.json` 中 `kind` 为 `para` / `caption` 的锚点，再在 PDF 对应页内按 token 命中率（≥80% 等启发式）定位文本行。**按锚点聚合**：多段笔记引用同一个锚点时，会用 `\n\n` 合并成**一条**高亮注释。
- **写入形式与坐标**：通过本地 API 创建 `itemType="annotation"`、`annotationType="highlight"` 的 Zotero 子项——`annotationText` 是英文原文片段，`annotationComment` 是你的中文批注。**不会修改本地 PDF 文件字节**。坐标按 PDF 左下原点换算写入。
- **颜色与 `--color` 的正确用法**：`--color` 单独使用时只对新建注释生效；更新 `state.json` 里已记录的注释时，只有加 `--recolor` 才会把新颜色放进 PATCH。想统一改已有注释颜色，请用 `--recolor --color "#ffd400"`；想全部重新随机上色用 `--recolor`。
- **更新与失败边界**：重复更新依赖 `state.json` 的 `zotero_annotations[block_id]` 映射。更新已有注释时若读取或 PATCH 返回 HTTP 错误（例如原注释已被手动删除），会报错并**中止后续注释处理**（不会自动改为新建）；`--force` 会新建并覆盖映射，但 PDF 上原有的高亮不会删除。
- 其他限制：PDF 文本行匹配是启发式，特殊排版或扫描版 PDF 可能匹配不到（计入跳过数）；注释栏不渲染 LaTeX，公式以 `$...$` 原文字符显示。
- **多 PDF 附件提醒**：`annotate` 匹配文本用的本地 PDF 取自 `library.json` 中第一个带路径的 PDF 附件，而写入注释挂载的父附件取本地 API 子项中的第一个 PDF——若一篇论文挂了多个 PDF，两者可能不是同一个文件，写回后请人工核对。

### 4.7 用 Agent（DSH 或其他兼容 agent）跑完整流程

本仓库自带 skill：`.agents/skills/paper-read/SKILL.md`。**最推荐的方式是直接在 PaperRead 仓库根目录打开 DSH（或其他识别 `.agents/skills` 的 agent）**，这样 skill 里的 `config/settings.toml`、`templates/note-template.md`、`.venv` 相对路径都能直接对上。打开后直接说：

> 帮我把 Zotero 里 xxx 这篇论文做成 Obsidian 笔记

也可以按主题批量找（涉及写 Zotero，agent 会先向你确认候选）：

> 帮我找 2024 年 point tracking 方向的论文，选前 5 篇入库到 MyPapers（集合已建好），并整理成笔记

skill 会按更新后的安全与质量流程执行：
- **库内已有论文**：`find` → `add`（建单篇目录并刷新 `library.json`）→ `extract` → `formulas`（按需看图识别导入）→ `translate --emit-tasks` / agent 翻译 / `--import-json` → `packet`（翻译与公式升级后生成）→ 写 `note.md` / `summary.md` → `notesync` → `verify`（0 error、确认 WARN，并确认全文含中文）。
- **按主题入库**：`search` → 向你确认候选 → `collect`（写库前确认；默认只写 Zotero + 刷新 `library.json`，**不加 `--run` 不建目录**，切勿重跑 `collect` 补后续步骤）→ 确认本地已有 PDF → 对每个新 key 先 `add <key>` 建目录，再按上面的单篇分步流程做抽取、翻译、写作包与笔记。若你配置了 `baidu`/`deepseek`，也可以用 `add <key> --run` 或分步 `translate --provider ...` 自动翻译。
- **写库安全边界**：`ingest` / `collect` / `pushnote` / `annotate` 会写 Zotero，skill 要求先确认你确实要写入；绝不直接改 `zotero.sqlite`。

**想把 skill 用到别的项目目录下？**
- **首选：不复制 skill**。让 agent 直接读取本仓库的 `SKILL.md`，并明确告知 PaperRead 仓库绝对路径；执行 CLI 时工作目录切到 PaperRead 仓库（或用 `paperread --config <配置文件> ...`），用 `<key>` 操作任何 vault 里的论文即可。
- **若复制 skill 目录**：仅复制 `.agents/skills/paper-read` 到另一个项目根目录**是不够的**——目录里没有 `.venv`、代码包、`config/` 和 `templates/`，而且当前 `SKILL.md` 顶部写的是「项目根：本仓库根目录」，并没有可一键替换的机器绝对路径变量。复制后你必须在提示词里向 agent 明确三样东西：**PaperRead 仓库绝对路径（命令执行 cwd）**、**配置文件路径（`--config` / `PAPERREAD_CONFIG`）**、**模板文件绝对路径**。PowerShell 与 bash 复制命令分别为：
  - PowerShell：`New-Item -ItemType Directory -Force <目标项目>\.agents\skills | Out-Null; Copy-Item -Recurse .agents\skills\paper-read <目标项目>\.agents\skills\`
  - bash：`mkdir -p <目标项目>/.agents/skills && cp -r .agents/skills/paper-read <目标项目>/.agents/skills/`

---

## 5. 命令参考

每个子命令都有**中文别名**，与英文命令等价（如 `paperread 扫描` = `paperread scan`）。全局参数放在子命令之前：`--config PATH`（指定配置文件）、`--version`。

| 中文别名 | 英文命令 | 说明 |
|---|---|---|
| `初始化` | `init [--force]` | 写仓库 `config/settings.toml`（默认不覆盖）并建 vault 与 `.paperread/` |
| `自检` | `doctor` | 环境自检（含 vault 写探测；凭据只查非空；MinerU key 缺失仅 WARN） |
| `扫描` | `scan [--json]` | 只读加载 Zotero，刷新 `library.json`（`--json` 用 stats JSON 输出替代人类可读的明细树） |
| `审计` | `audit` | 审计分类：可用 / 缺 PDF / 孤儿 / 已忽略 |
| `规划` | `plan [--apply] [--json]` | 输出目录规划并写 `plan.json`；`--apply` 为 new/exists/stale 建目录并写 state |
| `查找` | `find <query>` | 只读按 key / 标题片段 / DOI / 作者查找（stdout 最多列前 30 条，不写 `library.json`） |
| `搜索` | `search <query> [--limit N] [--source arxiv\|crossref\|all]` | 在线检索候选（`--limit` 默认 10，`--source` 默认 `all`），存 `searches/*.json` |
| `批量入库` | `collect <search.json> [--indices 1,3-5] [--limit N] [--collection 名] [--run] [--backend ...] [--formulas] [--dry-run]` | 批量写 Zotero 并刷新快照（默认不建目录，`--run` 才建目录跑流水线）；`--limit` 默认 5（仅未给 `--indices` 时生效）；有失败返回 1 |
| `添加` | `add <query> [--run] [--backend ...] [--formulas] [--dry-run]` | 只给单篇建目录/写 state 并刷新 `library.json`；多命中或无 PDF 报错 |
| `入库` | `ingest <id> [--collection 名] [--pdf 路径] [--no-process] [--run] [--backend ...] [--formulas] [--dry-run]` | 经 Connector 写 Zotero；默认建该篇目录不跑流水线，`--no-process` 不建目录 |
| `抽取` | `extract <key> [--backend pymupdf\|mineru] [--force]` | 写 `src.md` + `assets/` + `work/<key>/blocks.json`；总是重抽，`--force` 先清空 `assets/` |
| `公式` | `formulas <key> --emit-tasks` / `formulas <key> --import-json <f>` | 公式图 → `$$...$$`（原地改块并重渲染全文，保留锚点） |
| `翻译` | `translate <key>`（或 `--collection 名` / `--all`）`[--provider deepseek\|baidu\|agent] [--dry-run] [--max-blocks N] [--main-only]` | 生成中英对照 `translated.md`；`--provider` 默认取配置 |
| `翻译` | `translate <key> --emit-tasks [--main-only]` / `translate <key> --import-json <f>` | agent 翻译工作流：导出任务块 JSON / 导入 `{block_id: 中文}` 并渲染 |
| `写作包` | `packet <key>` | 生成写作包 `.paperread/packets/<key>.md`（不自动生成 `note.md`） |
| `行内公式` | `mathfix <key> --emit-tasks` / `mathfix <key> --import-json <f>` | 中文译文里的行内数学 → `$...$`（当前仅读写 agent 翻译缓存） |
| `表格` | `tables <key>` / `tables <key> --emit-tasks` / `tables <key> --import-json <f>` | 三种表格升级模式（见本节下方说明） |
| `修源` | `fixsrc <key> --import-json <f>` | 修复被 PDF 抽取破坏的源段落（`--import-json` 必填，无 `--emit-tasks`） |
| `笔记同步` | `notesync [<key>] [--all] [--dry-run]` | 把 `note.md` / `summary.md` 中已识别过的公式图片引用替换成 `$$...$$`（不做 OCR；需给 `key` 或 `--all`） |
| `图片排版` | `imggrid <key> --emit-tasks` / `imggrid <key> --import-json <f>` | 导出同图多裁片组+页图 → agent 决定 `grid` / `stack` / `raw` 后导入 |
| `推笔记` | `pushnote <key> [--file note.md] [--dry-run] [--html-out 路径] [--force]` | 写 Zotero 子笔记（Zotero 10+；页链接可跳 PDF） |
| `批注` | `annotate <key> [--dry-run] [--limit N] [--force] [--color #hex] [--recolor]` | 写 Zotero PDF 高亮子注释（Zotero 10+；`--limit` 默认全部） |
| `页面` | `page <key> <n> [--dpi N]` | 把 PDF 第 `n` 页（1-based）渲染到 `work/<key>/pages/pNNN.png`（`--dpi` 默认 150） |
| `校验` | `verify [<key>] [--all]` | 链接 / 锚点 / 图片 / frontmatter / 引文检查（`--all` 遍历 state 已登记 key；两者都不给会报错） |
| `一键运行` | `run [<key>] [--collection 名] [--force] [--dry-run] [--backend ...] [--formulas]` | 对指定单篇或 `state.collection` 精确匹配的已登记条目跑流水线（需给 `key` 或 `--collection`） |
| `索引` | `index` | 在 `library_root` 生成 `_索引.md`（`library_subdir` 非空时在 `<vault>/<library_subdir>/_索引.md`，否则在 vault 根目录） |
| `状态` | `status` | 覆盖率（`F`=全文含中文，`f`=全文无中文，`N`=`note.md`，`S`=`summary.md`，`-`=无） |

**参数与行为补充（避免误用）：**
- **`--collection` 在 `translate` / `run` 中的含义**：不是去 Zotero 在线按集合查论文，而是筛选 **`state.json` 已登记**且 `collection` 字段等于给定字符串的 key（`apply_plan` 写入的是主集合显示路径，如 `MyPapers` 或 `Parent/Child`）。`translate --all` 和 `verify --all` 同样只遍历 `state.json` 里的 key。
- **`--max-blocks N` 与 `--main-only`**：`--max-blocks` 只限制本次送翻候选的前 N 个块（适合小样本试跑；未送翻块保留英文，有旧缓存的仍用缓存）。`--main-only` 在 `References` 标题处停止送翻（默认模式跳过参考文献区但允许后续一级/二级附录恢复）。`--emit-tasks` 支持 `--main-only`，但会**忽略** `--max-blocks`（导出分支不读该项，而不是参数解析报错）。
- **`--formulas`（`run` / `add` / `ingest` / `collect`）**：只是在流水线里额外调用公式任务导出，生成 `work/<key>/formula_tasks.json`，**不会自动调用 agent 识别或导入 LaTeX**。另外，`translate`、`formulas`、`mathfix`、`tables`、`imggrid` 若同时传 `--emit-tasks` 与 `--import-json` 都会优先走导出分支，请分两步运行。
- **导入翻译时的 `--provider`**：`translate --import-json <f>` 内部固定以 `provider="agent"` 渲染（写 agent 缓存并基于缓存渲染），不需要额外加 `--provider agent`。
- **`tables` 三种模式的差别**：
  1. 默认模式（无额外参数）：调用 MinerU 解析整篇 PDF（需 `mineru.api_key`），把 HTML 表格（保留 rowspan/colspan）转成 **Markdown 表格**并原地替换同页对应 table 块（按同页+未使用顺序匹配，匹配不上只给 WARN 保留原样），保留块 ID。
  2. `--emit-tasks`：只导出启发式判定「疑似表头被拍平/列数不齐」的表格及对应页图（不是导出全部表格），agent 对照原页重写。
  3. `--import-json <f>`：接收 `{block_id: 表格文本}`，把字符串**原样写入**块文本，**不会自动把 HTML 转成 Markdown**！为了让 Obsidian 渲染表格内公式，这里请直接传 **Markdown 管道表格**文本。
- **`fixsrc` 的 JSON 格式与 `zh` 必填建议**：`--import-json` 接收 `{"<block_id>": {"src": "修正后的英文", "zh": "对应中文"}}`。代码更新 `blocks.json` 并重建已有 `src.md`，同时处理各 provider 缓存：删除旧 hash 缓存项，**仅当提供了非空 `zh` 时才在新 hash 下写入译文**。因此修改源英文时**务必同时提供 `zh`**，否则该段旧译文缓存会被删掉且不重挂，重渲染后这一段变成纯英文。
- **`mathfix` 只面向 agent 缓存**：导出和导入都只读写 `translate_cache_agent.json`。如果译文来自 `baidu`/`deepseek`，`mathfix` 导出的任务里看不到这些译文；即使手工导入，重渲染时若其他 provider 的缓存条目更多，渲染器也可能优先选用未修改的 baidu/deepseek 缓存。当前建议只对 agent 翻译路线使用 `mathfix`。
- **`fixsrc` 不需要也不支持 `--emit-tasks`**：修复前先由 agent 读 `blocks.json` / `src.md`，并用 `page <key> <页码>` 渲染页图核对原文，再自行构造 JSON 调用 `fixsrc --import-json`。
- **`--force` 在不同命令里含义不同**：`extract --force` 先删 `assets/` 再重抽；`run --force`（或 `add/ingest/collect --run` 的内部流水线）会重抽源文件但**不清空旧 `assets/`**，且未加 `--force` 时只要 `src.md` 存在就跳过抽取；`pushnote --force` 与 `annotate --force` 都是**强制新建** Zotero 项并覆盖 state 记录（旧项保留）。

**中文别名示例**（逐行书写，兼容 Windows PowerShell 5.1 与 bash）：

```bash
paperread 自检
paperread 查找 "point tracking"
paperread 添加 <key>
paperread 抽取 <key>
paperread 翻译 <key> --provider baidu
paperread 校验 --all
```

---

## 6. 目录与格式约定

### 6.1 四个固定文件名（区分「命名约定」与「自动生成」）

论文目录 `<简称>-<ZoteroKey>/` 约定四个固定文件名，但**不是一条命令就把四个文件全生成出来**：

| 文件 | 谁生成 | 说明 |
|---|---|---|
| `note.md` | 人 / agent 撰写 | 精读笔记，结构见 `templates/note-template.md`（frontmatter 带 `paper_key` 等） |
| `summary.md` | 人 / agent 撰写 | 一页速览 |
| `translated.md` | `translate` 命令 | 中英对照全文；每次翻译固定写这个文件名 |
| `src.md` | `extract` / `fixsrc` | 英文源 Markdown 快照；`translate` 实际读取 `work/<key>/blocks.json` 而非 `src.md`，手工编辑 `src.md` 不会影响 `translate`；`fixsrc` 会同步重写它 |

**关于旧文件名 `full.md` 的兼容边界**（部分兼容，建议统一迁移到 `translated.md`）：
- 会回退读取 `full.md` 的只有：`status`、`packet`、`verify`、`index`（`packet` 还会进一步回退 `src.md`，`verify` 还额外认 `*_fulltext.md` 但给 WARN）。`status` 和 `packet` 不认 `*_fulltext.md`。
- `translate` 永远写 `translated.md`，不会更新或重命名旧的 `full.md`；如果目录里同时有 `full.md` 和新的 `translated.md`，`verify` 还可能把 `full.md` 当成一篇普通笔记去检查 frontmatter 和链接。
- `pushnote` 和 `annotate` 识别原文回链时**只认 `translated.md#^...`**，笔记里写 `full.md#^...` 不会被它们转换或定位。

### 6.2 锚点、链接、图片与数学

- **`^pN` 锚点生成规则**：
  - 正文段落（`para`）与图注（`caption`）：英文段末带 `^pN`，中文译文作为**下一个独立段落**紧随其后（未译块只有英文段 + 锚点）。
  - 公式块（`equation`）与表格块（`table`）：保留原内容并输出块锚点 `^pN`（不送翻）。
  - **标题、图片、分页块不输出 `^pN` 锚点**：标题的译文以 `英文标题（中文）` 同行显示，不另起一段。块 ID 先按非分页块顺序编号、之后剔除纯页码噪声段落，因此锚点编号本身可能跳号——笔记回链时请以当前 `translated.md` 中实际存在的 `^pN` 为准。
- **笔记链接推荐统一用相对 Markdown 格式**（Obsidian 与 `verify` 都最稳）：
  - 原文回链：`[↓原文](translated.md#^p7)`
  - 图片嵌入：`![](assets/fig1_xxx.png)`
  - 跨论文链接：同一父目录下用 `[PaperB](../PaperB-YYYYYYYY/note.md)`；跨集合必须写真实的相对路径（如 `../OtherCol/PaperB-KEY/note.md`）才能通过 `verify`（`verify` 只按精确解析的相对路径找目标，不做全库同名搜索）。注意这种多层路径 `pushnote` 不会转成 `zotero://` 链接。
  - 关于 `![[assets/x]]`：为避免 Obsidian「新建链接格式」设置差异造成路径歧义，工具统一输出并推荐 `![](assets/x)`。当前 `verify` 对 `![[...]]` 按「论文目录 + 路径」检查本地文件是否存在，所以 `verify` 通过不等于在任意 Obsidian 设置下都能正常显示。
- **图片自动并排的精确条件**（`[render].image_grid = true` 时）：连续出现、属于同一图 base 的图片组（去掉末尾 `_数字` 等后缀判定），需同时满足 **数量 2–6 张**、各图宽高比最大值/最小值 ≤ **1.35**、每张高度 ≥ **40 px** 且宽高比 ≤ **4**，才会按**每行 3 张**输出 Markdown 表格。这只是尺寸启发式（并不会真的理解「组合图语义」），复杂组图请用 `paperread imggrid <key>` 导出后由 agent 看原页决定 `grid`（并排）/ `stack`（竖排）/ `raw`（自定义 HTML 或 Markdown）。
- **数学语法**：统一行内 `$...$`、行间 `$$...$$`；不要用公式图片或 `_x_` 模拟上下标（公式图片升级用 `formulas`，agent 译文行内数学修正用 `mathfix`）。同一张图里的多行公式组用 `\begin{aligned}...\end{aligned}` 保留为一个 `$$` 块。

### 6.3 `verify` 到底检查什么（WARN 不算失败）

`verify` 通过（输出 `[OK] 校验通过`、退出码 0）的判定标准是：**没有任何 `ERROR` 级别问题**——即使存在若干 `WARN` 也会判通过。请务必结合 `status` 的 `F/f` 和人工抽查理解它的结果：

| 级别 | 触发条件（基于代码实际逻辑） | 影响 |
|---|---|---|
| **ERROR** | 相对 Markdown 链接目标文件不存在；指向全文的 `#^...` 链接对应的 `^pN` 在全文里找不到（代码用 `\^(p\d+)` 在全文文本中匹配；非全文目标的文件内锚点不逐一深查）；本地图片文件不存在；论文目录下笔记文件的 frontmatter `paper_key` 与目录 key 不一致 | 退出码 `1`，显示校验未通过 |
| **WARN** | 缺少 `translated.md`（例如只有 `src.md`）、目录下没有任何笔记文件、frontmatter 缺失或缺 `paper_key`/`title`（全文 frontmatter 只查有没有字段、不核对 `paper_key` 值是否等于当前 key）、使用旧文件名 `full.md`、笔记中未匹配到 `原文：“…”`（或 `原文:"..."`）格式的引文或引文未在全文找到、图片未被引用等 | **不影响通过判定**，退出码仍为 `0` |
| **不检查** | `translated.md` 是否真的已经翻译成中文（翻译完成度请看 `status` 的 `F/f`）；笔记内容质量、数字准确性、`status: draft` 字段；外部 URL（`http://`、`https://`、`mailto:`、`obsidian://` 直接跳过）的可达性 | 需人工 / agent 审阅兜底 |

- 引文检查只识别固定写法 `原文：“...”` 或 `原文:"..."`（中文引号 `“”` 或英文引号 `"`），且匹配不到时只报 WARN。因此「引文全绿」不等于所有论断都有出处。
- `note.md` 放在论文目录下、不在 `translated.md`/`src.md` 之列的所有其他 `*.md` 文件都会被当作笔记一起检查。

### 6.4 `<vault>/.paperread/` 与增量状态

`.paperread/` 固定位于 **`<vault>/.paperread/`**（即使设置了 `library_subdir` 也不会搬进子目录）：

```text
<vault>/.paperread/
├── library.json                 # 全库元数据快照（scan 写；add 与 ingest/collect 也会刷新；find 不写）
├── plan.json                    # 最近一次 plan 的规划结果（预览也会更新）
├── state.json                   # 已登记论文状态与 Zotero 回写映射（详见下）
├── packets/<key>.md             # packet 生成的写作包（不在论文目录里）
├── searches/*.json              # search 保存的候选结果
├── zotero_local_key.json        # pushnote/annotate 的本地 API 授权凭据（敏感，勿外发或提交到公开仓库）
└── work/<key>/
    ├── blocks.json              # 块清单（translate / formulas / tables / fixsrc 的真正读写对象）
    ├── translate_cache_*.json   # 按 provider 分开的缓存：agent / baidu / deepseek
    ├── translate_tasks/ 等      # 各类 agent 任务 JSON 与导入记录
    └── pages/pNNN.png           # page 命令渲染的 PDF 页图
```

> 如果你把 vault 放在代码仓库目录里面，请记得把 `.paperread/`（尤其是 `zotero_local_key.json`）和生成的论文目录加进 `.gitignore`，避免把本地授权 key 和私人书目推上公开仓库。

`state.json` 的真实字段（`papers[key]` 下）：
- `apply_plan` 写入：`short`、`folder`、`dir`（相对 `library_root` 的 POSIX 风格路径）、`collection`、`pdf_sha256`、`pdf_size`、`pdf_mtime`、`updated_at`（最近一次 `apply_plan` 的时间，**不是全文/笔记生成时间**；全文自己的时间戳在 `translated.md` frontmatter 的 `translated_at`）。
- `extract` 额外写入：`backend`（解析后端；单独 `extract` 不更新 `updated_at`）。
- `pushnote` / `annotate` 写入：`zotero_notes`（文件名 → 子笔记 key）与 `zotero_annotations`（块 ID → 注释 item key）。

**增量与目录边界：**
- **重抽与 `--force`**：单独 `extract <key>` 总是重抽，`--force` 额外先删 `assets/`；`run` / `--run` 在 `src.md` 已存在且未加 `--force` 时跳过 `extract`，流水线内 `--force` 重抽也不删旧 `assets/`。
- **重抽的连锁影响**：重抽重建块 ID 后需重跑 `translate`，并人工/agent 更新 `note.md` / `summary.md` 里的 `#^pN` 链接，再跑 `verify` 确认。
- **集合移动、改名、删除**：Zotero 里条目移动集合或修改标题简称后，工具不会自动迁移已有 vault 目录（避免破坏双链）；Zotero 里删了条目，vault 目录也只报告不自动删除。
- **两种「orphan（孤儿）」不是一回事**：`audit` / `scan` 里的「孤儿」指有 PDF 记录但未归入任何 Zotero 集合的条目；`plan` 里的 `orphan` 状态专指 vault 里存在形如 `<简称>-<8位KEY>` 的目录，但该 key 已不在当前 Zotero 库中（只报告，不自动删，也不为其执行 `--apply` 建目录）。

---

## 7. 常见问题

| 现象 | 原因与处理 |
|---|---|
| 日志出现 `[warn] Zotero 本地 API 不可用（…），回退 sqlite 只读副本` | 仅当 `prefer_local_api = true` 时会先尝试本地 API；Zotero 未运行、未开启通信、超时或返回异常都会触发回退（代码里没有写死英文报错 `Local API is not enabled`）。回退成功即可正常只读处理；若 `prefer_local_api = false` 则直接走 SQLite、不打印该警告。想用 API 见 §3.1 |
| `pushnote` / `annotate` 提示需要 Zotero 10+、授权被拒绝（403）或频繁（429） | 确认 Zotero 大版本 ≥10、正在运行并已开通信；首次弹窗必须点允许（建议 Always Allow）；429 稍等再试。若本地 API 未开，这两项写操作不会像只读扫描那样自动回退成功 |
| `page` / `tables` / `annotate` 报 `library.json 里没有 <key>` | 这些命令从 `.paperread/library.json` 查本地 PDF 路径（`find` 不写该文件）。跑一次 `paperread add <key>`（会刷新快照）或 `paperread scan` 即可 |
| 跑了 `add <key> --run` / `ingest --run` / `collect --run` 后 `translated.md` 全是英文 | 默认 `provider = "agent"` 下流水线里的 `translate` 只渲染英文稿。按 §4.2 接着做 `translate --emit-tasks` → agent 翻译 → `translate --import-json`，然后重跑 `paperread packet <key>` 再写笔记 |
| 加了 `--dry-run` 却还是建了目录 / 写进了 Zotero | `add` / `ingest` / `collect` / `run` 的 `--dry-run` **只传给翻译步骤渲染英文**，不是入库或建目录的预览开关！只有 `translate --dry-run`、`pushnote --dry-run`、`annotate --dry-run` 不写对应目标 |
| `ingest 10.xxx/...` 或 `collect` 后 Zotero 里只有条目没有 PDF | 裸 DOI 走 Crossref 元数据接口、`collect` 的 Crossref 候选 `pdf_url` 为空，CLI 不会自动下载出版社全文 PDF。用 `ingest <DOI> --pdf ./paper.pdf`，或先在 Zotero 里补齐 PDF 再 `scan` / `add` |
| 重复 `ingest` 出现重复条目，或 `ingest` 报错但 Zotero 里已有条目 | Connector 入库非幂等、非事务，`saveItems` 先写元数据且不做查重。请先在 Zotero 中确认并用 Zotero 自带的「重复条目」合并/清理功能处理，不要直接重跑 |
| 笔记里图片显示「找不到」 | 统一使用 `![](assets/...)` 相对路径，并核对图片确实在该论文目录的 `assets/` 下。`verify` 对旧式 `![[...]]` 的本地检查口径与 Obsidian 不同设置下的实际解析可能不一致 |
| 公式显示为原始 `$...$` | 在 Obsidian 阅读视图/实时预览中查看并检查 `$` / `$$` 定界符配对（现代 Obsidian 数学渲染为内置能力，没有单独的「启用 MathJax」总开关）。表格内公式需使用 Markdown 表格：自动 `tables` 已转成 Markdown，`tables --import-json` 请直接传 Markdown 表格。另外 **Zotero PDF 注释栏本身不渲染 LaTeX** |
| `verify` 显示「校验通过」但全文没翻译 / 有 WARN | `verify` 只看有无 `ERROR`；缺中文、缺笔记、引文未匹配等大多只是 `WARN` 或不检查项。配合 `paperread status` 看 `F/f`，并人工检查报告里的 `WARN` |
| `verify` 报锚点不存在 | 可能是重抽了 PDF 或换了解析后端导致编号变化、重抽后忘了重跑 `translate`，或误引了本就不输出锚点的标题/图片块 ID。以当前 `translated.md` 里真实存在的 `^pN` 为准修正笔记链接 |
| 翻译 401 / 403 | `doctor` 只检查凭据是否非空，**不能证明 key 有效**。到百度/DeepSeek 平台核对 key 是否正确、有无权限与余额/额度；百度确认 `baidu_appid` 和 `baidu_secret` 都已填进 TOML |
| Zotero 运行时 SQLite 读取报错 / 库被锁 | 工具已先复制 `zotero.sqlite`（含 wal/shm）到临时目录再以 `mode=ro` 连接副本，不持有原库写锁；但 SQLite 读取失败后代码**不会自动重试**。请手动重跑命令、必要时稍等或关闭 Zotero，或改用本地 API |

---

## 8. 设计要点

- **Zotero 原库文件零直接写入**：任何代码都不直接写 `zotero.sqlite`；读取走本地 API GET 或 sqlite 临时副本 `mode=ro`。外部写库只通过四个显式入口：`ingest`/`collect`（Connector HTTP）与 `pushnote`/`annotate`（本地 API 写子笔记/高亮）。
- **全库规划与单篇建目录分离**：`scan`/`plan` 管全库快照与目录规划；`find` 只读查找；`add` 只把目标单篇纳入规划与建目录（定位时仍会加载库元数据，并刷新全量 `library.json` 供下游命令使用）。
- **锚点可追溯 + 原地修复**：正文/图注/公式/表格块带 `^pN`；`formulas`/`tables`/`fixsrc` 原地更新 `blocks.json` 保留块 ID 与锚点；`verify` 区分 ERROR 与 WARN 做结构完整性把关。
- **Agent 任务闭环**：`translate`、`formulas`、`mathfix`、`imggrid` 及 `tables --emit-tasks` 提供「导出任务 JSON → agent 处理 → 导入」模式，不消耗外部翻译 API 也能完成翻译、公式识别、表格修复与图片排版；`fixsrc` 是导入-only 接口（依据 `blocks.json` / `src.md` / `page` 页图构造修正 JSON）。
- **可替换后端**：解析后端 PyMuPDF / MinerU、翻译 provider `agent` / `baidu` / `deepseek` 可切换；翻译缓存按 provider 隔离、按原文哈希命中，断点续跑。
- **失败以非零退出码暴露，但不承诺事务回滚**：`extract` / 单篇 `translate` / `ingest` / `add` / `run` 失败返回非零；`translate` 多篇、`collect` 多篇会继续处理其余项并在有失败时返回 `1`。但已写入的翻译缓存、已保存到 Zotero 的条目、已创建的前几条高亮不会回滚，重跑前先看日志与 Zotero/vault 现状。

---

## 9. 开发与测试

```bash
uv sync                 # 推荐：默认包含 dev 依赖组（pytest>=8）
uv run pytest           # 平台通用；pyproject.toml 已配置 addopts = "-q"，无需再加 -q
```

若已激活虚拟环境，也可以直接运行 `pytest`（Windows 完整路径 `.venv\Scripts\pytest.exe`，macOS / Linux `.venv/bin/pytest`）。注意：`pip install -e .` 不会装 pytest，pip 用户需先 `pip install pytest`。

当前测试规模为 **72 个测试、20 个 `test_*.py` 文件**（全部基于临时目录与 mock，不需要真实 Zotero、网络或 API key）。覆盖范围包括：命名、目录规划与忽略规则、`verify`、翻译筛选/渲染与 agent 翻译导入、公式与 `mathfix`、表格清洗/`tablemd`/表格计数、抽取计数、`imggrid`、`notesync`、arXiv HTML 元数据解析、PDF 有效性校验、检索响应解析与 `Candidate` 序列化、标识符解析（DOI/arXiv/URL）、Zotero 回写（HTML 转换、推送 dry-run、注释计划与配色），以及 CLI 工作流回归（`doctor` 可选 MinerU 检查、`add`/`collect` 刷新 `library.json` 的时机与 `collect` 部分失败退出码）。`fixsrc` 与联网合并去重目前尚无专门测试覆盖。

代码结构（`src/paperread/`，22 个功能模块 + `__init__.py`）：

```text
src/paperread/
├── __init__.py            # 包版本号 __version__
├── cli.py                 # argparse 入口、26 个子命令与中文别名；内含 index / status / doctor / verify / run 等命令实现
├── config.py              # Config、配置文件回退链、环境变量覆盖、DeepSeek api_key() 优先级
├── zotero.py              # ZoteroLibrary / Paper / Attachment 模型、SQLite 临时副本只读读取、load_library_auto（API 优先/回退）
├── zotero_api.py          # Zotero 本地 API 只读拉取与探测（GET collections / items）
├── zotero_connector.py    # Zotero Connector HTTP 客户端（ping / getSelectedCollection / saveItems / saveAttachment）
├── zoterowrite.py         # 本地 API 写授权（Zotero 10+）、pushnote、Markdown → Zotero HTML 与链接转换
├── zoteroannotate.py      # annotate：note.md 批注解析、PDF 文本行定位、高亮注释创建与更新
├── ingest.py              # 标识符解析、arXiv/Crossref 元数据抓取、库内查找、Connector 入库与 PDF 下载
├── search.py              # arXiv / Crossref 在线检索、Candidate 模型与候选去重
├── naming.py              # 目录/简称清洗与固定文件名常量
├── plan.py                # 目录规划、状态判定、apply_plan、ignore 规则、JSON/state 读写
├── extract.py             # PDF 抽取（PyMuPDF / MinerU）、图片裁剪与 assets 命名、blocks.json 生成
├── mineru.py              # MinerU 云端解析 API（上传 PDF、轮询任务、下载解析 zip）
├── translate.py           # 翻译 provider 调用、分 provider 缓存、agent 任务导出/导入、全文渲染与图片并排
├── formulas.py            # 公式图片任务导出 / LaTeX 导入替换并重渲染（保留锚点）
├── mathfix.py             # mathfix（行内公式，agent 缓存）与 fixsrc（源段落修复）
├── tables.py              # 表格升级三种模式（MinerU 自动转 Markdown / 导出疑似破表任务 / 导入表格文本）
├── tablemd.py             # HTML 表格（rowspan / colspan）→ Markdown 表格
├── notesync.py            # 将笔记中已识别过的公式图片引用替换为 $$...$$
├── imggrid.py             # 同图多裁片分组与 grid / stack / raw 排版导入
├── packet.py              # 生成笔记写作包 .paperread/packets/<key>.md
└── verify.py              # 链接 / 锚点 / 图片 / frontmatter / 引文检查与报告
```

仓库内其他重要资源：
- `.agents/skills/paper-read/SKILL.md`：Agent skill（含单篇、按主题检索入库流程与写 Zotero 前确认的安全边界）。
- `templates/note-template.md`：笔记结构模板（含 `paper_key` frontmatter、相对 Markdown 回链与图片规范）。
- `examples/sample-notes/`：PIPs / TAP-Vid / TAPIR 三篇早期样例——**仅作为章节组织和行文风格参考**；它们的 frontmatter、`[[...]]` wikilink 与回链习惯属于早期格式，新笔记请按当前模板和 §6.2 规范撰写，不要直接照抄其链接格式。
- `config/glossary.tsv`：翻译术语表（点跟踪/6D 位姿、AI infra/大模型系统等，可自行增删；需 `[translate].glossary` 指向它，当前仅注入 DeepSeek prompt）。
- `docs/architecture.svg`：架构与数据流矢量原图。
- `docs/plan.md`：**早期方案 v0.2 与历史决策/进展记录**（里面有 P0–P3 演进过程，也保留了已过时的文件命名、参数示例如 `--all-collections` 等；不作为当前 CLI 参数依据，准确用法以本 README 为准）。

---

## 10. 已知限制

- **PDF 解析与修复依赖版式**：合并表头/多行表头的默认管道表可能破损，可用 `tables`（自动 MinerU 升级）或 `tables --emit-tasks` 让 agent 对照页图重写；公式图片用 `formulas` 转 LaTeX（或 `extract --backend mineru` 直接解析公式文本）；被抽坏的正文/图注源段落用 `page` 渲染页图核对后通过 `fixsrc` 修复（务必带 `zh`）。
- **无 agent 的纯命令行环境**：可用 `baidu` / `deepseek` 自动完成全文翻译（需凭据与额度），用 MinerU 后端改善公式/表格解析；但 `note.md` / `summary.md` 仍需人或支持文件读写的 agent 依据 `packet` 撰写。按模板写的笔记默认带 `status: draft`（由撰写者/agent 写入，CLI 不强制生成也不自动改状态），建议人工校对后手动转为正式状态。
- **部分底层机制的非理想边界（使用中请留意）**：
  - `mathfix` 当前只处理 agent 翻译缓存（见 §5 补充）；`[note].language` / `write_tags` 配置未生效；`glossary` 只注入 DeepSeek。
  - `fixsrc` 省略 `zh` 会删除旧 hash 译文缓存而不在新 hash 下保留（务必提供 `zh`）。
  - `tables --import-json` 原样写入字符串，不自动 HTML→Markdown（请直接传 Markdown 表格）。
  - `pushnote` 暂不上传内嵌图片（以 `[图：...]` 占位）；`pushnote` / `annotate` 的图片和页链接都依赖 `state.json` / `blocks.json` / `library.json`，且只识别 `translated.md` 回链。
  - 多 PDF 附件条目：`Paper.pdf`（规划与状态）取体积最大的 PDF 附件，而 `pushnote` / `annotate` 挂载目标是本地 API 第一个 PDF 子附件、`annotate` 文本匹配又读 `library.json` 第一个 PDF 路径——多附件论文写回后请人工核对。
  - SQLite 只读回退每次生成的临时副本目录（`paperread_zotero_*`）不会自动清理；SQLite 查询未按 `libraryID` 过滤，多群库用户回退时结果范围可能与 `/users/0` 本地 API 不同。
  - 外部写入（Connector 入库、批量高亮、批量翻译/流水线）都不是原子事务：中途报错可能留下部分已写入成果，已写缓存便于断点续跑，但 Zotero 侧已创建的条目/注释需自行确认或清理。

## License

MIT（见 [LICENSE](LICENSE)）
