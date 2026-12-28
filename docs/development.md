# RepoPilot AI 开发文档

## 1. 文档目的

本文档记录 RepoPilot AI 当前的开发状态、系统结构、本地运行方式、数据流、测试方法和后续计划。

当前版本已经能够从真实 GitHub Issue 获取只读数据并保存到 PostgreSQL，使用 Qwen 完成 Single-Agent 分析，并把 Issue 文本切分、向量化后写入 Qdrant；报告修订流程已接入 LangGraph，本地只读 MCP Server 提供检索和证据回读。

## 2. 当前完成情况

### 已完成

- FastAPI 应用骨架和健康检查接口
- Pydantic Settings 环境配置
- PostgreSQL Docker Compose 环境
- SQLAlchemy Async 数据访问层
- Alembic 数据库迁移
- Repository、Issue、IssueComment 数据模型
- AnalysisTask 任务模型
- GitHub Issue URL 解析和边界校验
- 异步 GitHub REST API Client
- Issue 和评论分页获取
- GitHub API 错误转换
- Pull Request 过滤
- GitHub 外部 ID 使用 PostgreSQL BIGINT
- GitHub 数据幂等持久化
- TaskRunner 任务状态流转
- 创建任务和查询任务 API
- 离线 Mock 测试
- PostgreSQL 集成测试
- 一次真实 `encode/httpx` Issue 数据采集验证
- AnalysisReport 报告模型和保存服务
- OpenAI-compatible LLM Provider 适配器
- Single-Agent 结构化报告 Fake Model 测试
- Qdrant 向量数据库基础设施
- Document / DocumentChunk 元数据模型
- Qwen/OpenAI-compatible Embedding Provider
- 文本清洗和重叠切分
- DocumentIndexingService：PostgreSQL 元数据和 Qdrant 向量写入
- `POST /api/v1/tasks/{task_id}/index` 索引接口
- `POST /api/v1/search` Top-K 向量检索接口
- Top-K 候选集的可解释关键词 Rerank 和 Top-N 返回
- BM25 关键词召回与 Qdrant 向量召回的合并去重
- DashScope `qwen3-rerank` Cross-Encoder 重排

- 工作台 Web UI、报告引用回读与 LangGraph Supervisor 与有界 Agent Loop
- 官方文档候选审阅、入库及诊断检索

- 真实 Qwen 诊断链路样例验收
- 工作台报告 Human-in-the-Loop 审核
- 可选 Redis 队列、独立 Worker 和阶段恢复

### 尚未完成

- LangGraph 节点级 Checkpoint 和跨主机恢复
- SSE 实时事件流
- Langfuse 和成本追踪
- 自动重试和指数退避

## 3. 当前架构

当前采用模块化单体结构：

```text
FastAPI
   │
   ├── Task API
   │       └── AnalysisTask
   │
   ├── TaskRunner
   │       └── GitHubIngestionService
   │               ├── GitHubClient
   │               └── SQLAlchemy AsyncSession
   │
   └── PostgreSQL
           ├── repositories
           ├── issues
           ├── issue_comments
           ├── analysis_tasks
           └── analysis_reports
```

Qdrant 独立保存 DocumentChunk 的向量和最小引用元数据；PostgreSQL 保存文档正文、Chunk 正文和关系数据。

### 3.1 GitHub Client

文件：

```text
app/github/client.py
app/github/parser.py
app/github/schemas.py
app/github/errors.py
```

职责：

- 解析 GitHub Issue URL
- 调用 GitHub REST API
- 获取 Repository、Issue 和评论
- 处理评论分页
- 添加 API Version 和 Authorization 请求头
- 将网络错误、404、限流和其他 HTTP 错误转换为项目异常
- 将 GitHub JSON 转换为 Pydantic DTO

当前只实现只读操作，不包含评论、Issue、PR 或代码写入能力。

### 3.2 GitHub 数据采集服务

文件：

```text
app/github/ingestion.py
```

职责：

