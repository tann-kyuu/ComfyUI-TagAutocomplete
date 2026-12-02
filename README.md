# ComfyUI-TagAutocomplete

给 ComfyUI 的提示词输入框加 **Tab 补全**：直接用本地 SQLite 索引 Gelbooru 全量标签库
（1,244,876 条，2026-06-11 数据），按帖子数排序；精确 / 前缀 / 词首 / 子串四级召回。

纯前端扩展 + 2 个轻量 HTTP 接口，**不注册任何节点**，不占显存、不影响工作流。

```
输入  long_h  ──Tab──▶  候选列表(按热度排序)  ──Tab/Enter──▶  long_hair
```

---

## 1. 安装

```powershell
# 1) 把整个文件夹放到 ComfyUI 的 custom_nodes 下
git clone https://github.com/tann-kyuu/ComfyUI-TagAutocomplete D:\ComfyUI\custom_nodes\ComfyUI-TagAutocomplete
cd D:\ComfyUI\custom_nodes\ComfyUI-TagAutocomplete

# 2) 下载预构建的标签库（release 资产，~22 MB zip → 45 MB sqlite）
& D:\ComfyUI\.venv\Scripts\python.exe .\scripts\get_tags.py
```

重启 ComfyUI，控制台应出现：

```
[TagAutocomplete] 1,244,876 tags loaded (45 MB, substring index: yes)
```

浏览器 F12 控制台：

```
[TagAutocomplete] ready - 1,244,876 tags (substring index: yes)
```

