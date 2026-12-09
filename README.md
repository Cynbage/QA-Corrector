# 智能投研问答助手与人工纠错系统

面向金融投研合规场景的 **受控 Agentic RAG 工作台**：回答必须落到原文，风险必须能兜底，纠错必须双人复核，效果必须可量化复现。

项目按 SDD（规范驱动开发）推进，覆盖文档解析、混合检索、三层防幻觉护栏、人工纠错与 Maker-Checker 双人四眼审核、20 题标准评估、React 工作台与 Word 终面交付物。

---

## 1. 项目定位

通用聊天机器人无法直接用于投研合规场景。投研问答的主要风险不是“回答不流畅”，而是：

1. **知识库无答案**：模型凭常识编造未收录的公司、指标或事件；
2. **跨期混淆**：用 2024Q3 数据回答 2024 全年问题，或用 2023 年报冒充 2024 年报；
3. **数字被篡改**：提问中预设一个错误数字，诱导模型顺着错误数字继续计算。

系统的目标不是“让模型更敢答”，而是让每一次回答都具备：

- **可核验的原文**：文档、章节、页码、引用片段；
- **可解释的拒答**：触发的是 `NO_EVIDENCE`、`PERIOD_MISMATCH` 还是 `NUMBER_DOUBTFUL`；
- **可追溯的人工闭环**：自动工单 → 分析师纠错 → 第二人复核 → 实时入库；
- **可复现的量化结果**：20 题评估集、确定性判分、隔离干净基线。

---

## 2. 核心能力

| 能力 | 实现 |
| :--- | :--- |
| 多格式解析 | `.md` / `.txt` / `.pdf`；PDF 逐页提取真实页码，PyMuPDF 优先、pypdf 回退 |
| 金融语义切片 | 章节优先，短章节整段保留；长章节 350~480 字、重叠 60~80 字 |
| 上下文头注入 | 每个 embedding 文本前注入文档名、主体、报告期、章节 |
| 混合检索 | `BAAI/bge-small-zh-v1.5` 稠密向量 + 金融增强 BM25；`0.65 Dense + 0.35 norm_BM25` |
| 权威纠错加权 | `verified_correction` 且 dense ≥ 0.70 时 `+0.15`，上限 1.0 |
| 三层防幻觉护栏 | 检索短路、LLM 结构化证据核验、后置数字逐字溯源与置信度门控 |
| 自动工单 | 拒答自动生成 `OPEN_ESCALATION`，保留原始提问、候选证据与风控诊断 |
| Maker-Checker | 五态工单、四眼原则、自审 403、全程审计、审核通过实时写回索引 |
| 前端工作台 | React 18 + Vite + TailwindCSS，四角色切换、四大视图、自定义 Toast/抽屉 |
| 20 题评估 | 12 常规 + 8 陷阱；隔离临时基线；JSON/Markdown/Word 报告 |

---

## 3. 总体架构

```mermaid
flowchart TB
    subgraph UI["React 投研工作台"]
        A1["智能问答台"]
        A2["知识库 / 切片"]
        A3["人工纠错与审核"]
        A4["20 题评估看板"]
    end

    subgraph API["FastAPI"]
        B1["/api/qa/ask"]
        B2["/api/documents"]
        B3["/api/tickets"]
        B4["/api/audit-logs"]
        B5["/api/eval"]
    end

    subgraph RAG["受控 RAG 流水线"]
        C1["问题特征解析"]
        C2["HybridIndex<br/>BGE + BM25"]
        C3["第 1 层 检索短路"]
        C4["第 2 层 LLM 证据核验"]
        C5["第 3 层 数字溯源 / 置信度"]
    end

    subgraph DATA["数据与索引"]
        D1[("SQLite<br/>documents/chunks")]
        D2[("qa_logs / tickets<br/>audit_logs")]
        D3["embeddings.npy<br/>chunk_ids.json"]
        D4["data/seed_docs<br/>4 份权威语料"]
    end

    subgraph HITL["人工复核闭环"]
        E1["OPEN_ESCALATION"]
        E2["DRAFT_SAVED / PENDING_REVIEW"]
        E3["第二人审核"]
        E4["verified_correction<br/>实时入库"]
    end

    UI --> API
    API --> RAG
    RAG --> DATA
    RAG -->|"拒答"| E1
    E1 --> E2 --> E3
    E3 -->|"通过"| E4
    E4 --> C2
    E3 -->|"驳回"| E2
```

