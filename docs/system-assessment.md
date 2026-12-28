# RepoPilot 系统评估与回归记录

2026-12-20，Python 3.12.13，HTTPX 0.28.1。使用项目 .venv、localhost 独立 repilot-test、临时 SQLite 和本地样例。前两轮使用离线模型，第三轮调用了真实聊天模型。未调用真实 GitHub、联网文档发现或真实向量服务。无 Git 仓库，修改前已在工作区外备份。

## 第三轮交付 · 真实验收、调度、人工审核与后台执行

2026-12-20。基线 121 项通过。新增 8 项，重点回归 28 项通过，全量 129 项通过，0 失败、0 跳过。中途发现提示词挤占 3000 字符证据预算的两项回归，已压缩重复内容并复测。离线 50 例输出与上轮逐字节一致。pip check、docker compose config --quiet 和两个前端脚本的 node --check 通过。未做浏览器点击验收。

```mermaid
flowchart TD
    A[工作台提交或重试] --> B{配置 Redis}
    B -->|否| C[进程内执行]
    B -->|是| D[SQLite jobs → Redis → 独立 Worker]
    C --> E[采集或恢复 → 检索 → 原稿]
    D --> E
    E --> F[MCP 逐条回读与模型初审]
    F --> G[LangGraph Supervisor]
    G -->|有问题且还有预算| H[补检 → 修订 → 复核]
    H --> G
    G -->|通过、无变化或达到上限| I[保存候选并等待人工审核]
    I --> J[人工通过或驳回，记录理由]
```

### 1. 真实 LLM 端到端验收

使用相同公开 HTTPX PoolTimeout 样例和官方文档摘录，测试库版本字段每次独立。脚本走 ASGI、PostgreSQL、BM25、真实 qwen-plus、stdio MCP 与临时 SQLite。未使用私有仓库数据。结果按 app.evaluation.audit 统计，分母为最终引文或需核验字段。

|运行|模型调用|聊天 Token|后台耗时|可回读|充分支持且无夸大|支持字段|结果|
|---|---:|---:|---:|---:|---:|---:|---|
|原版单轮|5|8936|81.93 秒|5/5|0/5|0/10|needs_review|
|调整提示并启用两轮|7|15593|130.60 秒|7/7|5/7|5/9|needs_review，等待人工审核|

第二次初审仅 1/8 条获支持，复核后 5/7，仍有两条未获充分支持。两次合计 12 次调用、24529 Token。流程通过，事实质量仍待人工判断。每种配置只运行一次，无法区分提示、轮数和模型波动的贡献。第二次实测后为小预算去掉重复提示，未再次计费跑该文字版本。验收时未启用 Redis，独立 Worker 另有集成测试。临时历史已结束，未替用户审批。未覆盖真实 GitHub、Qdrant、远程重排或多样本质量基准。

### 2. 实现、复现和验收

|优先级及成本|修改前的复现与影响|改动和验收|
|---|---|---|
|P1 中|analysis_service.SYSTEM_PROMPT 的摘要混入推断，原版样例 5 条可定位却无一获充分支持|限定摘要只写观察结果，缺证据时要求提问。scripts/accept_live.py 逐条回读并检查模型用量及支撑判断|
|P1 中|revision.build_revision_graph 固定一次补检，仍有问题时无法继续|基于字段和回复判定的确定性 Supervisor 驱动检索、修订、复核循环。已测试初审通过、限次停止和无变化提前停止，保留原稿及业务节点轨迹|
|P1 中|workbench.execute 对 needs_review 也显示已完成|新工作台任务在 SQLite 等待人工决定。通过和驳回事务互斥，重启可读，重复 409，理由缺失 422。独立任务 API 仍返回机器候选，不作为人工批准|
|P1 中|进程内调度无独立消费者，进程崩溃可能丢失未完成任务|app/worker.py 配合 workbench.jobs、Redis 列表和文件锁。真实隔离 Redis 验证丢消息补投、双投只生成一次、独立进程领取、核验重试、复用已提交原稿。模拟 Redis 离线后仍保留任务|

通过和驳回由测试数据模拟。等待人工时不占用 Worker。调度按每轮最新核验重建目标，完整决策写 supervisor 事件。人工决定追加 human_review 事件，不覆盖原模型判断。文件锁限同机，投递语义为至少一次。没有按节点恢复模型上下文，也无法确保已计费但尚未保存的请求只执行一次。