> ⚠️ 仓库里**不含** `data/tags.sqlite3`（45 MB 的二进制，不适合放进 git 历史）。
> 首次使用前跑一次 `scripts/get_tags.py` 即可，之后无需再动；
> 想自己从 dump 建库照样可以，见 [第 3 节 · 重建 / 更新](#重建--更新)。
>
> ComfyUI **正在运行**时下载？加 `--pending`，文件会存成 `data/pending.sqlite3`，
> 下次启动时由 `__init__.py` 自动顶上去（Windows 下 sqlite 被 mmap，盖不上去）。

## 2. 使用

| 操作 | 说明 |
|---|---|
| 在提示词框输入 `xxx` 后按 **Tab** | 弹出候选（`xxx` 长度需 ≥ 最少字符数） |
| **Tab** / **Enter** | 采用当前高亮的标签 |
| **↑ / ↓** | 在候选列表中移动 |
| **Esc** | 关闭候选列表 |

- 逗号 / 换行分隔的每个片段都会单独补全，已写好的标签不受影响。
- 支持 `(long_hair:1.2)`、`((long_hair))` 这类权重写法：光标在标签上时按 Tab 会替换掉权重壳里那一段标签名。
- 输入空格也会当成 `_` 去查（`best qua` → `best_quality` 之类的标签）。

### 设置项（设置 → Tag Autocomplete）

| 设置 | 默认 | 说明 |
|---|---|---|
| 启用 Tab 补全 | 开 | 总开关 |
| 输入时自动弹出候选 | 关 | 打开后边打字边出候选（有 180ms 防抖） |
| 触发所需的最少字符数 | 1 | 建议 2，可少发很多无用请求 |
| 候选数量 | 20 | 5 ~ 50 |
| 插入空格代替下划线 | 关 | 打开后插入 `long hair` 而不是 `long_hair` |
| 补全后自动加逗号 | 关 | 插入 `long_hair, ` |

## 3. 标签库

- 数据：`data/tags.sqlite3`，来自 [Gelbooru-Tags-Full 2026-06-11](https://huggingface.co/datasets/DraconicDragon/Gelbooru-Tags-Full_2026-06-11)
  （1,393,773 行原始数据 → 去空名、去 category 6 废弃标签、去重后 **1,244,876** 条）。
- 元信息写在 `meta` 表里（`built_at` / `tag_count` / `min_count` / `fts_min_count`），
  `GET /tagautocomplete/stats` 会一并返回，release 脚本也靠它命名版本。
- 已知小问题：原始 dump 里有 8 条是**双重转义**（`april_o&amp;#039;neil`），本库已还原成
  `april_o'neil`，其中 6 条和已有的正常条目合并。所以别用旧库反复重建——
  从已是干净数据的 dump 重建时加 `--no-unescape`。
- 每条含：`name`（如 `long_hair`）、`count`（该标签的帖子数）、`category`（0 general / 1 artist / 3 copyright / 4 character / 5 meta）。
- 表结构是 `WITHOUT ROWID` + `name` 作聚簇主键：主键即索引，省掉一份二级索引（77.6 MB → 45 MB）。
- 子串/词首搜索用 SQLite FTS5 `trigram` 索引，只为 `count >= 20` 的标签建立（约 235k 条，~19 MB）。

### 召回与排序

| 级别 | 查询 | 说明 |
|---|---|---|
| 精确 | `name = ?` | 至少记 1000 分，罕见但拼全的标签不会被埋掉 |
| 前缀 | `name >= q AND name < q+'\uffff'` | B-tree 范围扫描，覆盖全部 1.24M 条 |
| **词首** | `MATCH '"_<q>"'` | `_reimu` 命中 `hakurei_reimu`（拼名也能出），`_miku` 命中 `hatsune_miku` |
| 子串 | `MATCH '"<q>"'` | 前三级没填满时才补位 |

前三级合并后按帖子数降序排（同分按名字）。所以打 `reimu` 出来的是
`hakurei_reimu`(81,770) → `hakurei_reimu_(cosplay)` → `reimu_endou` → `reimu`。

> 词首这一级靠 trigram 的 `_xxx` 子串实现，不需要额外索引；代价是只覆盖 `count >= 20` 的标签。

### 重建 / 更新

```powershell
# 用现成 dump（jsonl / csv / txt 都吃），全量约 10 秒 / 45 MB
& D:\ComfyUI\.venv\Scripts\python.exe .\scripts\build_db.py  .\gelbooru_tags_2026-06-11.jsonl

# 自定义裁剪：只留 ≥5 帖的标签、子串索引只索引 ≥100 帖的标签（30 MB）
python .\scripts\build_db.py dump.csv --min-count 5 --fts-min-count 100

# 直接从 Gelbooru API 抓（需要自己账号的 api_key + user_id，可断点续传）
$env:GELBOORU_API_KEY="..."; $env:GELBOORU_USER_ID="..."
python .\scripts\fetch_gelbooru_tags.py -o data\gelbooru_tags.jsonl
```

**热更新（不用手动折腾锁文件）**：ComfyUI 运行时 sqlite 文件是被 mmap 住的，
Windows 下盖不上去。把新库另存为 `data/pending.sqlite3`，下次启动时
`__init__.py` 会在打开数据库之前自动换上去：

```powershell
# ComfyUI 运行中也行
Copy-Item .\data\tags.sqlite3  D:\ComfyUI\custom_nodes\ComfyUI-TagAutocomplete\data\pending.sqlite3
# 重启后日志里会出现:
# [TagAutocomplete] installed pending tag database -> ...\data\tags.sqlite3
```

> API 现在不带 key 会直接 401。key 在 `https://gelbooru.com/index.php?page=account&s=options`。
> 全量约 1.4M 条、100 条/次，抓完要几个小时，脚本按 `after_id` 续传。
> 换数据库文件位置可用环境变量 `TAG_AUTOCOMPLETE_DB`。

## 4. 数据库怎么分发（为什么不进 git）

GitHub 的硬限制是 **单文件 100 MB**（超过直接拒推）、50 MB 开始警告；
而且 git 历史只增不减——一个 45 MB 的二进制文件，每次数据更新就再存一份，
仓库几周内就能涨到几百 MB，后面想删还得 rewrite history。

所以分三处放，各管职责：

| 内容 | 放哪 | 体积 | 理由 |
|---|---|---|---|
| 代码 | git 仓库 | ~50 KB | 正常版本管理 |
| `tags.sqlite3.zip` | **GitHub Release 资产** | ~22 MB | 不计入仓库配额（单资产上限 2 GB），`/releases/latest/download/` 永久直链，删旧版就是真删 |
| 原始 dump（138 MB jsonl） | **不传**，需要时自己拉 | — | 超过 100 MB 硬限制；且完全可从 API / [HuggingFace](https://huggingface.co/datasets/DraconicDragon/Gelbooru-Tags-Full_2026-06-11) 重新生成 |

发布新版数据库：

```powershell
& D:\ComfyUI\.venv\Scripts\python.exe .\scripts\make_release.py            # 生成 dist\tags.sqlite3.zip + .sha256
& D:\ComfyUI\.venv\Scripts\python.exe .\scripts\make_release.py --publish  # 顺手 gh release create --latest
```

用户端就一句：`python scripts/get_tags.py`（自动校验 sha256、解压、校验表结构）。

### 其他方案的坑

- **Git LFS**：免费额度 1 GB 存储 + 1 GB/月流量；45 MB 的库每次更新都吃一遍流量，
  克隆者还得装 git-lfs。插件用户往往只是下载 zip，LFS 不划算。
- **直接 commit 进仓库**：现在能推，但历史里永久留一份；以后想清理要
  `git filter-repo` + force push，所有 fork 都会跟着坏掉。
- **发布到 HuggingFace datasets 也行**：如果你想让数据可被检索/浏览，可以两边都发，
  README 里给两个下载源。代码侧只需要改 `get_tags.py --url`。

## 5. 接口

```
GET /tagautocomplete/stats
GET /tagautocomplete/search?q=long_h&limit=20&substring=1
```

```json
{"q": "long_h",
 "tags": [{"name": "long_hair", "count": 6349728, "category": 0},
          {"name": "long_hair_between_eyes", "count": 16305, "category": 0}],
 "ms": 1.2}
```

查询耗时（前缀/词首/精确合并，整条查询）：2–3 个字符 ~1–2 ms，单字符 ~7 ms。

## 6. 和 pysssss / ComfyUI-Custom-Scripts 共存

`ComfyUI-Custom-Scripts` 的 Text Autocomplete 也绑 Tab。本插件做了双向避让：

- 它的候选框（`.pysssss-autocomplete`）已经打开时，本插件不出手；
- 本插件候选框打开时，Tab / Enter 会被吃掉（capture 阶段 `stopPropagation`），不会触发双击插入。

两者都想用的话，建议在设置里关掉 `🐍 Text Autocomplete`，只用本插件（标签库更全、带热度排序）。

## 7. 结构

```
ComfyUI-TagAutocomplete/
├─ __init__.py                 # 注册 /tagautocomplete/* 路由 + WEB_DIRECTORY + pending 库热替换
├─ tag_db.py                   # SQLite 查询：精确 / 前缀 / 词首 / 子串，按热度排序
├─ data/tags.sqlite3           # 1.24M 标签 + trigram 索引（45 MB，git 里没有，靠 release 下载）
├─ scripts/get_tags.py         # 下载 release 里的预构建库（校验 sha256）
├─ scripts/build_db.py         # dump(jsonl/csv/txt) → sqlite（含 FTS5 trigram）
├─ scripts/make_release.py     # 打包 data/tags.sqlite3 → release 资产
├─ scripts/fetch_gelbooru_tags.py  # 从 Gelbooru API 增量抓取
├─ web/tag_autocomplete.js     # 前端扩展：Tab 补全、候选框、设置项
├─ LICENSE                     # MIT（仅代码）
└─ NOTICE.md                   # 数据来源与再分发说明
```

## 8. 排错

| 现象 | 处理 |
|---|---|
| 控制台 `tag database not found` | 没建库：跑 `scripts/get_tags.py`，或 `scripts/build_db.py <dump>` |
| 按 Tab 没反应 | 确认设置里总开关是开的；确认光标在 `.comfy-multiline-input` 文本框里 |
| 候选框位置偏了 | 画布缩放过 100% 时按 `GetBoundingClientRect` 自动换算，仍偏就报我 |
| 中文/日文标签搜不到 | Gelbooru 标签本身是罗马字（`hatsune_miku`），中文需先转写 |
| `get_tags.py` 404 | release 里还没有库资产：本地跑 `scripts/make_release.py --publish` |
| `get_tags.py` 报 `CERTIFICATE_VERIFY_FAILED` | Clash/Surge 的 TUN+MITM 根证书在 Windows 证书库里、Python 的 certifi 不认。脚本会自动用不验证的方式重试并校 sha256；想禁止就加 `--strict-tls`，或把代理根证书导入 certifi |

## 9. 许可

- 代码：MIT，见 [LICENSE](LICENSE)。
- 标签数据：派生自 Gelbooru，来源与再分发说明见 [NOTICE.md](NOTICE.md)。
  本仓库不含任何图片，只保留 `标签名 / 帖子数 / 分类` 三个字段。