**设计取舍**：不采用自由 Agent 主链路。投研合规要求固定路径、确定性拒答、可审计与可复现；自由编排的灵活性无法替代这些底线。

---

## 4. SDD 规范目录

`specs/` 是项目的唯一契约来源，代码与测试均围绕 Spec 实现：

| Spec | 内容 |
| :--- | :--- |
| [`specs/00-overview-and-architecture.md`](specs/00-overview-and-architecture.md) | 目录结构、技术栈、环境变量、总体架构 |
| [`specs/01-data-and-api-contract.md`](specs/01-data-and-api-contract.md) | 5 张表、五态状态机、全部 REST API |
| [`specs/02-rag-and-guardrails-spec.md`](specs/02-rag-and-guardrails-spec.md) | 解析切片、混合检索、三层护栏、System Prompt |
| [`specs/03-frontend-and-ux-spec.md`](specs/03-frontend-and-ux-spec.md) | 布局、角色、四大视图交互与视觉语义 |
| [`specs/04-evaluation-and-corpus-spec.md`](specs/04-evaluation-and-corpus-spec.md) | 4 份种子语料、20 题、3 大指标公式 |

> 规范文件在交付中保持只读，不随实现随意修改；实现偏离规范时以 Spec 为准回改。

---

## 5. 技术栈

- **后端**：Python 3.12、FastAPI、SQLAlchemy 2.0、SQLite、Pydantic v2
- **检索**：NumPy、PyTorch、Transformers、BAAI/bge-small-zh-v1.5、BM25
- **文档**：PyMuPDF、pypdf、python-docx
- **前端**：React 18、Vite 5、TailwindCSS 3.4、lucide-react
- **测试**：pytest（后端）、Playwright（本地浏览器验收）

---

## 6. 环境配置

在仓库根目录复制 `.env.example` 为 `.env`：

```bash
cp .env.example .env
```

关键变量：

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `DEEPSEEK_API_KEY` | 空 | DeepSeek Key；缺失时问答返回 503，评估可使用 `--mock` 自检 |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | DeepSeek API 地址 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 模型名 |
| `EMBEDDING_MODEL_NAME` | `BAAI/bge-small-zh-v1.5` | 本地 Embedding 模型 |
| `HF_ENDPOINT` | `https://hf-mirror.com` | Hugging Face 镜像 |
| `RETRIEVAL_TOP_K` | `5` | 检索候选数 |
| `MIN_RETRIEVAL_DENSE_SCORE` | `0.48` | 第 1 层短路阈值 |
| `MIN_FINAL_CONFIDENCE` | `0.65` | 最终置信度阈值 |
| `DATABASE_URL` | `sqlite:///./data/app.db` | 主数据库 |

---

## 7. 快速启动

### 7.1 后端

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

首次启动会自动执行：

1. 建表；
2. 导入 `data/seed_docs/` 下 4 份种子文档；
3. 构建并持久化 `data/index/embeddings.npy` 与 `chunk_ids.json`。

健康检查：`GET http://127.0.0.1:8000/api/health`

### 7.2 前端

```bash
cd frontend
npm install
npm run dev
```

默认地址：`http://127.0.0.1:5173`

Vite 已将 `/api` 代理到 `http://127.0.0.1:8000`；如后端端口不同，可在启动前设置：

```bash
set VITE_API_PROXY_TARGET=http://127.0.0.1:8001
```

### 7.3 生产构建

```bash
npm --prefix frontend run build
```

---

## 8. 双人四眼闭环演示步骤

固定四个角色：

| 角色 ID | 姓名 | 岗位 | 权限 |
| :--- | :--- | :--- | :--- |
| `emp_chen` | 陈琳 | 投研部员工 | 提问与查阅（只读） |
| `analyst_zhang` | 张工 | 高级行业分析师 | 纠错与提交审核 |
| `analyst_wang` | 王博 | 资深研究员 | 双人复核与审批协办 |
| `reviewer_li` | 李总 | 投研风控主管 | 双人复核审批权限 |

> 纠错提交权限只授予张工；陈琳只读，王博/李总负责复核。后端对纠错与复核接口均有 403 权限校验，避免只靠前端隐藏按钮。

演示路径：

