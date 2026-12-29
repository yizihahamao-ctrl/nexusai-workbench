# NexusAI · 知识库与智能体工作台

上传文字版 PDF、Markdown 或 TXT，输入问题，点击检索结果就能回到原文。还可以把两种检索策略并排比较，或让智能体调用统计工具分析 CSV，生成带出处的报告。

**FastAPI** · **Vue 3** · **BGE** · **ONNX Runtime** · **LangGraph** · **MCP**

[在线体验检索](https://yizihahamao-ctrl.github.io/yizihahamao-ctrl/demo.html) · [快速启动](#快速启动) · [双实例与云端部署](docs/cluster.md) · [评测结果](#评测结果) · [记忆与调用链](docs/guide.md#智能体长期记忆和调用链) · [智能体示例](#智能体如何核对数据) · [代码导航](#代码导航) · [部署手册](docs/guide.md)

> 在 168 道合成定位题上，混合检索的 Recall@5 从 **75.6% 提升至 94.6%**。对照组与新版分别命中 127 和 159 道。安装依赖和模型后，可在本地复现实验，无需 DeepSeek 密钥。

## 如何定位漏答

打开检索实验室的「漏答复盘」，用同一批 42 篇合成文档比较默认配置和实验配置。先看目标文档的融合排名，再看它是否进入重排，最后看筛选前后的名次。候选数控制重排器能看到多少条结果，相对阈值控制低于最高分一定比例的结果是否保留。

| 重排候选数 | 相对阈值 | 前五命中 / 168 | MRR@5 | 无关题返回空 / 32 |
| ---: | ---: | ---: | ---: | ---: |
| 8 | 80% | 159 | 0.90694 | 16 |
| 12 | 80% | 160 | 0.90893 | 16 |
| 8 | 65% | 160 | 0.90893 | 16 |
| 12 | 65% | 161 | 0.91091 | 16 |

- 只扩大候选集，关于漏执行作业的问题能在第 3 位找到「定时任务暂停」。只降低阈值，软件退回原版的问题能在第 3 位找到「版本灰度发布」。
- 同时调整后，前五命中率从 94.64% 升至 95.83%，但「灾备测试怎样判断找回来的业务信息对不对？」仍未命中「数据库恢复演练」。四组首位命中都为 147 道。
- 保留默认值。扩大候选集会增加重排工作量，降低阈值可能引入无关片段。已查看过这些样本，结果仅供排错。上线前还需要独立问题集、更多无关题和延迟实测。命中文档不代表生成答案正确。

按下文准备好本地模型后，在项目根目录运行 `python -m backend.compare_budget`。查看[逐题记录](benchmarks/budget.json)和[实验实现](backend/compare_budget.py)。每题的 outcomes 按上表排序，定位题 0 表示前五未命中，正数为排名，无关题 1 表示返回空。MRR@5 为所有定位题的倒数排名均值，未命中计 0。

## 为什么会找错文档

问“太阳能板除尘需要留什么证明”时，原版混合检索因匹配到“需要”，把《会话过期》排到了《组件清洁》之前。新版去除问句中的功能词，把“太阳能板”和“除尘”扩展为“光伏组件”和“清洁”，再对候选文本进行交叉编码。首位结果给出了需要保留清洁前后照片的依据。

![同一问题下两种检索方案的查询改写、召回片段和得分](docs/images/lab.png)

在「检索实验室」可以关闭改写或重排，调整分块、阈值与语义权重，逐项观察排名变化。实验修改只在本次请求内生效。

## 评测结果

[200 道合成测试题](backend/holdout.py)包含 42 篇短文、168 道单目标定位题和 32 道无关题。前三列指标以定位题为分母。无关题单独统计返回空结果的数量。

| 策略 | 首位命中率 | Recall@5 | MRR@5 | 无关题返回空结果 |
| --- | ---: | ---: | ---: | ---: |
| 原版混合 | 66.7% | 75.6% | 0.704 | 6 / 32 |
| 纯向量 | 78.6% | 87.5% | 0.825 | 26 / 32 |
| 新版混合 | 87.5% | **94.6%** | **0.907** | 16 / 32 |
| 新版混合加严格筛选 | 78.0% | 80.4% | 0.792 | **32 / 32** |

新版在前五位找到目标文档的题数从 127 增至 159。严格筛选是看过首轮结果后新增的策略，进一步减少了无关片段，也少找到了 24 个正确目标。工作台默认最多返回 3 段，离线评测统一设为 5 段。这里衡量的是资料定位能力，生成答案的正确性仍需另外验证。

![按策略查看检索质量、无关题及重排开销](docs/images/benchmark.png)

**重排开销**　另一次[优化对照实验](benchmarks/optimization.json)逐题核对了开发集和测试集共 238 道题，返回片段、排序与得分全部一致。在其中 200 道测试题上，完整重排、清空缓存后的首次检索和立即重复查询的中位耗时分别为 687.41、690.49 和 1.42 ms。收益集中在相同候选批次的复用。实验未包含 HTTP、读库和生成耗时，与上面的[质量快照](benchmarks/retrieval-v2.json)分开采集。

## 智能体如何核对数据

选择「相邻突变」并运行示例。7 条温度记录中，最大相邻变化的绝对值为 8。10:00 至 11:00 升温 8 度，13:00 至 14:00 降温 8 度。工具按输入顺序取最早的一对。把检查上限从 60 调整为 63 后，超限记录从 2 条变为 1 条。

![LangGraph 规划分析步骤并通过 MCP 调用统计工具](docs/images/planning.png)

- LangGraph 根据目标关键词、检查上限和知识库开关选择步骤。三个只读 MCP 工具计算统计量、相邻变化与超限记录。临时传输错误最多重试一次。
- 可选分析失败会在报告中标明缺失内容。基础统计失败会中止任务。历史报告可重开、查看来源和下载 Markdown。
- 可选的模型解读使用工具提供的统计字段。系统检查引用编号和数字格式，未通过时隐藏解读。格式检查无法判定引文是否真正支持结论。

## 快速启动

本机开发环境使用 Windows、Python 3.13 和 Node.js 22。在仓库根目录的 PowerShell 中运行以下命令。首次安装需要联网下载依赖和两个 ONNX 模型。

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r backend/requirements.lock
.venv/Scripts/python backend/download_model.py
.venv/Scripts/python backend/download_reranker.py
Set-Location frontend
npm.cmd ci
npm.cmd run build
Set-Location ..
.\start.cmd
```

打开 [本机工作台](http://127.0.0.1:8767) 注册演示账号。API 文档位于 [FastAPI Docs](http://127.0.0.1:8767/docs)。本机默认使用 SQLite。容器配置使用 PostgreSQL、Redis 和 Nginx，部署说明见[使用手册](docs/guide.md)。

## 代码导航

| 模块 | 实现 |
| --- | --- |
| [工作台](frontend/src/App.vue) | Vue 3、TypeScript、流式会话、文档引用定位 |
| [服务入口](backend/main.py) | FastAPI、SQLAlchemy、按账号隔离的文档与报告 |
| [检索](backend/advanced.py) | BM25、BGE 向量检索、加权 RRF、ONNX 交叉编码、弱证据过滤 |
| [批次缓存](backend/rerank_cache.py) | 按账号、问题和有序候选划分，限制容量，合并并发重复推理 |
| [智能体](backend/workflow.py) | LangGraph 条件路由、[MCP 工具](backend/analysis_tools.py)、[报告校验](backend/grounding.py) |

## 复现实验

```powershell
.venv/Scripts/python -m pytest -q
.venv/Scripts/python browser_test.py
.venv/Scripts/python -m backend.validate_search
.venv/Scripts/python -m backend.verify_optimization
.venv/Scripts/python -m backend.benchmark --in-process
```

浏览器测试需安装 Edge，使用临时数据库和 8766 端口。最后一项通过进程内 ASGI 传输测试检索接口，省略 `--in-process` 可改用本机 HTTP。评测命令会更新对应的本地 JSON 快照。

## 使用边界

项目适合个人电脑和小型知识库。当前按账号扫描向量，长文档首次建索引可能较慢。扫描版 PDF 需要先做 OCR。云端模式可能将问题、选中的证据或汇总值发送至模型服务并产生费用。配置示例见 [.env.example](.env.example)，请勿提交实际密钥、个人文档或数据库。
