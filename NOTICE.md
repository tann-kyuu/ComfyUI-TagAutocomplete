# 数据来源与许可

本仓库分为两部分，许可不同：

| 部分 | 许可 | 说明 |
|---|---|---|
| 代码（`__init__.py`、`tag_db.py`、`web/`、`scripts/`） | MIT，见 [LICENSE](LICENSE) | 随便用、改、再分发 |
| `data/tags.sqlite3`（release 资产，不在 git 里） | 见下 | 派生自 Gelbooru 的标签数据 |

## 标签库

- 原始抓取：[DraconicDragon/Gelbooru-Tags-Full_2026-06-11](https://huggingface.co/datasets/DraconicDragon/Gelbooru-Tags-Full_2026-06-11)
  （HuggingFace 上标注 Apache-2.0），通过 `https://gelbooru.com/index.php?page=dapi&s=tag&q=index` 获得。
- 本仓库的 `.sqlite3` 只保留了三个字段：`name`（标签名）、`count`（该标签的帖子数）、
  `category`（general / artist / copyright / character / meta），外加 FTS5 全文索引。
  **不含任何图片、缩略图、评论、用户信息或其他站点内容。**
- 标签名本身是社区维护的元数据（`1girl`、`long_hair`、`hakusai` 这类），
  由站点用户贡献。本仓库不主张对其的所有权，只作为检索用的派生素引分发。
- 如果 Gelbooru 或某位作者认为该派生数据不应被再分发，开 issue 或联系仓库作者，
  会立即删除对应 release 资产。

## 你可以怎么做

- 自己用：直接 `python scripts/get_tags.py` 下载 release 资产，或用 `scripts/build_db.py` 从
  自己的 dump 重建。
- 再分发代码：保留 LICENSE 即可。
- 再分发数据库：建议在自己的渠道重新生成一份（`fetch_gelbooru_tags.py` + `build_db.py`），
  并把上面的来源写清楚；不要把它当作本站官方数据。
- 商用：请自行评估站点条款与数据来源责任，本仓库不做任何担保。

## 免责

本项目与 Gelbooru 无隶属关系。所有标签与其统计数字的准确性、完整性不做保证；
数据为某一时间点的快照（默认 2026-06-11），随时可能过期。