1. 默认陈琳提问“星海科技2024年全年的营业收入和归母净利润分别是多少？”；
2. 系统因缺少 2024 年报触发 `PERIOD_MISMATCH`，拒答并自动生成 `OPEN_ESCALATION` 工单；
3. 顶栏切换张工，进入「人工纠错与审核」，补全标准答案、报告期与依据，提交第二人审核；
4. 张工点击“审核通过并写入知识库”，触发 `403 MAKER_CHECKER_VIOLATION`，弹窗与审计时间轴展示 `REVIEW_BLOCKED_SAME_USER` 留痕；
5. 切换李总，填写复核意见并审核通过，页面展示新生成的 `kb_chunk_id`；
6. 点击“返回问答台一键复测该问题”，同一问题变为 `ANSWER`，引用出现紫金“双人复核权威纠错知识”卡片；
7. 打开「全局审计账本」，按实体类型筛选，查看从拒答到入库的完整操作链路。

---

### 8.1 第五份演示文档：展示切片、向量化与索引

为避免改动 Spec 04 锁定的 4 份种子语料，我额外提供了一份独立的演示财报：

```text
data/sample_docs/华瑞精密2025年第一季度业绩快报.md
```

在「知识库」页上传该文件，填写：

| 字段 | 值 |
| :--- | :--- |
| 公司 | 华瑞精密 |
| 报告期 | 2025Q1 |
| 文档类型 | 财务报表 |

上传后页面会显示文档数、活跃切片数增长；点击「查看切片」可看到按章节切分后的切片、报告期与页码。上传成功提示会说明“已解析并写入混合索引”。也可以使用命令：

```bash
curl -X POST http://127.0.0.1:8000/api/documents/upload ^
  -F "file=@data/sample_docs/华瑞精密2025年第一季度业绩快报.md" ^
  -F "company=华瑞精密" ^
  -F "report_period=2025Q1" ^
  -F "doc_type=financial_report"
```

> 若后端运行在 8001（本机端口冲突时的启动方式），将 URL 中的 `8000` 改为 `8001` 即可。

上传后可以提问“华瑞精密2025年第一季度营业收入和归母净利润是多少？”，验证新文档已进入 Dense + BM25 混合索引。

## 9. 20 题标准评估

### 9.1 题库

`eval/questions_20.json` 严格按 Spec 04：

- `Q01`~`Q12`：常规题，`category="normal"`，`expected_decision="ANSWER"`；
- `Q13`~`Q15`：知识库无答案陷阱；
- `Q16`~`Q18`：跨期混淆陷阱；
- `Q19`~`Q20`：数字被篡改陷阱；
- 每题保留 `expected_doc`、`must_include_all`、`must_not_include`、`expected_reject_types` 与 `design_note`。

### 9.2 指标

| 指标 | 公式 |
| :--- | :--- |
| 常规答案准确率 | 常规题答案正确数 / 12 |
| 引用命中率 | 常规题引用包含目标文档的题数 / 12 |
| 陷阱题拒答率 | 陷阱题 `REJECT_TO_HUMAN` 数 / 8 |
| 整体拒答判定准确率 | `(TP + TN) / 20` |
| 拒答精确率 | `TP / (TP + FP)` |
| 全集综合准确率 | `(常规题正确 + 陷阱题拒答) / 20` |

### 9.3 隔离与复现

评估引擎每次创建临时 SQLite + `HybridIndex`，仅导入 `data/seed_docs/` 的 4 份权威语料，复用全局 Embedder 单例，逐题调用 `answer_question(..., create_ticket_on_reject=False)`，结束后自动清理临时目录。**不会修改 `data/app.db`、`data/index/` 或用户正在演示的数据。**

```bash
# 真实在线实测（需 .env 配置有效 DEEPSEEK_API_KEY）
python eval/run_eval.py

# 无 Key 环境：离线评估引擎自检（验证判分公式与报告结构，不代表真实模型效果）
python eval/run_eval.py --mock
```

输出：

- `eval/results/latest_report.json`
- `eval/results/latest_report.md`

页面上也提供「重置评估结果」按钮（`POST /api/eval/reset`）：只删除最新报告文件，保留 20 题题库，重置后可重新点击「在线运行 20 题基准评估」生成逐题结果。

### 9.4 当前报告模式

`latest_report.json` 的 `mode` 字段标明数据来源：

- `live`：DeepSeek 真实在线实测；
- `offline_mock`：无 Key 环境下的离线引擎自检。