1. 获取 Repository 元数据。
2. 获取 Issue。
3. 拒绝 Pull Request。
4. 获取全部 Issue 评论。
5. 创建或更新 Repository。
6. 创建或更新 Issue。
7. 创建或更新 IssueComment。
8. 提交数据库事务。

该服务通过 GitHub ID 和仓库内 Issue Number 实现重复采集时的幂等更新。

### 3.3 TaskRunner

文件：

```text
app/services/task_runner.py
```

状态流转：

```text
PENDING
   ↓
RUNNING
   ↓
COMPLETED
```

失败时：

```text
RUNNING
   ↓
FAILED
```

当前 TaskRunner 负责 GitHub 数据采集阶段，尚未执行 Agent 分析。

### 3.4 BackgroundTaskRunner

文件：

```text
app/services/background_task.py
```

当前负责：

- 在请求生命周期之外打开新的数据库 Session
- 领取 `PENDING` 任务
- 更新为 `RUNNING`
- 将执行流程推进到 GitHub 采集步骤
- 在采集过程中捕获异常并标记为 `FAILED`
- 捕获未处理异常并标记为 `FAILED`

GitHub 采集入口是：

```python
BackgroundTaskRunner.collect_github_data()
```

该方法已经接入现有的 `GitHubClient` 和 `GitHubIngestionService`。

### 3.5 Single-Agent 分析

文件：

```text
app/agents/model.py
app/services/analysis_service.py
app/schemas/analysis.py
```

流程：

```text
已采集 Issue
  ↓
受控 Prompt
  ↓
LLM Provider
  ↓
AnalysisReportPayload
  ↓
analysis_reports
```

GitHub 内容会被标记为不可信外部输入，模型输出必须通过 Pydantic 校验。

### 3.6 任务 API

文件：

```text
app/api/v1/tasks.py
app/services/task_service.py
app/schemas/task.py
```

接口：

```text
POST /api/v1/tasks
GET  /api/v1/tasks/{task_id}
POST /api/v1/tasks/{task_id}/run
POST /api/v1/tasks/{task_id}/analyze
POST /api/v1/tasks/{task_id}/index
POST /api/v1/search
```

创建任务示例：

```json
{
  "issue_url": "https://github.com/encode/httpx/issues/3782"
}
```

创建任务只登记任务，不立即访问 GitHub。调用 `/run` 后会把任务交给后台执行器，成功后更新为 `COMPLETED`。

## 4. 目录结构

```text
RepoPilot/
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── deps.py
│   │   └── v1/
│   │       ├── router.py
│   │       └── tasks.py
│   ├── core/
│   │   └── config.py
│   ├── db/
│   │   ├── base.py
│   │   ├── session.py
│   │   └── models/
│   ├── github/
│   │   ├── client.py
│   │   ├── errors.py
│   │   ├── ingestion.py
│   │   ├── parser.py
│   │   └── schemas.py
│   ├── schemas/
│   │   ├── analysis.py
│   │   ├── rag.py
│   │   └── task.py
│   ├── agents/
│   │   └── model.py
│   └── services/
│       ├── analysis_service.py
│       ├── task_runner.py
│       └── task_service.py
│   └── rag/
│       ├── chunker.py
│       ├── embedding.py
│       ├── indexing.py
│       └── vector_store.py
├── migrations/
├── scripts/
│   └── ingest_issue.py
├── tests/
│   ├── unit/
│   ├── conftest.py
│   ├── test_database.py
│   ├── test_github_ingestion.py
│   ├── test_task_runner.py
│   └── test_tasks_api.py
├── docker-compose.yml
├── alembic.ini
└── pyproject.toml
```

向量检索相关目录：

```text
app/rag/vector_store.py
```

## 5. 本地环境

### 5.1 环境要求

- Python 3.11+
- Docker
- Docker Compose
- GitHub Personal Access Token（可选，但建议配置）

当前开发环境使用 Python 3.12 和项目本地 `.venv`。如果系统安装了 `uv`，也可以使用 `uv sync --dev`。

