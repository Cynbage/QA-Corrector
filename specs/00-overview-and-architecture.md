# Spec 00: 智能投研问答助手与人工纠错系统 — 总体架构与工程规范

> **开发范式**：本项目严格遵循 **SDD（Spec-Driven Development，规范驱动开发）** 范式。`specs/` 目录下的全部文档为唯一权威架构与接口契约（Single Source of Truth），所有前后端与评估代码实现必须严格对齐本规范中的字段命名、状态枚举、护栏规则与目录结构。

---

## 1. 业务背景与核心目标

面向理财公司内部投研场景，构建一套基于**研报、财报、公告**的合规知识问答与人工纠错闭环系统：
1. **有据可查**：所有回答必须附带精确原文引用（文档名、报告期、章节/页码、原文摘录）与量化置信度，**严禁编造任何财务数字**。
2. **风险兜底（陷阱拦截）**：当出现**知识库无答案、检索置信度低、涉及跨期混淆、或数字存疑/被篡改诱导**时，系统必须明确拒答并自动生成待人工处理工单。
3. **双人复核闭环（Maker-Checker HITL）**：分析师标记/处理错题并填写正确答案，可选择保存草稿或加入待审核队列；待审核条目必须经**第二人（非同一提交人）**审核确认后，方可自动向量化写入知识库并全程审计留痕。
4. **量化可复现评估**：内置 20 题标准评估集（含至少 5 道三类陷阱题），一键复现统计**答案准确率、引用命中率、拒答准确率**。

---

## 2. 系统总体架构（受控 Agentic RAG + HITL 双人复核闭环）

```mermaid
flowchart TD
    subgraph Offline["1. 文档处理与混合索引层"]
        U["上传 TXT / MD / PDF 或预置语料"] --> P["文档解析器 (PyMuPDF / Markdown Section Parser)"]
        P --> C["金融语义切片器 (注入主体+报告期上下文头)"]
        C --> E["本地轻量向量化 (BAAI/bge-small-zh-v1.5)"]
        C --> B["金融增强分词 BM25 稀疏索引"]
        E --> IDX[("持久化混合索引\nSQLite Chunks + NumPy Float32 + BM25")]
        B --> IDX
    end

    subgraph Online["2. 受控 Agentic RAG 问答与三层护栏内核"]
        Q["员工提问"] --> QP["前置解析：提取目标公司 / 报告期 / 提问内含数字"]
        QP --> RET["混合检索 (0.65 Dense + 0.35 BM25 + 权威纠错加成)"]
        IDX --> RET
        RET --> G1["第1层护栏：检索相关度硬阈值短路预检"]
        G1 -->|通过| LLM["第2层护栏：DeepSeek 证据核验与受控生成\n(零编造 / 跨期对齐核验 / 数字冲突核验)"]
        LLM --> G3["第3层护栏：后置数字逐字溯源校验 & 综合置信度阈值"]
        G1 -->|低置信/无证据| ESC["明确拒答 & 自动创建转人工工单"]
        G3 -->|跨期/数字存疑/低置信| ESC
        G3 -->|核验通过| ANS["返回结构化答案 + 原文引用卡片 + 置信度"]
    end

    subgraph HITL["3. 人工纠错与双人四眼审核闭环 (Maker-Checker)"]
        ANS -->|分析师主动标记错题| TKT["纠错工单 (DRAFT_SAVED / PENDING_REVIEW)"]
        ESC -->|自动进入待处理队列| TKT
        TKT --> ANA["分析师A：填写正确答案 + 选择是否入待审核队列"]
        ANA -->|入队列 PENDING_REVIEW| REV["审核员B（第二人强制校验 reviewer != analyst）"]
        REV -->|审核通过 APPROVED_INDEXED| KBUP["生成权威纠错切片 -> 向量化增量更新索引"]
        KBUP --> IDX
        ANA -.-> AUD[("全程不可篡改审计日志 audit_logs")]
        REV -.-> AUD
        KBUP -.-> AUD
    end
```

---

## 3. 技术栈与运行环境约束

针对本地 Windows + Python 3.12 (`numpy >= 2.0`) + Node.js 环境，技术选型遵循**高可靠、零 C++ 编译踩坑、开箱可复现**原则：

### 3.1 后端技术栈 (`backend/`)
- **Web 框架**：`FastAPI` + `Uvicorn` + `Pydantic v2` + `python-multipart`
- **关系数据库**：`SQLite` (`data/app.db`) + `SQLAlchemy 2.0`（存储文档、切片、问答记录、纠错审核工单、全程审计日志）
- **PDF / 文本解析**：`PyMuPDF` (`import fitz`) 优先，`pypdf` 作为备选回退；原生支持 `.txt`、`.md`、`.pdf`
- **本地轻量向量模型**：使用 `torch` + `transformers` (`AutoTokenizer`, `AutoModel`) 直接加载 `BAAI/bge-small-zh-v1.5`（CLS Pooling + L2 归一化，输出 512 维 `float32` 向量）。
  - **国内网络镜像友好**：默认在模型加载前若环境变量未设置 `HF_ENDPOINT`，自动设置 `os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")`，支持本地缓存优先加载。
