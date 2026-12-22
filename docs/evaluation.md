# 光影智选评测记录

## 复现步骤

在项目根目录使用 Python 3.12 或 3.13。下面的命令无需模型密钥。pytest 使用临时 SQLite，独立检索评测仅使用标准库。

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt -r requirements-rag.txt
python -m pytest -q
python evals/run_retrieval.py --compare evals/retrieval_report.json --output candidate.json
python evals/quality.py
python evals/run_eval.py --use-cached
```

GitHub Actions 在 push 和 pull request 执行 pytest，其中包含离线基线对比。先审查 candidate.json 的变化，再有意更新基线。更换 K 时去掉 --compare，例如用 --k 10。历史报告的模型输出为 mock-copy，只验证选片和证据传递。

## 检索实验

电影来自 data/douban_movies_cleaned.csv。按豆瓣 ID 对齐 [年份和类型来源](https://github.com/baooab/douban-movie-top-250/blob/c74c64e56ccf176888dcd50b0d8ebf83ece01f9f/movies_top250.json)，250 个 ID 完整匹配。50 条历史剧情输出来自项目旧版导出，按唯一片名关联 ID。两组都使用片名、短评和已有剧情摘要，按 512 维字符二元组哈希向量计算全库余弦相似度。原始组直接排序，改进组先去除次要意图，再按明确的单年条件过滤、片名及类型加权。该实现针对 250 部电影的小库，暂不支持年份区间。

| 指标 | 原始排序 | 改进排序 |
|---|---:|---:|
| Recall@5 | 44.05% | 77.38% |
| Precision@5 | 10.00% | 18.57% |
| Hit Rate@5 | 46.43% | 82.14% |
| MRR（全排序） | 0.3134 | 0.6706 |
| 空集正确数 | 0/2 | 2/2 |

30 条开发查询分为常规、模糊、同义、年份与空集、干扰词五组，每组 6 条。28 条有目标的查询单独取宏平均。Recall 分母为该条标注电影数，Precision 分母固定为 K，Hit Rate 统计前 K 至少命中一次的比例，MRR 取首个相关结果排名倒数的均值，未召回计 0。仅有单一目标的题目即使命中，Precision@5 也只有 20%。空集仅覆盖两个库中不存在的年份。此开发集参与优化，未做独立盲测。

改进后仍有 5 条未命中前五，包括集中营父子、京剧演员、船上琴手、造梦师和沉船爱情。字符重合不能可靠表达剧情同义关系。线上 pgvector 使用不同向量及实际数据库内容，需单独评估。

## 摘要质量与复核

- 历史剧情版 50 条均通过长度（含标点 120–150 字）、单段和指定元数据格式检查。10 条带关键词组的样本均命中各组至少一个词。关键词只作完整性初筛。
- 事实准确性和幻觉控制仍待人工依据原片或可信剧情资料逐条复核。核对人物、事件和关系，记录新增或虚构情节。reviews.json 以豆瓣 ID 字符串为键，值含 quality_report.json 中的 sha256、facts_ok 和 hallucination_free 两个布尔值、非空 evidence（来源和结论）。更改正文会使旧复核失效。未复核或任一项失败时 release_ready 为 false。该字段供审核使用，未配置线上部署拦截。
- 原仓库短摘要遵循另一套 ≤80 字规则。10 条中 5 条有缓存且规则通过，另 5 条未评测。未进行新模型调用或多轮一致性实验。

## 故障定位

1. 对照 query、rewritten 和 year，检查是否误删主意图或误识别年份。
2. 检查语料指纹、embedder、候选豆瓣 ID、score 和 rank_score。入库测试覆盖重复构建与同名 ID，离线评测独立于生成。
3. 对比 prompt、model_output、final_ids 和详情链接。Mock 只接受候选原文及对应 ID，测试含虚构片段与非法 ID。网页响应头 X-Trace-ID 和 API 的 trace_id 可关联各自检索日志。完整文本仅在离线评测报告保留。在线搜索直接返回检索结果，没有接入实时生成。