### 5.2 环境变量

复制配置文件：

```bash
cp .env.example .env
```

主要变量：

```env
APP_NAME=RepoPilot AI
APP_ENV=development
DEBUG=true
GITHUB_TOKEN=
DATABASE_URL=postgresql+asyncpg://repilot:repilot@localhost:5432/repilot
QDRANT_URL=http://localhost:6333
QDRANT_COLLECTION=repilot_chunks
EMBEDDING_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
EMBEDDING_MODEL=text-embedding-v3
EMBEDDING_DIMENSIONS=1024
```

Token 不得提交到 Git。

自动化测试使用独立的 `repilot-test` 数据库，不会写入真实开发数据库。测试连接配置见 `.env.test.example`，测试运行时由 `tests/conftest.py` 自动设置。

## 6. 启动数据库和应用

启动 PostgreSQL：

```bash
docker compose up -d db
```

启动 Qdrant：

```bash
docker compose up -d qdrant
```

执行数据库迁移：

```bash
./.venv/bin/alembic upgrade head
```

启动 API：

```bash
./.venv/bin/uvicorn app.main:app --reload
```

健康检查：

```bash
curl http://127.0.0.1:8000/health
```

Swagger 文档：

```text
http://127.0.0.1:8000/docs
```

## 7. 真实 Issue 采集

### 7.1 使用 CLI

```bash
./.venv/bin/python scripts/ingest_issue.py \
  https://github.com/encode/httpx/issues/3782
```

CLI 会：

1. 解析 URL。
2. 请求 Repository 元数据。
3. 请求 Issue。
4. 判断是否为 Pull Request。
5. 请求所有评论。
6. 保存到 PostgreSQL。

### 7.2 使用任务 API

创建任务：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tasks \
  -H 'Content-Type: application/json' \
  -d '{"issue_url":"https://github.com/encode/httpx/issues/3782"}'
```

执行任务：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tasks/{task_id}/run
```

查询任务：

```bash
curl http://127.0.0.1:8000/api/v1/tasks/{task_id}
```

### 7.3 建立 Issue 向量索引

必须先完成 `/run`，再调用索引接口。索引接口会读取 PostgreSQL 中的 Issue 和评论，
调用 Qwen Embedding，并将 Chunk 元数据写入 PostgreSQL、向量写入 Qdrant：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tasks/{task_id}/index
```

如果切分策略或 Embedding 模型发生变化，可以强制重建已有索引：

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/tasks/{task_id}/index?force=true"
```

### 7.4 查询相关证据

```bash
curl -X POST http://127.0.0.1:8000/api/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"Why does double cancellation leak active connections?","top_k":3}'
```

查询流程是 BM25 关键词召回 + Query Embedding/Qdrant 向量召回 → 合并去重 →
DashScope `qwen3-rerank` Cross-Encoder → Top-N 返回。

## 8. 数据库模型

### Repository

保存仓库基础信息。GitHub 外部 ID 使用 `BIGINT`。

### Issue

保存 Issue 标题、正文、标签、状态、作者、时间和原始 JSON。`is_pull_request` 用于过滤 GitHub Issues API 返回的 PR。

### IssueComment

保存 Issue 评论。评论 GitHub ID 使用 `BIGINT`，并设置唯一约束。

### AnalysisTask

保存任务输入、状态、当前步骤、错误信息和最终关联的 Repository / Issue ID。

### Document / DocumentChunk

`Document` 保存可检索来源的正文和来源 URL；`DocumentChunk` 保存切分后的文本、
Embedding 模型名、Qdrant point ID 和引用元数据。Qdrant 不作为事实正文的唯一存储。

## 9. 测试

运行全部测试：

```bash
./.venv/bin/python -m pytest
```

当前最后一次验证结果：

```text
129 passed
```

测试类型：

- URL 解析边界测试
- GitHub Client MockTransport 测试
- GitHub API 错误映射测试
- PostgreSQL ORM 集成测试
- GitHub 数据幂等采集测试
- TaskRunner 成功和失败状态测试
- FastAPI 任务 API 测试