### 3. 复现及回滚

启动方法与配置详见 [开发文档](development.md)。常规复测使用已迁移的 repilot-test，Redis 测试需本地 redis-server，使用临时 Unix socket。真实验收单独显式开启，会产生费用。

```sh
./.venv/bin/python -m pytest -ra --tb=short
./.venv/bin/python -m app.evaluation -k 3
# 仅用于主动发起付费验收
./.venv/bin/python -m scripts.accept_live --live
```

本轮无 Git。临时备份 /tmp/repilot3.apBHRj 中有 changes.diff、acceptance.json 及原文件。回滚前暂停新提交、排空 jobs、停 Worker 和 API，检查后续改动后按差异清单从备份恢复对应文件。新增 app/worker.py、scripts/accept_live.py、tests/test_human_review.py、tests/test_worker.py 可移出。保留 SQLite jobs、reviews 和 Redis 卷，不删除历史。旧代码不识别待审状态，回滚前应完成或登记未决审核。

下一优先级为多用户审核授权。验收要求未授权操作返回 401 或 403，审核日志记录可信身份，两个并发决定仅一条生效。多机部署前还需将本机锁和 SQLite 状态迁入共享事务存储。

## 第二轮交付与复测

本轮以前一轮交付为基线。原有 112 项通过，0 失败、0 跳过。按优先级先复现再修复下面三项，相关集 23 项通过，最终 121 项通过，0 失败、0 跳过。新增 9 项，另有 2 项旧用例将更新后的期望从“旧片段不可读”调整为“按 ID 可读、搜索仅见当前版本”。未发现原有测试失败或新增回归。第一轮的结果和风险清单保留在下文用于对照。

|优先级与成本|复现及用户影响|实现和验收结果|
|---|---|---|
|P1 中，已复现|app/mcp_client.py 的 open_evidence_client 和 EvidenceClient.call 无业务时限。静默子进程触发测试外层 4 秒保护，模拟挂起 450 毫秒未被预期时限截断。app/api/v1/workbench.py execute 被取消后仍显示重新核验|初始化、单次调用和工作台修订分别限时。可取消的任务记录错误后继续传播取消。超时和取消均保留原稿，重试成功，重复重试返回 409|
|P1 中，已复现|app/rag/search.py 的诊断 BM25 无中文到英文的词汇桥接。仅中文描述连接池时，英文知识库返回空|中英技术术语扩展，保留原查询，明确异常优先。50 条标题前三命中从 8 增至 30，超过 15 条验收线，完整查询仍为 50 条|
|P1 中，已复现|app/api/v1/knowledge.py sync_knowledge_base 与 app/rag/indexing.py index_document 替换分块后旧引文不可读|新增独立 archived_chunks 表。更新已有文档时加行锁，变更前在同一事务保存原片段和来源。app/mcp_server.py read_evidence 按相同访问范围回读当前及历史记录。改文、换版本、Issue 重建三类旧 ID 可回读从 0/3 到 3/3|

### 恢复链路

```mermaid
flowchart LR
  A[已保存原稿] --> B[核验与修订]
  B --> C[MCP 限时回读或补检]
  C -->|成功| D[完成并保存结果]
  B -->|超时或取消| E[核验待处理]
  C -->|超时| E
  E -->|用户重试| B
  F[文档更新] --> G[事务内归档旧片段并替换当前分块]
  G --> H[当前分块供检索]
  G --> I[历史片段仅供按 ID 回读]
  H --> C
  I --> C
```

- 真实本地 stdio 测试子进程各 1 次。初始化静默时限 300 毫秒，用例耗时 0.31 秒。握手成功后工具静默时限 50 毫秒，用例耗时 0.07 秒。两者均确认 PID 已退出。耗时包含用例断言，不能用作生产延迟分位数。
- 工作台模拟重启恢复中断记录，工具超时为 30 毫秒，事件 attempt → tool → duration。整轮超时为 150 毫秒，事件 attempt → duration。重新打开历史后均为“报告已生成 · 核验待处理”，再次重试各追加 attempt → duration，最终为“已完成”，原稿不变。运行中取消也写一次 duration。未模拟强杀机器时的进程清理。
- 默认配置为启动 15 秒、单工具 90 秒、工作台修订 300 秒。它们是本轮选择的可配置上限，资源退出可能另耗时。已有原稿的恢复依赖工作台 SQLite 和 PostgreSQL 报告同时可用。独立 API 使用工具时限，工作台整轮上限不覆盖采集及生成阶段。

