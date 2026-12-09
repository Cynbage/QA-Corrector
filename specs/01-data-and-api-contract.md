# Spec 01: 数据模型、双人复核状态机与 REST API 契约规范

> 所有数据库表名、字段名、状态枚举以及 HTTP 接口路径、请求体和响应体结构必须与本文档 100% 一致。

---

## 1. 预设演示角色（用于前端一键切换与四眼原则校验）

系统无需复杂的密码登录，前后端统一约定以下 4 个标准角色身份（通过请求体或 Header 传入 `actor_id`、`actor_name`、`actor_role`）：

| `actor_id` | `actor_name` | `actor_role` | 业务职责 |
| :--- | :--- | :--- | :--- |
| `emp_chen` | `陈琳（投研部员工）` | `EMPLOYEE` | 发起日常投研提问、查看带引用的回答与转人工状态 |
| `analyst_zhang` | `张工（高级行业分析师）` | `ANALYST` | 标记错误回答、接单处理转人工问题、填写正确答案并提交审核 |
| `analyst_wang` | `王博（资深研究员）` | `REVIEWER` | 既可作为第二分析师纠错，也可作为第二人复核他人提交的工单 |
| `reviewer_li` | `李总（投研风控主管）` | `REVIEWER` | 审核待确认队列（双人复核确认后自动写入知识库） |

---

## 2. SQLite 数据表模型 (`backend/app/models.py`)

### 2.1 `documents`（知识库文档表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `String(36)` | PK (UUID4) | 文档唯一 ID |
| `filename` | `String(255)` | NOT NULL | 原始文件名（如 `星海科技2024年第三季度报告.md`） |
| `file_type` | `String(20)` | NOT NULL | `txt` \| `md` \| `pdf` \| `correction` |
| `company` | `String(100)` | NULLABLE | 关联公司/主体简称（如 `星海科技`、`华曜新能源`、`宏远消费行业`） |
| `report_period` | `String(50)` | NULLABLE | 标准化报告期（如 `2023FY`、`2024H1`、`2024Q3`、`2024年度策略`） |
| `doc_type` | `String(50)` | NOT NULL | `financial_report` \| `research_report` \| `announcement` \| `verified_qa` |
| `char_count` | `Integer` | NOT NULL, default 0 | 提取纯文本总字符数 |
| `chunk_count` | `Integer` | NOT NULL, default 0 | 有效切片数量 |
| `status` | `String(20)` | NOT NULL, default `'indexed'` | `indexed` \| `failed` |
| `created_at` | `DateTime` | NOT NULL | UTC/本地 ISO 时间戳 |

> **系统内置特殊文档**：当第一条人工纠错审核通过时，系统自动确保存在一条固定 ID 为 `"doc_verified_corrections"`、`filename="经审核人工纠错权威知识库"`、`file_type="correction"`、`doc_type="verified_qa"` 的文档记录，所有审核入库的纠错切片均挂载于该文档下（也可同时继承原问题关联的 `company` 与 `report_period`）。

### 2.2 `chunks`（向量切片表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `String(36)` | PK (UUID4) | 切片唯一 ID |
| `document_id` | `String(36)` | FK(`documents.id`), INDEX | 所属文档 ID |
| `chunk_index` | `Integer` | NOT NULL | 文档内序号（从 0 递增） |
| `content` | `Text` | NOT NULL | 切片正文内容（不含向量化前缀头，用于原文展示） |
| `embedding_text` | `Text` | NOT NULL | 实际送入向量模型的拼接上下文文本 |
| `section_title` | `String(255)` | NULLABLE | 所属章节标题（如 `二、主要会计数据和财务指标`） |
| `page_num` | `Integer` | NULLABLE | 页码（PDF 解析时记录，从 1 开始；TXT/MD 可为 1 或行段号） |
| `company` | `String(100)` | NULLABLE | 继承或解析得到的主体名称 |
| `report_period` | `String(50)` | NULLABLE | 继承或解析得到的报告期 |
| `source_type` | `String(30)` | NOT NULL, default `'document_chunk'` | `document_chunk` \| `verified_correction` |
| `is_active` | `Boolean` | NOT NULL, default `True` | 软删除标记 |
| `created_at` | `DateTime` | NOT NULL | 创建时间 |