测试不会依赖真实 GitHub 网络。真实数据采集通过单独的 CLI 手工验证。

Single-Agent 测试使用 Fake Model，不会调用真实 LLM。

## 10. 当前限制

### 10.1 选择执行方式

不设置 REDIS_URL 时保留进程内执行。使用队列时，先安装 pyproject.toml 依赖、完成数据库迁移，并在项目根目录执行以下命令。Worker 与 API 必须在同一台 macOS 或 Linux 主机使用相同的数据库和历史文件。默认历史为 .repilot/history.sqlite3，可用 WORKBENCH_STORE 指定相同的绝对路径。

```bash
docker compose up -d db redis
export REDIS_URL=redis://127.0.0.1:6379/0
./.venv/bin/python -m app.worker
```

在第二个终端运行以下命令。使用仓库向量检索时另启动 Qdrant。

```bash
export REDIS_URL=redis://127.0.0.1:6379/0
./.venv/bin/uvicorn app.main:app
```

工作台提交、重新核验和任务 /run 走队列。/run 仅采集，独立分析与核验接口仍同步响应。Redis 列表 repilot:jobs:v1 仅传任务 UUID，SQLite 的 jobs 表记录待交付任务。没有 Worker 时不会执行。重启后 Worker 扫描未确认记录，每条约 30 秒后可再次投递，实际等待还取决于积压。使用本地文件锁防止同一任务同时执行。Redis 需按部署隔离，切换模式前先排空队列，避免新旧进程同时处理。Worker 支持 --once 单次消费。真实模型基准脚本 benchmark_workbench 使用独立临时历史，运行时设置 REDIS_URL 为空。

### 10.2 真实模型验收

配置 LLM_API_KEY 并迁移本机 repilot-test。运行 `./.venv/bin/python -m scripts.accept_live --live` 会调用收费模型，写入测试库，使用临时工作台历史且不执行人工批准。公开 HTTPX 样例通过 ASGI 接口同步证据、提交诊断、调用真实模型和本地证据 MCP、复核并逐条验证引用。隔离用版本标签不代表实际 HTTPX 版本。脚本要求保存原稿、返回核验记录和用量、存在充分支持的引文、锚点全部匹配且进入等待人工审核。退出成功不表示所有结论已通过。常规 pytest 不调用收费模型。

### 10.3 当前索引范围有限

Issue 索引需显式建立。仓库查询支持混合召回和重排，诊断查询走知识库 BM25 和异常名优先排序。官方文档经确认入库。同一 URL、包版本、来源类型、文件路径、提交及分块内容不变时，重复同步保留片段 ID，计数仍包含复用片段。来源或分块改变时先将旧片段写入 archived_chunks，再替换当前索引。Issue 文档重建索引也会归档。历史片段只按原 chunk ID 回读，不参与检索。
MCP 回读 chunk 时，省略仓库只允许 kb 所有者下的 doc、release、source，普通仓库必须传匹配的仓库 ID。

部署本次版本前，在目标数据库运行 `./.venv/bin/alembic upgrade head`，确认版本为 a81e00000002 后再启动 API 和证据 MCP。独立测试库也要迁移。新增表没有历史回填，无法找回升级前已被替换的片段。保留旧片段会增加存储，按数据库正文同级保护。归档非空时禁止直接降级删表。

### 10.4 缺少自动重试

GitHubClient 当前有超时和错误转换，但还没有完整的指数退避与重试策略。

证据 MCP 的启动和初始化由 MCP_INIT_TIMEOUT 控制，默认 15 秒。每次工具调用由 MCP_TOOL_TIMEOUT 控制，默认 90 秒。工作台每轮核验与修订由 REVISION_TIMEOUT 控制，默认 300 秒。均为正有限秒数。资源清理可能额外耗时。独立 verify 和 revise 遇到证据超时返回 504，流式入口保留 error 事件。工作台保留原稿，在历史记录中点击“从已保存报告重新核验”即可重试。重试从初审开始，不续跑某条工具调用。