### 固定语料对照

同一 Python 3.12.13、HTTPX 0.28.1、50 条查询、每条一个目标，K 为 3。app/evaluation.py 保留纯 BM25 作对照，bm25_exception 调用与生产诊断相同的 rank_diagnostic。仅修改查询词，不将评测答案或异常类别表作为排序输入。

|诊断策略输入|Recall@3 前 → 后|MRR 前 → 后|NDCG@3 前 → 后|
|---|---|---|---|
|中文场景标题|0.16 → 0.60|0.1500 → 0.5318|0.1526 → 0.5331|
|描述和报错|1.00 → 1.00|0.9567 → 0.9567|0.9679 → 0.9679|

原先前三命中的查询无一跌出前三。连接池、弱引用、缩进场景的目标均从未召回升至第 1。另在隔离的 PostgreSQL 知识库中，以连接池、接收超时、重定向、代理连接四个中文短句检索四条英文片段，4/4 首位正确，无关输入返回空。此处采用手工双语词汇扩展，开发中看过评测标题，结果不能代表盲测或通用语义理解。未调用远程向量服务，也未测量真实模型的结论支撑率。

### 版本边界与部署

a81e00000002 仅新增表，本轮只在 localhost 的 repilot-test 上执行。上线前需先迁移目标库再启动新代码。保留原 chunk ID、片段序号、正文、文档哈希、来源、版本元数据及归档时间。归档不加入 BM25、向量检索或知识库统计。回读验证了原 URL 和第二行、错误仓库拒绝、旧版本标签不变，以及提交前注入失败后当前正文和归档一起回滚。未回填过去丢失的数据。原生 issue 和 comment ID 仍指向最新记录，归档仅覆盖 chunk。旧版本按 ID 可读，不提供旧版全文检索。PostgreSQL 与 Qdrant 之间仍没有原子提交保证。

### 第二轮复现与回滚

使用已配置好的独立测试库，以下迁移命令复用测试连接并检查库名。不要将测试命令指向开发库。

```sh
export LLM_API_KEY='' EMBEDDING_API_KEY='' RERANK_API_KEY='' GITHUB_TOKEN='' BRAVE_SEARCH_API_KEY=''
./.venv/bin/python - <<'PY'
import runpy
runpy.run_path("tests/conftest.py")
from app.db.session import engine
from alembic.config import Config
from alembic.command import upgrade
assert engine.url.host == "localhost" and engine.url.database == "repilot-test"
upgrade(Config("alembic.ini"), "a81e00000002")
PY
./.venv/bin/python -m pytest tests/test_evidence_timeout.py tests/test_document_indexing.py tests/test_evidence_integrity.py tests/test_evaluation.py tests/test_revision.py tests/test_workbench_history.py tests/test_revision_stream.py --durations=12
./.venv/bin/python -m pytest -ra --tb=short
./.venv/bin/python -m app.evaluation -k 3
```

本轮备份在 /tmp/repilot2.HRQBeg，包含 pre.json、final.json、focus 和 full，临时目录可能由系统清理。回滚前停止写入并检查后续差异，按该目录中原路径恢复 app/api/v1/{knowledge,tasks,workbench}.py、app/core/config.py、app/db/models/__init__.py、app/evaluation.py、app/mcp_client.py、app/mcp_server.py、app/rag/{indexing,search}.py、tests/{test_document_indexing,test_evaluation,test_evidence_integrity}.py 和两份文档。移出新增的 app/db/models/archived_chunk.py、app/rag/archive.py、tests/test_evidence_timeout.py。已迁移的库保留新增 migrations/versions/a81e00000002_evidence_archive.py 和归档表，旧代码不会读取或继续写入归档。非空归档禁止直接降级删表。

下一优先级是原稿生成前的任务恢复。验收时在领取任务后、采集提交后和模型生成中断进程，重启后每个任务必须在租约截止前恢复或标明可重试，重复执行不产生第二份报告。随后建立独立中文改写集并监控误召回，制定历史证据保留和访问控制方案。

## 第一轮评估记录

## 用户路径