### 2.3 `qa_logs`（问答日志表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `String(36)` | PK (UUID4) | 问答记录 ID |
| `question` | `Text` | NOT NULL | 用户原始提问 |
| `asker_id` | `String(50)` | NOT NULL | 提问人 ID |
| `asker_name` | `String(100)` | NOT NULL | 提问人姓名 |
| `parsed_query_json` | `Text` | NOT NULL | JSON：提取的主体、目标报告期、核心指标、提问内嵌数字列表 |
| `decision` | `String(30)` | NOT NULL | `ANSWER` \| `REJECT_TO_HUMAN` |
| `reject_reason_type` | `String(40)` | NOT NULL, default `'NONE'` | `NONE` \| `NO_EVIDENCE` \| `LOW_CONFIDENCE` \| `PERIOD_MISMATCH` \| `NUMBER_DOUBTFUL` |
| `answer` | `Text` | NOT NULL | 最终返回给用户的文本（正常回答或明确拒答说明） |
| `confidence` | `Float` | NOT NULL | 综合置信度 `0.00 ~ 1.00` |
| `citations_json` | `Text` | NOT NULL | JSON 数组：引用片段列表（结构见第 4 节） |
| `guardrail_detail_json` | `Text` | NOT NULL | JSON 对象：三层护栏核验诊断详情 |
| `latency_ms` | `Integer` | NOT NULL | 端到端耗时（毫秒） |
| `created_at` | `DateTime` | NOT NULL | 提问时间 |

### 2.4 `correction_tickets`（人工纠错与审核工单表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `String(36)` | PK (UUID4) | 工单 ID |
| `qa_log_id` | `String(36)` | FK(`qa_logs.id`), INDEX | 关联问答记录 ID |
| `question` | `Text` | NOT NULL | 冗余保存原问题便于检索展示 |
| `original_answer` | `Text` | NOT NULL | 系统原始回答或拒答提示 |
| `original_decision` | `String(30)` | NOT NULL | `ANSWER` \| `REJECT_TO_HUMAN` |
| `trigger_source` | `String(30)` | NOT NULL | `AUTO_ESCALATED`（系统拒答转人工） \| `MANUAL_FLAGGED`（人工标记错误） |
| `trigger_reason` | `String(255)` | NOT NULL | 转人工触发原因说明 |
| `status` | `String(30)` | NOT NULL, INDEX | `OPEN_ESCALATION` \| `DRAFT_SAVED` \| `PENDING_REVIEW` \| `APPROVED_INDEXED` \| `REJECTED` |
| `error_category` | `String(40)` | NULLABLE | `MISSING_KNOWLEDGE` \| `PERIOD_CONFUSION` \| `WRONG_NUMBER` \| `HALLUCINATION` \| `CITATION_ERROR` \| `OTHER` |
| `company` | `String(100)` | NULLABLE | 关联主体（可选，辅助检索） |
| `report_period` | `String(50)` | NULLABLE | 关联报告期（可选，辅助检索） |
| `corrected_answer` | `Text` | NULLABLE | 分析师填写的标准正确答案 |
| `evidence_note` | `Text` | NULLABLE | 分析师填写的权威出处/口径备注 |
| `enqueue_review` | `Boolean` | NOT NULL, default `False` | 是否选择加入待审核队列 |
| `analyst_id` | `String(50)` | NULLABLE | 纠错提交人 ID |
| `analyst_name` | `String(100)` | NULLABLE | 纠错提交人姓名 |
| `corrected_at` | `DateTime` | NULLABLE | 纠错保存/提交时间 |
| `reviewer_id` | `String(50)` | NULLABLE | 第二审核人 ID |
| `reviewer_name` | `String(100)` | NULLABLE | 第二审核人姓名 |
| `review_comment` | `Text` | NULLABLE | 审核意见 |
| `reviewed_at` | `DateTime` | NULLABLE | 审核完成时间 |
| `kb_chunk_id` | `String(36)` | NULLABLE | 审核通过后写入 `chunks` 表的切片 ID |
| `created_at` | `DateTime` | NOT NULL | 工单创建时间 |
| `updated_at` | `DateTime` | NOT NULL | 最后更新时间 |