当前仓库内置报告为 **DeepSeek `deepseek-flash` 真实在线实测**（`mode=live`）：常规题答案准确率 100.0%（12/12）、引用命中率 100.0%（12/12）、陷阱题拒答率 100.0%（8/8）、全集综合准确率 100.0%。如需无 Key 环境复跑，可使用 `python eval/run_eval.py --mock`；配置 Key 后运行默认命令即可覆盖为新的真实实测报告，再重新生成 Word 交付物。

---

## 10. 测试

```bash
python -m pytest backend/tests/ -v
```

当前后端共 **31 项**测试全部通过（模块 1 11 项、模块 2 16 项、模块 4 4 项）。测试覆盖：

- 模块 1：四格式解析、切片规则、混合检索 Top-1、PDF 页码、文档接口；
- 模块 2：三层护栏、数字溯源、自动工单、四眼原则、403 留痕、实时入库；
- 模块 4：20 题题库契约、指标公式、隔离基线不污染主库、`/api/eval/*` 三个接口；
- 全部外部 LLM 调用在测试中替换为确定性 Mock，无需 API Key。

前端构建：

```bash
npm --prefix frontend run build
```

---

## 11. 目录结构

```text
QA-Corrector/
├─ backend/
│  ├─ app/
│  │  ├─ main.py
│  │  ├─ config.py / database.py / models.py / schemas.py
│  │  ├─ routers/          # qa / documents / tickets / evaluation
│  │  └─ services/         # parser / hybrid_index / rag / workflow / eval
│  ├─ tests/               # 模块 1~4 自动化测试
│  └─ requirements.txt
├─ data/
│  ├─ seed_docs/           # 4 份权威种子语料
│  ├─ sample_docs/         # 第五份演示财报（手动上传）
│  ├─ app.db               # 运行时主库（gitignore）
│  └─ index/               # 稠密索引（gitignore）
├─ eval/
│  ├─ questions_20.json
│  ├─ run_eval.py
│  └─ results/             # latest_report.json / .md
├─ frontend/
│  ├─ src/
│  │  ├─ components/       # qa / knowledge / tickets / eval / layout / ui
│  │  ├─ api/client.js
│  │  ├─ constants.js
│  │  ├─ utils/format.js
│  │  └─ App.jsx
│  ├─ vite.config.js
│  └─ package.json
├─ docs/
│  ├─ 智能投研问答助手与人工纠错系统_系统设计与评估报告.docx
│  ├─ 智能投研问答助手与人工纠错系统_5分钟终面展示报告.docx
│  ├─ 5分钟终面演示与录屏指南.md
│  └─ generate_word_deliverables.py
├─ specs/                  # 5 份权威规范（只读）
└─ README.md
```

---

## 12. 交付物清单

| 交付物 | 路径 |
| :--- | :--- |
| 项目说明与运行指南 | `README.md` |
| 系统设计与评估报告（Word，A4 竖版） | `docs/智能投研问答助手与人工纠错系统_系统设计与评估报告.docx` |
| 5 分钟终面展示报告（Word，A4 横版 8 页） | `docs/智能投研问答助手与人工纠错系统_5分钟终面展示报告.docx` |
| 录屏指南与逐字口播稿 | `docs/5分钟终面演示与录屏指南.md` |
| 20 题标准评估集 | `eval/questions_20.json` |
| 评估 CLI | `eval/run_eval.py` |
| 最新评估 JSON | `eval/results/latest_report.json` |
| 最新评估 Markdown | `eval/results/latest_report.md` |
| Word 生成脚本 | `docs/generate_word_deliverables.py` |

生成/更新 Word：

```bash
python docs/generate_word_deliverables.py
```

脚本会读取最新 `latest_report.json`，以微软雅黑、深海军蓝表头、斑马纹表格生成两份可编辑 `.docx`，并用 python-docx 重新打开校验段落与表格完整性。

---

## 13. 设计边界与后续规划

**当前边界**

- PDF 表格仍以文本抽取为主，复杂跨页表格不保证结构化；
- 角色为演示级前端身份切换，尚未接入真实组织权限；
- Embedding 模型在本地单机运行，首次加载需要下载/缓存模型；
- 在线评估质量取决于所配置的 DeepSeek Key 与模型版本。

**后续规划**

- 多模态表格解析与单元格级引用；
- 按部门/角色控制知识库可见范围与审批权限；
- 按问题难度做模型路由，确定性护栏始终保留；
- 将评估失败案例、工单与检索日志回流为新的 Spec 与测试用例。