- **混合检索引擎（严禁依赖易在 Windows/NumPy 2.x 报错的 `chromadb`）**：
  - **稠密向量存储**：`NumPy` 持久化矩阵（`data/index/embeddings.npy` + `data/index/chunk_ids.json`），基于 L2 归一化矩阵内积实现精确余弦相似度检索，支持线程安全增量追加与软删除重建。
  - **稀疏关键词检索**：纯 Python 实现的金融定制版 `BM25Okapi`（保留完整数字/金额/百分比/年份季度 Token + 中文二元词组 Bigram），与稠密检索加权融合。
- **大模型接口**：通过 `httpx` 直接调用 DeepSeek 官方 OpenAI 兼容接口（`POST {DEEPSEEK_BASE_URL}/chat/completions`，默认模型 `deepseek-chat`，强制 `temperature=0.0` 与 JSON 结构化输出）。

### 3.2 前端技术栈 (`frontend/`)
- `React 18` + `Vite` + `TailwindCSS` + `lucide-react` 图标库
- 开发服务器端口 `5173`，通过 `vite.config.js` 将 `/api` 代理至 `http://127.0.0.1:8000`

---

## 4. 标准仓库目录结构

```text
QA-Corrector/
├── specs/                              # SDD 权威规范文档目录（Single Source of Truth）
│   ├── 00-overview-and-architecture.md
│   ├── 01-data-and-api-contract.md
│   ├── 02-rag-and-guardrails-spec.md
│   ├── 03-frontend-and-ux-spec.md
│   └── 04-evaluation-and-corpus-spec.md
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                     # FastAPI 入口、CORS、生命周期初始化
│   │   ├── config.py                   # 环境变量与阈值配置 (.env 加载)
│   │   ├── database.py                 # SQLAlchemy Engine & Session
│   │   ├── models.py                   # 5 张核心 ORM 数据表模型
│   │   ├── schemas.py                  # Pydantic 请求与响应契约模型
│   │   ├── services/
│   │   │   ├── parser.py               # TXT/MD/PDF 解析与金融语义切片器
│   │   │   ├── embedder.py             # 本地 BAAI/bge-small-zh-v1.5 向量编码器
│   │   │   ├── hybrid_index.py         # NumPy 稠密矩阵 + 金融 BM25 混合检索引擎
│   │   │   ├── llm_client.py           # DeepSeek API 客户端 (含重试与 JSON 解析)
│   │   │   ├── rag_Service.py          # (命名为 rag_service.py) 受控 Agentic RAG + 三层护栏
│   │   │   ├── workflow_service.py     # 人工纠错、四眼复核状态机、知识库回写与审计日志
│   │   │   └── seed_service.py         # 预置 4 份模拟投研文档导入与索引构建
│   │   └── routers/
│   │       ├── documents.py            # 文档上传、预置语料加载、切片预览、删除
│   │       ├── qa.py                   # 智能问答与历史记录
│   │       ├── tickets.py              # 人工纠错工单、四眼审核与审计轨迹
│   │       └── evaluation.py           # 20题评估集查看、触发评估与读取最新报告
│   ├── tests/                          # 后端单元与闭环集成测试 (pytest)
│   └── requirements.txt                # 后端依赖清单
├── frontend/                           # React + Vite + TailwindCSS 前端工程
│   ├── src/
│   │   ├── api/                        # 后端 API 封装
│   │   ├── components/                 # 角色切换器、引用溯源卡片、置信度徽章、审计时间轴等
│   │   ├── pages/                      # 智能问答台、知识库中心、纠错审核台、评估大盘
│   │   ├── App.jsx
│   │   └── main.jsx
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
├── data/
│   ├── seed_docs/                      # 4 份高仿真投研研报/财报/公告原始文档 (.md / .txt / .pdf)
│   ├── uploads/                        # 用户上传文档存储目录
│   ├── index/                          # 持久化向量索引目录 (embeddings.npy, chunk_ids.json)
│   └── app.db                          # SQLite 数据库文件 (运行时自动生成，加入 .gitignore)
├── eval/
│   ├── questions_20.json               # 20 道标准评估集（12 常规题 + 8 三类陷阱题）
│   ├── run_eval.py                     # 独立可复现命令行评估脚本
│   └── results/                        # 评估结果输出目录 (latest_report.json, latest_report.md)
├── docs/                               # 交付物：系统设计与评估报告、5分钟终面展示 PDF 底稿
├── .env.example                        # 环境变量模板
└── README.md                           # 快速启动、架构说明与评估复现指南
```

---

## 5. 环境变量契约 (`.env.example`)

```ini
# DeepSeek 大模型配置
DEEPSEEK_API_KEY=your_deepseek_api_key_here
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat

# 本地轻量 Embedding 配置
EMBEDDING_MODEL_NAME=BAAI/bge-small-zh-v1.5
HF_ENDPOINT=https://hf-mirror.com

# 检索与护栏阈值配置
RETRIEVAL_TOP_K=5
MIN_RETRIEVAL_DENSE_SCORE=0.48
MIN_FINAL_CONFIDENCE=0.65

# 数据库与存储路径
DATABASE_URL=sqlite:///./data/app.db
```