### 2.5 `audit_logs`（全程审计留痕表 — 只增不改）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `String(36)` | PK (UUID4) | 审计记录 ID |
| `entity_type` | `String(30)` | NOT NULL, INDEX | `DOCUMENT` \| `QA` \| `TICKET` \| `KNOWLEDGE_BASE` |
| `entity_id` | `String(36)` | NOT NULL, INDEX | 关联业务对象 ID（如 `ticket.id` 或 `doc.id`） |
| `action` | `String(50)` | NOT NULL | 审计动作枚举（见下表） |
| `actor_id` | `String(50)` | NOT NULL | 操作人 ID（系统自动动作为 `system`） |
| `actor_name` | `String(100)` | NOT NULL | 操作人姓名（系统自动动作为 `系统风控引擎`） |
| `actor_role` | `String(30)` | NOT NULL | `SYSTEM` \| `EMPLOYEE` \| `ANALYST` \| `REVIEWER` |
| `before_state_json` | `Text` | NULLABLE | 变更前核心状态快照 JSON |
| `after_state_json` | `Text` | NULLABLE | 变更后核心状态快照 JSON |
| `detail` | `Text` | NOT NULL | 人类可读审计摘要 |
| `created_at` | `DateTime` | NOT NULL | 发生时间 |

**标准审计动作枚举 (`action`)**：
- `DOC_UPLOADED` / `DOC_DELETED` / `CORPUS_SEEDED`
- `QA_ANSWERED` / `QA_AUTO_ESCALATED`
- `TICKET_MANUAL_FLAGGED` / `CORRECTION_SAVED_DRAFT` / `CORRECTION_SUBMITTED_FOR_REVIEW`
- `REVIEW_BLOCKED_SAME_USER`（同一人自审被拦截，必须记录留痕！）
- `REVIEW_APPROVED` / `REVIEW_REJECTED`
- `KB_UPDATED_FROM_CORRECTION`

---

## 3. 双人复核（Maker-Checker）工单状态机规范

```mermaid
stateDiagram-v2
    [*] --> OPEN_ESCALATION: 系统问答拒答自动转人工
    [*] --> DRAFT_SAVED: 分析师标记错题(不勾选入审核队列)
    [*] --> PENDING_REVIEW: 分析师标记错题(勾选加入待审核队列)

    OPEN_ESCALATION --> DRAFT_SAVED: 分析师填写答案(enqueue_review=false)
    OPEN_ESCALATION --> PENDING_REVIEW: 分析师填写答案(enqueue_review=true)

    DRAFT_SAVED --> DRAFT_SAVED: 继续编辑草稿(enqueue_review=false)
    DRAFT_SAVED --> PENDING_REVIEW: 提交进入待审核队列(enqueue_review=true)

    PENDING_REVIEW --> APPROVED_INDEXED: 第二人审核通过(reviewer_id != analyst_id)\n自动向量化写入知识库
    PENDING_REVIEW --> REJECTED: 第二人审核驳回(reviewer_id != analyst_id)

    REJECTED --> DRAFT_SAVED: 分析师修改保存草稿
    REJECTED --> PENDING_REVIEW: 分析师修改重新提交审核
    APPROVED_INDEXED --> [*]
```

### 硬性风控校验规则（验收必测）：
1. **非空校验**：当 `enqueue_review=True` 提交待审核时，`corrected_answer` 去除首尾空白后长度必须 `>= 5`，否则返回 `HTTP 400`。
2. **四眼原则（Maker-Checker）强制拦截**：
   - 在 `POST /api/tickets/{ticket_id}/review` 中，必须校验 `ticket.status == "PENDING_REVIEW"`。
   - **核心规则**：若 `request.reviewer_id == ticket.analyst_id`，后端**必须拒绝执行状态流转**，先向 `audit_logs` 写入一条 `action="REVIEW_BLOCKED_SAME_USER"` 的审计日志并 `commit`，随后抛出 `HTTP 403 Forbidden`：
     ```json
     {
       "detail": {
         "code": "MAKER_CHECKER_VIOLATION",
         "message": "违反双人复核（四眼原则）：待审核条目必须由第二人确认，纠错提交人不能审核自己的工单。"
       }
     }
     ```