```mermaid
flowchart TD
  UI["main.py → ui/live.js → workbench.launch"] --> T["PostgreSQL AnalysisTask"]
  API["tasks.create → run"] --> T
  T --> B["BackgroundTaskRunner"]
  B -->|Issue| G["GitHub 分页 → 仓库、Issue、评论"]
  G -->|单独调用 index| Q["PostgreSQL 分块 + Qdrant"]
  Q --> R["仓库 BM25 + 向量 → 去重 → Cross-Encoder"]
  G --> A["AnalysisService 组装带行号的证据"]
  R --> A
  D["documents.js → propose → 文档 Agent"] --> P["SQLite 提案 → 用户确认 → decide"]
  P --> K["knowledge.sync → PostgreSQL 文档和分块"]
  K --> S["按包和版本过滤 → BM25 → 异常名优先"]
  B -->|诊断输入| S
  S --> A
  A --> M["模型 → 结构与行号验证 → 可选中文化 → 原报告"]
  M --> V["MCP 回读 → 核验模型"]
  V -->|需修改| L["LangGraph 补检 → 修订 → 复核"]
  V -->|通过| H["工作台 SQLite 事件、原稿、结果 → 浏览器轮询"]
  L --> H
```

文档审阅提供候选和入库，用户另行提交诊断才生成报告。工作台自动启用检索及中文，直接调用 /analyze 默认两者关闭。采集 COMPLETED 仅表示输入就绪。工作台执行失败后有原稿可重试核验，重启时 initialize 标记未完成记录为中断。独立 /revise/stream 使用 NDJSON，工作台使用轮询。旧文档中 Web UI、混合检索和核验未实现的描述已过时，持久队列、自动恢复仍缺失。

## 优先级与取舍

优先处理已复现且能在现有表结构内修复的三项。成本为相对工程量。

|优先级与证据|位置及触发条件|影响与验收|成本|
|---|---|---|---|
|P0 已复现，已修|app/mcp_server.py read_evidence 缺仓库时 chunk 条件为 True|可读范围超过诊断检索。复用 app/rag/search.py knowledge_scope，两种越界样本均拒绝，显式匹配及合法知识库仍可读|低|
|P1 已复现，已修|app/services/background_task.py run 先读后写且异常后直接提交。6 路竞争和 PostgreSQL 除零分别触发|重复采集、历史与数据库不一致。短行锁领取一次，事务失败回滚再锁定 RUNNING 写 FAILED、结束时间，错误不含 SQL|低|
|P1 已复现，已修|app/api/v1/knowledge.py sync_knowledge_base 每次重建全部片段|旧报告无法核验。相同来源及分块保留原 ID、计数并更新标题，改文或换版本不得冒用原 ID|低|
|P1 静态风险|app/mcp_client.py open_evidence_client、EvidenceClient.call 未显式限制初始化和调用时长，workbench.execute 无整体截止时间|工具挂起可能长期停在核验。用挂起的模拟服务验证在配置时限内结束、保留原稿、写一次 duration、可重试且无残留进程|中|
|P1 静态风险|app/services/analysis_service.py build_context 按字符截断，verifier.review_sources 比较完整行|恰好引用半行可能无法复核。用超长单行和边界换行验证每个可选锚点均可逐字回读|中|
|P1 静态风险|app/rag/indexing.py index_document 先 upsert 后提交，点 ID 仅取文档和序号|写入中断可能造成新向量对应旧正文，缩短文档可能遗留点。注入提交失败后排名与正文均须保持旧版本|高|
|P2 实测弱项，原因待验证|app/evaluation.py retrieval 仅用场景标题时命中低|验证中英文词汇差异的影响。固定 50 例，目标标题 Recall@3 ≥ 0.30，保留完整查询 1.00，另用独立样本复核|中|

## 其他链路核对