### 10.5 并发与故障恢复

工作台和 /run 使用 BackgroundTaskRunner，通过 PostgreSQL 行锁领取 PENDING 任务，在访问 GitHub 前释放锁。采集异常会先回滚再写 FAILED 和结束时间。队列模式在进程退出后可重新领取中断的采集，并尽量复用 PostgreSQL 中已保存的报告。外部调用已完成但事务未提交时可能重复计费。独立 TaskRunner 不在此路径中。

## 11. 下一阶段计划

详见[系统评估与复现记录](system-assessment.md)。优先补齐审核人身份校验、独立中文查询集和节点级恢复。

### 报告核验与有界修订

对已生成带引用报告的任务调用 `POST /api/v1/tasks/{task_id}/revise`。
接口使用 LangGraph StateGraph，响应中的 `node_trace` 按顺序记录实际完成的节点。
接口先逐条核验原报告及回复草稿。若全部通过，返回 `unchanged`。
若存在部分支持、证据不足或语气过强的判断，Supervisor 根据最近核验结果选出需修订的字段，每轮按仓库或诊断知识库范围补检一次。
分析 Agent 结合原引文与检索片段修订指定字段和回复，随后独立核验修订稿。
REVISION_MAX_ROUNDS 默认 2，可设 1 至 4。每轮复核后由确定性 Supervisor 决定继续或停止。stop_reason 为 verified、limit 或 no_progress，分别表示核验通过、轮次用尽、报告无变化。supervisor 事件保留每轮决策。
响应中的 `query` 和 `retrieved_chunks` 记录最后一次查询和命中片段，`before`、`report`
和 `after` 分别保存初审、修订文本与复核结果。复核通过返回 `revised`，
仍有问题返回 `needs_review` 并结束本轮。接口返回候选修订稿，数据库保留原报告。

### 通过 MCP 读取证据

在项目根目录安装项目依赖后，将支持 stdio 的 MCP 客户端配置为用项目虚拟环境的 Python
执行 `-m app.mcp_server`，工作目录设为项目根目录，以便加载项目的 `.env`。
本地命令为 `./.venv/bin/python -m app.mcp_server`，客户端通过标准输入输出通信。

- `search_evidence(repository_id, query)` 调用现有混合检索服务，返回最多五个片段及证据 ID。依赖已建立的索引、PostgreSQL、Qdrant 和配置的向量化与重排服务。
- `read_evidence(repository_id, evidence_id, start_line, line_count)` 从 PostgreSQL 按仓库读取 issue、comment 或 chunk。行号从 1 开始，默认返回 20 行，最多 100 行。可用报告里的 evidence_id 和 line 精确取回引文。

LangGraph 的每次修订运行使用一个本地 stdio MCP 会话。初审与复核分别通过
`read_evidence` 按仓库、证据 ID 和行号回读每条引文，核对来源和原句后交给模型判读。
出现不一致时停止本次运行。补检节点通过同一会话调用一次 `search_evidence`。
`/revise` 响应中的 `node_trace` 记录已执行节点，`tool_calls` 按调用顺序记录节点、
工具名和参数；独立的 `/verify` 接口也会回读原文。

核验时，普通引文读取前 4 行和后 5 行，井号开头的标题类引文向后读 24 行。
锚点原句仍逐字校验。超出模型输入预算时优先保留锚点，再按离锚点的距离
为各引文分配上下文。`reviews[].context_lines` 是实际传给模型的邻行行号。

### 工作台任务历史

工作台使用 `POST /api/v1/workbench` 创建后台任务。浏览器通过
`GET /api/v1/workbench` 和 `GET /api/v1/workbench/{id}` 读取任务列表与运行快照。
进度、节点进入事件、MCP 调用参数、原稿与修订结果保存在项目的
`.repilot/history.sqlite3`。任务链接包含 run 参数，可直接重新打开。
关闭页面后任务继续执行；服务进程重启后可查看已保存记录，中断的任务显示为中断。