3. **审核通过自动写回知识库**：
   - 当第二人执行 `action="APPROVE"` 时，在同一业务链路中：
     1. 生成格式化权威纠错文本（同时包含原问题与权威修正答案，确保后续相同或相似提问能高分命中）：
        ```text
        【经双人复核权威纠错知识】
        标准问题：{ticket.question}
        权威核实答案：{ticket.corrected_answer}
        依据与口径说明：{ticket.evidence_note or "经投研分析师纠错与风控复核确认"}
        纠错人：{ticket.analyst_name} | 复核确认人：{reviewer_name}
        ```
     2. 创建 `Chunk` 记录（`document_id="doc_verified_corrections"`, `source_type="verified_correction"`, `section_title="人工纠错权威条目"`, `company=ticket.company`, `report_period=ticket.report_period`）。
     3. 调用本地 `Embedder` 计算向量，并增量更新 `HybridIndex`（内存与磁盘 `embeddings.npy` / `chunk_ids.json` 同步刷新，无需重启服务即可立刻被问答检索到！）。
     4. 更新 `ticket.status = "APPROVED_INDEXED"`、`ticket.kb_chunk_id = chunk.id`，并写入 `REVIEW_APPROVED` 与 `KB_UPDATED_FROM_CORRECTION` 两条审计日志。

---

## 4. RESTful API 接口契约

所有接口统一以 `/api` 为前缀，返回 UTF-8 JSON。

### 4.1 健康检查与系统统计
- **`GET /api/health`**
  - 响应 `200`：
    ```json
    {
      "status": "ok",
      "embedding_model": "BAAI/bge-small-zh-v1.5",
      "llm_model": "deepseek-chat",
      "llm_configured": true,
      "stats": {
        "document_count": 4,
        "active_chunk_count": 42,
        "verified_correction_count": 1,
        "pending_review_count": 2,
        "open_escalation_count": 1
      }
    }
    ```

### 4.2 文档管理接口 (`routers/documents.py`)
1. **`POST /api/documents/seed`**
   - 功能：幂等导入/重置 `data/seed_docs/` 下的预置投研文档并重建基础索引。支持可选参数 `{"reset_all": false}`（`reset_all=true` 时清空全部文档、工单与历史并重新初始化演示环境）。
   - 响应 `200`：`{"seeded_count": 4, "total_chunks": 42, "documents": [...]}`
2. **`POST /api/documents/upload`**
   - 请求：`multipart/form-data`
     - `file`: 上传文件（仅允许 `.txt`, `.md`, `.pdf`）
     - `company`: 可选字符串（为空则自动从文件名/内容识别）
     - `report_period`: 可选字符串（为空则自动识别）
     - `doc_type`: 可选字符串（默认 `financial_report`）
     - `actor_id`: 默认 `analyst_zhang`
     - `actor_name`: 默认 `张工（高级行业分析师）`
   - 响应 `200`：返回新建文档对象及 `chunk_count`。
3. **`GET /api/documents`**
   - 响应 `200`：文档列表（按创建时间倒序，包含 `doc_verified_corrections` 若存在）。
4. **`GET /api/documents/{doc_id}/chunks`**
   - 响应 `200`：该文档下所有 `is_active=True` 的切片列表。
5. **`DELETE /api/documents/{doc_id}`**
   - 功能：软删除该文档切片并同步刷新混合索引，写入 `DOC_DELETED` 审计日志。

### 4.3 智能问答接口 (`routers/qa.py`)
1. **`POST /api/qa/ask`**
   - 请求体：
     ```json
     {
       "question": "星海科技2024年前三季度的营业收入和归母净利润分别是多少？",
       "asker_id": "emp_chen",
       "asker_name": "陈琳（投研部员工）",
       "create_ticket_on_reject": true
     }
     ```
     > 注：日常前端问答默认 `create_ticket_on_reject=true`（拒答时自动生成 `OPEN_ESCALATION` 工单）；批量跑 20 题离线评估时可传 `create_ticket_on_reject=false` 以避免污染演示工单列表。
   - 响应 `200`：
     ```json
     {
       "qa_id": "uuid",
       "question": "...",
       "decision": "ANSWER",
       "reject_reason_type": "NONE",
       "answer": "根据《星海科技2024年第三季度报告》，星海科技2024年前三季度（1-9月）实现营业收入 42.60 亿元，同比增长 18.50%；实现归属于上市公司股东的净利润（归母净利润）6.15 亿元，同比增长 22.40%。",
       "confidence": 0.89,
       "citations": [
         {
           "chunk_id": "uuid",
           "document_id": "uuid",
           "filename": "星海科技2024年第三季度报告.md",
           "section_title": "一、主要财务数据与指标",
           "page_num": 1,
           "company": "星海科技",
           "report_period": "2024Q3",
           "quote": "2024年前三季度（2024年1-9月），公司实现营业收入42.60亿元，较上年同期增长18.50%；归属于上市公司股东的净利润6.15亿元，同比增长22.40%...",
           "score": 0.86,
           "source_type": "document_chunk"
         }
       ],
       "guardrail": {
         "parsed_company": "星海科技",
         "parsed_period": "2024Q3",
         "claim_numbers_in_query": [],
         "top_retrieval_score": 0.86,
         "period_check_passed": true,
         "numeric_grounding_passed": true,
         "has_verified_correction_hit": false,
         "reason": "检索证据充分，报告期（2024Q3）完全匹配，全部财务数字均在原文逐字核验通过。"
       },
       "auto_ticket_id": null,
       "latency_ms": 1850,
       "created_at": "2026-12-09T20:00:00"
     }
     ```