- app/github/client.py 按页取满后继续，单请求默认 10 秒。ingestion.ingest_issue 取完评论与仓库后才写，写入异常回滚。迁移对仓库名、仓库内 Issue 编号和评论外部 ID 设唯一性约束。顺序重复导入有测试，先查后写仍可能在不同任务并发时冲突，已删除的上游评论不会自动移除。采集和任务完成分两次提交。独立 TaskRunner.run 已有回滚，但未用于工作台或 /run。
- chunker 清洗换行并重叠分块，引用行号相对片段，不能直接当作文件行号。RAGSearchService.search 按仓库核对数据库片段，忽略不存在的点，按两路原始分数最大值合并，量纲不同。空候选时 DashScopeCrossEncoder 直接返回。/search 可显式全局查询，MCP 范围收紧不构成用户鉴权，显式仓库 ID、输入 UUID 和共享知识库仍需部署层控制。
- 引用存在看 claim_map 字段覆盖。可定位要求 validate_citations 绑定来源，再由 review_sources 比对 ID、起始行、原句和 URL。支持程度由 verifier.verify_report 结合预算内邻行判断，citation_quality.substantive_quote 仅做结构筛查。诊断可缺引文，缺项进入修订。revision.final_review 复查修订文本和回复，仍有问题返回 needs_review。模型判断和 evaluation.quality 的字段代理分数均不能证明事实正确。
- 模型提示标明外部文本不可信，工具由程序选择。mcp_host 使用只读工具名单、无网络和无宿主目录挂载的 Docker，调用限制 10 秒。证据服务是本地子进程，提供数据库查询，无任意文件读取工具。run_events 通过 ContextVar 传递事件，工具查询参数及部分异常文本可能进入历史，尚未全面脱敏。report_language 按是否含中文决定翻译，混合语言仍可能漏译。
- app/ablation.py 需要远程向量化和重排，写临时集合。benchmark_workbench.py 调用付费模型并写任务，benchmark_interfaces.py 读取已有历史并运行 Docker。均未运行。默认 evaluation 只读固定语料，未覆盖线上向量检索。

## 同条件验证

基线 106 通过，0 失败，0 跳过。在备份代码上重放最终两个重点测试文件，2 通过、5 失败。修复后这 7 项全部通过，相关集 17 通过，全量 112 通过，0 失败，0 跳过。新增 6 项中，版本隔离在原版已通过，用于防止复用优化引入回归。

|输入与预期|修改前|修改后|
|---|---|---|
|PoolTimeout 单片段，同版本仅改标题再同步，应按旧 ID 回读|首次命中第 1，重同步后找不到|首次命中第 1，旧 ID 原句一致。改为 ReadTimeout 后新证据第 1，旧 ID 失效|
|普通仓库 doc 和 kb 下 issue，省略仓库应拒绝|拒绝 0/2|拒绝 2/2，显式正确仓库均能读，错误仓库均拒绝|
|同一任务 6 路，提交延迟 50 ms，采集抛 TimeoutError，应只执行一次|6 次|1 次，FAILED 且有结束时间|
|采集 SQL 除零，应一致失败|工作台失败，数据库 RUNNING|PENDING → RUNNING → FAILED，工作台失败，仅 duration，无报告事件|
|模拟正常采集、正常流式修订|通过|采集 COMPLETED，独立流 node → tool → result|
|模拟 Stalled 判断需补证|通过|初审 → 补检 → 修订 → 复核，仍为 needs_review，引用 chunk-7 第 1 行。仅验证控制流|

离线评测前后 JSON 逐字节相同。每组 50 例，每例一个目标。下表按 Recall@3、MRR、NDCG@3 排列。

|查询|BM25|异常名优先|
|---|---|---|
|描述和报错|0.8800 / 0.8828 / 0.8652|1.0000 / 0.9567 / 0.9679|
|场景标题|0.1600 / 0.1500 / 0.1526|0.1600 / 0.1500 / 0.1526|

## 复现与回滚

从项目根目录运行，先确保独立测试库已迁移。tests/conftest.py 覆盖测试连接并隔离工作台历史。

```sh
export LLM_API_KEY='' EMBEDDING_API_KEY='' RERANK_API_KEY='' GITHUB_TOKEN='' BRAVE_SEARCH_API_KEY=''
./.venv/bin/python -m pytest tests/test_evidence_integrity.py tests/test_background_task.py tests/test_revision_stream.py tests/test_verifier.py tests/test_document_review.py tests/test_rag_search.py tests/test_workbench_history.py
./.venv/bin/python -m pytest -ra --tb=short
./.venv/bin/python -m app.evaluation -k 3
```

本机临时备份及前后 JSON 在 /tmp/repilot.ZiJqNp，系统清理临时目录后可能失效。回滚前先比对后续修改，仅恢复以下文件。新增 tests/test_evidence_integrity.py 和 docs/system-assessment.md 可移出项目。无需迁移，回滚代码不会恢复此前已被删除的片段。

```sh
for f in app/api/v1/knowledge.py app/mcp_server.py app/rag/search.py app/services/background_task.py tests/test_background_task.py docs/development.md
do
  cp "/tmp/repilot.ZiJqNp/$f" "$f"
done
```