### 工作台人工审核

新工作台任务产生候选后进入“等待人工审核”。在“分析报告”查看原稿、核验结果及候选，填写依据并确认通过或驳回。API 为 POST /api/v1/workbench/{id}/review，请求体示例为 `{"decision":"reject","reason":"结论超出引用范围"}`。decision 允许 approve 或 reject，reason 去空白后为 1 至 2000 字符。决定、时间和事件持久化。重复决定返回 409，缺理由返回 422。通过后可用内置 PDF 导出，驳回为终态。旧历史兼容，机器核验状态保持原值。仅用于可信本地环境，没有多用户身份校验，前端导出限制不构成访问控制。

### 诊断输入

工作台和任务 API 接受 description，以及可选的 stack_trace、package、version、
environment、related_link 和 issue_url。仅提供 issue_url 也可创建原有 Issue 任务。
输入原文保存在 analysis_tasks.diagnostic_input，证据编号为 input-{任务 UUID}。
read_evidence 按同一文本的行号回读。没有 Issue 的任务直接生成分析报告；
当前尚无针对自由文本自动选择仓库知识库的逻辑。

### MCP Host 会话

构建本地 MCP 工具镜像后，在工作台展开「MCP 多轮诊断」。

```bash
docker build -t repopilot-mcp-sandbox:local mcp_sandbox
```

首次输入可用 `HTTPX 0.28.1 报 httpx.PoolTimeout`，下一轮可用
`对比上一轮，现在报 httpx.ReadTimeout`。Host 识别诊断或比较意图，
通过 LangGraph 并行提取异常和版本，汇合后检查信息，按条件追问或比较。
会话在 SQLite 中保存最近一轮工具参数和结果，通过会话 ID 恢复。
对应 API 为 `POST /api/v1/mcp-host/sessions`、
`GET /api/v1/mcp-host/sessions/{id}` 和 `POST /api/v1/mcp-host/sessions/{id}/turns`。

新 Host 通过 MCP stdio 发现工具，以服务名限定名称并校验允许列表。
每个 Server 单独运行于无网络、只读根文件系统、非 root 的 Docker 容器，
无宿主目录挂载和应用凭证。容器限制 CPU、内存、进程数和临时存储，
调用超时或失败时清理容器。报告流程的证据 MCP Server 目前仍使用原本的
本地进程，依赖 PostgreSQL、Qdrant 和模型服务。

### 文档 Agent 网页查找

工作台的「查找官方文档」调用本地 stdio MCP Server 的只读工具
`search_web`。Python 主次版本可直接查询 Python 官方文档站索引。
第三方库可通过 PyPI 发布元数据定位官方 GitHub 仓库，再搜索对应版本标签的文档索引。
配置 `BRAVE_SEARCH_API_KEY` 后，工具使用 Brave 网页索引。
调用失败或缺少可用网页时，Agent 继续尝试读取对应版本的官方 GitHub 仓库。

MCP 只做搜索，Agent 会核对链接的官方来源和版本再读取正文。
候选链接仍须用户确认才写入知识库。网页查找 MCP 需要网络，
以单独的本地进程启动，使用固定的上游搜索地址和独立的搜索配置。

### 中文报告与 PDF

工作台以简体中文输出报告正文。生成或修订时若仍有英文段落，会补做翻译，
保留证据原句、行号和来源。打开任务的「分析报告」视图，点击「保存为 PDF」
进入 A4 预览，再从浏览器打印对话框选择保存。历史报告按已保存的语言展示。

### 自动化评测

在项目根目录使用虚拟环境运行。默认只读本地数据，输出 JSON。

```sh
python -m app.evaluation -k 3 > retrieval.json
python -m app.evaluation --run UUID1 --run UUID2 > audit.json
python -m app.evaluation --live --case pool-timeout > live.json
```