2. **`GET /api/qa/history?limit=30`**
   - 响应 `200`：最近问答记录列表（附带若存在关联 `ticket_id` 与 `ticket_status`）。

### 4.4 人工纠错与审核工作流接口 (`routers/tickets.py`)
1. **`GET /api/tickets?status=ALL`**
   - 支持 `status` 过滤（`ALL` | `OPEN_ESCALATION` | `DRAFT_SAVED` | `PENDING_REVIEW` | `APPROVED_INDEXED` | `REJECTED`），返回列表及各状态计数统计。
2. **`GET /api/tickets/{ticket_id}`**
   - 返回工单完整详情、关联的 `qa_log`（含当时检索到的 `citations`）以及该工单关联的全部 `audit_logs` 时间轴列表。
3. **`POST /api/tickets/from-qa`**（分析师在问答界面主动标记错误答案并提交纠错）
   - 请求体：
     ```json
     {
       "qa_log_id": "uuid",
       "error_category": "WRONG_NUMBER",
       "corrected_answer": "经核实...",
       "evidence_note": "依据公司更正公告第2页...",
       "company": "星海科技",
       "report_period": "2024Q3",
       "enqueue_review": true,
       "analyst_id": "analyst_zhang",
       "analyst_name": "张工（高级行业分析师）"
     }
     ```
   - 行为：若该 `qa_log_id` 已存在未入库（非 `APPROVED_INDEXED`）的工单，则直接更新该工单而非重复创建；根据 `enqueue_review` 置状态为 `PENDING_REVIEW` 或 `DRAFT_SAVED`，记录审计日志。
4. **`PUT /api/tickets/{ticket_id}/correct`**（分析师处理自动转人工工单、编辑草稿或修改被驳回工单）
   - 请求体：
     ```json
     {
       "error_category": "MISSING_KNOWLEDGE",
       "corrected_answer": "经投研部核实...",
       "evidence_note": "依据2024年11月机构调研纪要...",
       "company": "星海科技",
       "report_period": "2024Q3",
       "enqueue_review": true,
       "analyst_id": "analyst_zhang",
       "analyst_name": "张工（高级行业分析师）"
     }
     ```
5. **`POST /api/tickets/{ticket_id}/review`**（第二人审核确认或驳回）
   - 请求体：
     ```json
     {
       "action": "APPROVE",
       "review_comment": "数据与原始公告核对无误，同意更新至投研知识库。",
       "reviewer_id": "reviewer_li",
       "reviewer_name": "李总（投研风控主管）"
     }
     ```
   - `action` 取值：`APPROVE` \| `REJECT`。必须执行四眼原则校验！
6. **`GET /api/audit-logs?limit=100&entity_type=ALL`**
   - 返回全局审计留痕列表（按时间倒序）。

### 4.5 评估基准接口 (`routers/evaluation.py`)
1. **`GET /api/eval/questions`**：返回 `eval/questions_20.json` 中的 20 道评估题列表。
2. **`GET /api/eval/latest`**：读取 `eval/results/latest_report.json` 最新评估报告（若尚未运行则返回 `{"has_report": false}`）。
3. **`POST /api/eval/run`**：在线触发 20 题评估（复用 `eval` 核心评估函数，`create_ticket_on_reject=False`），生成并保存 `eval/results/latest_report.json` 与 `eval/results/latest_report.md`，返回完整统计指标与逐题明细。