省略 --case 可测试全部样本。--live 会创建工作台任务、调用已配置的模型并产生费用，依赖运行中的数据库及已导入的知识库。记录标准错误输出中的任务 ID，复查时用 --run。存在未完成任务时仍输出 JSON 并返回退出码 1。运行时避免重启服务。对照时固定解释器、HTTPX、模型、知识库和样本集合。

- retrieval 使用原始描述和报错，symptoms 使用中文场景标题。每例标注一个目标片段，在固定英文快照中检索。bm25 是原始基线，bm25_exception 与诊断知识库共用 rank_diagnostic。未识别出明确异常名时保留原查询并扩展中英术语，再按 BM25 和异常名优先策略排序。Recall@K 是前 K 项覆盖的相关文档比例，MRR 使用完整候选排名，NDCG@K 用二元相关性和对数折扣，均按查询取平均。未覆盖 Qdrant、网页搜索或线上文档分块。
- Agent 指标独立来自指定任务的核验记录。Faithfulness 为字段级代理指标，有至少一条充分支持且无夸大引文的字段数除以需核验字段数，缺引文也计入分母。引文支撑率按引文逐条计算，均跨任务汇总。核验可用邻近行，不等于人工事实准确率。回复草稿单独影响复核状态。
- 修订成功率仅统计已返回复核结果的任务，分子为 revised，初审通过和未完成任务不计。另看 incomplete，避免忽略运行失败。Token 为模型服务返回的聊天调用总量，不含向量与重排。耗时从后台执行开始至保存结果，单位为秒，不含浏览器和排队。重试或缺数据记 null。P95 使用最近秩法，小样本只作调试。

### 50 条报错检索消融

使用 Python 3.12 和 HTTPX 0.28.1 实际触发的 50 个最小复现。数据为构造的真实异常，未采集用户生产日志。异常名按 API 名规范化，部分动态路径及内存地址使用占位符。每条标注 official_url、evidence_id 和 evidence。数据集中的 reproduction 只供查看，评测不会执行输入代码。

固定文档快照 rag_corpus.json 来自 [Python 3.12 标准库](https://docs.python.org/3.12/library/) 和 [HTTPX 异常文档](https://www.python-httpx.org/exceptions/)，保留来源链接、异常标识与正文，合并空白并截取相关段落。HTTPX 页面未按版本发布，0.28.1 指复现环境。版权许可见 [Python](licenses/python-3.12.txt) 和 [HTTPX](licenses/httpx-0.28.1.txt)。每个问题有一个指定的目标片段，其他可能相关的段落不计命中。

```sh
# 需完成数据库迁移，启动 PostgreSQL 与 Qdrant，并配置 Embedding 和 Rerank 模型
python -m app.ablation > ablation.json
```

该命令调用远程模型并产生费用。索引仅包含文档标识与官方正文。使用临时仓库和独立 Qdrant 集合，结束后回滚 PostgreSQL 并删除本次集合。进程强制退出可能遗留 ablation_ 前缀的集合。使用项目文档分块器和索引服务，批量计算向量。检索输入为描述与报错，不传复现代码、目标链接、证据或答案。四组从同一次 RAGSearchService 调用记录各阶段排名，非四次独立计时。

- BM25 和 Qdrant 余弦召回各取 10 条。混合组按现有生产逻辑以 chunk_id 去重，取两种原始分数的最大值降序排列。两种分值未归一化，可能偏向 BM25。
- Rerank 对去重后的全部候选（最多 20 条）执行 Cross-Encoder 重排。所有组以相同深度 10 计算 MRR@10，按查询宏平均，未命中记零。每条只有一个正例，Recall@K 等同于命中率，NDCG@K 取对数折扣。
- 这是检索消融，无报告生成或核验，不评估回答忠实度。默认工作台的自由文本诊断仍沿用原有检索策略。旧版 python -m app.evaluation 的离线比较也已改用新语料，symptoms 使用中文场景标题，历史 5 条基准不能直接横比。--live 默认将创建 50 个诊断任务。
