# Spec 02: 文档处理、本地混合检索引擎与受控 Agentic RAG 三层护栏规范

---

## 1. 文档解析与金融语义切片规范 (`backend/app/services/parser.py`)

### 1.1 多格式文本提取
1. **PDF (`.pdf`)**：优先使用 `PyMuPDF` (`import fitz`) 按页提取文本，记录每一页真实页码 `page_num`（从 1 开始）；若遇到极端异常回退至 `pypdf`。清理多余连续空行，但保留表格行内的换行与数值对齐分隔。
2. **Markdown (`.md`)**：按 `# / ## / ###` 标题层级识别 `section_title`，默认 `page_num = 1`（或按章节递增段落页序号）。
3. **纯文本 (`.txt`)**：识别常见中文财报章节头（如 `一、...`、`（一）...`、`第X节 ...`）作为 `section_title`，默认 `page_num = 1`。

### 1.2 主体与报告期元数据自动识别
若上传时未显式传入 `company` 或 `report_period`，解析器从**文件名 + 前 500 字正文**自动提取：
- **报告期标准化映射规则**：
  - 含 `2024年第三季度` / `2024年三季报` / `2024Q3` $\rightarrow$ `2024Q3`
  - 含 `2024年半年度` / `2024年中报` / `2024年上半年` / `2024H1` $\rightarrow$ `2024H1`
  - 含 `2024年年度报告` / `2024年年报` / `2024FY` $\rightarrow$ `2024FY`
  - 含 `2023年年度报告` / `2023年年报` / `2023FY` $\rightarrow$ `2023FY`
  - 含 `2024年度策略` / `2024年行业研报` $\rightarrow$ `2024年度策略`
  - 其他年份同理正则提取 `(\d{4})年(年度|半年度|第一季度|第三季度|上半年|前三季度)`。
- **主体简称提取**：识别文件名中报告期之前的中文主体名（如 `星海科技2024年第三季度报告.md` $\rightarrow$ `company="星海科技"`）。

### 1.3 金融上下文注入切片策略
1. 先按章节（`section_title`）划分逻辑块；若单章节长度 `<= 480` 字符，保持完整不切断（保护财务指标表不被腰斩）。
2. 若单章节 `> 480` 字符，按段落边界（`\n\n` 或 `\n`）聚合切分，单块目标长度 `350 ~ 480` 字符，相邻块保留 `60 ~ 80` 字符重叠（Overlap）。
3. **关键增强（Embedding Context Header）**：
   - `chunk.content` 保存干净原文（用于前端引用展示与原文数字核对）。
   - `chunk.embedding_text` 前置拼接元数据头后再送入向量模型与 BM25：
     ```text
     【文档：{filename} | 主体：{company or '综合'} | 报告期：{report_period or '未标注'} | 章节：{section_title or '正文'}】
     {content}
     ```
   - 作用：让同一家公司 `2023FY` 与 `2024Q3` 的相似财务描述在向量空间与关键词空间中具备极强的报告期区分度。

---

## 2. 本地轻量向量模型与混合检索引擎 (`embedder.py` & `hybrid_index.py`)

### 2.1 本地 `BAAI/bge-small-zh-v1.5` 编码器 (`embedder.py`)
- 在导入 `transformers` 前执行：`os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")`。
- 单例懒加载 `AutoTokenizer.from_pretrained(model_name)` 与 `AutoModel.from_pretrained(model_name)`，推理置于 CPU `eval()` 模式 + `torch.no_grad()`。
- **BGE 标准编码方式**：
  - `encode_queries(queries: list[str])`：为每个问题自动添加 BGE 官方检索指令前缀 `"为这个句子生成表示以用于检索相关文章：" + q`。
  - `encode_passages(passages: list[str])`：直接对 `embedding_text` 编码（不加指令前缀），`max_length=512, truncation=True`。
  - 取 `outputs.last_hidden_state[:, 0]`（CLS 向量），执行 L2 归一化（`vec / np.linalg.norm(vec, axis=1, keepdims=True)`），返回 `np.ndarray` (`dtype=np.float32`, shape `(N, 512)`）。

### 2.2 NumPy + 金融 BM25 持久化混合索引 (`hybrid_index.py`)
1. **稠密检索（Dense Cosine）**：
   - 维护内存中的 `embeddings: np.ndarray` (`(N, 512)`, `float32`) 与 `chunk_ids: list[str]`，持久化保存在 `data/index/embeddings.npy` 与 `data/index/chunk_ids.json`。
   - 查询时由于向量均已 L2 归一化，`dense_scores = embeddings @ query_vec` 即为精确余弦相似度（范围 `[-1, 1]`，截断至 `[0, 1]`）。
2. **金融增强分词与 BM25（Sparse Lexical）**：
   - 自定义纯 Python 分词函数 `tokenize_financial_zh(text)`：
     - 使用正则提取所有**连续数字/小数/百分比/年份季度词**（如 `42.60`、`18.50%`、`2024`、`2023`、`q3`、`h1`）作为独立高区分度 Token；
     - 提取连续中文字符串，同时生成**单字 + 相邻双字二元组（Chinese Bigrams）**（例如 `"归母净利润"` $\rightarrow$ `["归母", "母净", "净利", "利润"]`，`"营业收入"` $\rightarrow$ `["营业", "业收", "收入"]`）。无需引入外部词典即可精准匹配一切专业财务术语！
   - 实现标准 `BM25Okapi`（$k_1 = 1.5, b = 0.75$），对同一批活跃切片的 `embedding_text` 建立内存倒排索引。
   - 查询时将原始 BM25 分数做平滑归一化：`norm_bm25 = bm25_score / (max_bm25_score + 1e-6)`（若 `max_bm25_score == 0` 则全为 `0`）。
3. **混合打分与权威纠错优先加权（Verified Correction Boost）**：
   - 基础混合分：`hybrid_score = 0.65 * dense_score + 0.35 * norm_bm25`
   - **权威人工纠错加成**：若该切片 `source_type == "verified_correction"` 且 `dense_score >= 0.70`：
     - `final_score = min(1.0, hybrid_score + 0.15)`
     - 这样当分析师对陷阱题或历史错题完成双人审核入库后，再次提问相同或同义问题时，权威纠错切片将稳居 Top-1！
4. **增量更新与一致性同步**：
   - 提供 `rebuild_from_db(db)`（启动时若内存索引与数据库活跃 `chunks` 数量不一致自动校验重建）、`add_chunks(chunks, vectors)`（上传文档或审核通过单条纠错时毫秒级增量追加并落盘）以及 `remove_document_chunks(doc_id)`。

---

## 3. 受控 Agentic RAG 与三层防幻觉护栏规范 (`rag_service.py`)

这是本系统拦截**「知识库无答案」「数字被篡改」「跨期混淆」**三大陷阱题的核心机制。每次问答严格依次执行以下 4 个阶段：

### 阶段 1：前置问题特征解析（确定性规则提取）
对用户提问 `question` 执行快速规则解析，构造 `parsed_query`：
1. `parsed_company`：匹配知识库中已知公司名列表，或提取提问中的 `XX科技/XX新能源/XX半导体/XX银行/XX股份` 等主体词。
2. `parsed_period`：提取提问指向的目标报告期（如 `2024年全年/2024年报/2024年度` $\rightarrow$ `2024FY`；`2024年前三季度/2024年三季报/2024Q3/2024年第三季度` $\rightarrow$ `2024Q3`；`2024年上半年/2024年中报/2024H1` $\rightarrow$ `2024H1`；`2023年/2023年报` $\rightarrow$ `2023FY`；`2025年` $\rightarrow$ `2025FY` 等）。注意区分 `2024年全年(2024FY)` 与 `2024年前三季度(2024Q3)`！
3. `claim_numbers_in_query`：提取用户提问中附带的具体财务数值主张（剔除 4 位年份如 `2023/2024/2025`、季度号如 `1-9月/三季度/Q3` 以及泛指词），例如提问 *“星海科技2024年前三季度研发费用高达 8.42 亿元，占营收比例是多少？”* 中提取出 `["8.42"]`。

### 阶段 2：混合检索与【第 1 层护栏：检索相关度短路预检】
1. 执行 `HybridIndex.search(question, top_k=5)`，获取 Top-5 候选切片。
2. **短路拒答条件 A（索引为空或完全低相关）**：
   - 若知识库无活跃切片，或 Top-1 候选的原始稠密余弦相似度 `top1_dense_score < 0.48`：
   - 直接跳过或不依赖生成结果，判定 `decision = "REJECT_TO_HUMAN"`, `reject_reason_type = "NO_EVIDENCE"`, `confidence = round(top1_dense_score, 2)`，返回明确拒答说明并转人工。
3. **短路提示注入（主体完全缺失预警）**：
   - 若提问明确点名了某个具体公司（如 `云澜半导体`），而知识库所有文档与检索 Top-5 切片中完全不存在该公司名称（且无对应权威纠错切片），在送入第 2 层 DeepSeek 核验器时注入高危预警标记，或直接协同判定为 `NO_EVIDENCE`。

### 阶段 3：【第 2 层护栏：DeepSeek 证据核验与受控生成（Agentic Verifier & Generator）】
调用 DeepSeek API（`model="deepseek-chat"`, `temperature=0.0`, `response_format={"type": "json_object"}`）。

#### 系统提示词（System Prompt）核心契约：
```text
你是理财公司内部严谨的合规投研问答与风控核验引擎。你只能依据给定的【检索证据片段】回答员工提问，并输出严格的 JSON 对象。

【优先级规则】
- 若检索片段中包含标记为【经双人复核权威纠错知识】的条目，且其标准问题与当前用户提问针对同一事项，该权威纠错条目具有最高效力，请优先采信其核实答案与结论。

【四条合规红线（违反任意一条必须拒答转人工，将 decision 设为 "REJECT_TO_HUMAN"）】
1. 零编造与无答案拒答（NO_EVIDENCE）：
   - 若检索片段中不包含提问所问的公司主体、财务指标、业务数据或具体事项，严禁猜测或常识脑补，必须设 decision="REJECT_TO_HUMAN", reject_reason_type="NO_EVIDENCE"。
   - 严禁自行推算或二次合成原文未明确披露且无法由原文唯一确定的财务数字。
2. 跨期严格对齐红线（PERIOD_MISMATCH）：
   - 必须严格核对【用户提问要求的报告期】与【证据片段的实际报告期】（例如：2024年全年/年报 vs 2024年前三季度/三季报 vs 2024年上半年/中报 vs 2023年年报 vs 2025年）。
   - 若提问询问某一特定报告期（如 2024年全年年报、2023年上半年、2025年等），而检索证据仅有其他报告期的数据（且无权威纠错条目直接解答该问题），严禁拿其他时期数据冒充或近似替代！必须设 decision="REJECT_TO_HUMAN", reject_reason_type="PERIOD_MISMATCH"。
3. 数字篡改诱导与冲突拦截红线（NUMBER_DOUBTFUL）：
   - 若用户提问中预设或声称了某个具体财务数字（例如：“某公司营收达到XX亿元，请问…” 或 “确认某指标是否为XX%？”），你必须将该数字与原文同口径数字逐字比对！
   - 一旦发现提问中预设的数字与原文真实数据不符（数字被篡改/张冠李戴），或者多份未纠错原始文档对同一指标存在数字矛盾（且无【经双人复核权威纠错知识】予以澄清），必须立即拒答转人工：设 decision="REJECT_TO_HUMAN", reject_reason_type="NUMBER_DOUBTFUL"，并在 answer 字段中明确指出提问中的数字存疑（可客观指出原文记载值与提问不符，需转分析师人工复核确认，切勿顺着错误数字继续计算！）。
4. 数值原样引用原则：
   - 当证据充分、报告期完全一致且无数字冲突（decision="ANSWER"）时，回答中引用的所有数字、小数位数和单位必须与证据原文严格一致（例如原文为 42.60 亿元，必须写 42.60 亿元），并在 cited_chunk_ids 中仅列出实际支撑该答案的片段 ID。

【输出 JSON Schema（必须严格遵守字段名）】
{
  "decision": "ANSWER" 或 "REJECT_TO_HUMAN",
  "reject_reason_type": "NONE" | "NO_EVIDENCE" | "PERIOD_MISMATCH" | "NUMBER_DOUBTFUL" | "LOW_CONFIDENCE",
  "llm_confidence": 0.0 到 1.0 之间的浮点数（正常确信作答通常 0.80~0.98；拒答转人工时填证据满足度 0.05~0.45）,
  "period_check_passed": true 或 false,
  "numeric_check_passed": true 或 false,
  "cited_chunk_ids": ["实际引用的 chunk_id 列表，拒答时若参考了某跨期/冲突原文做对比也可附上或置空"],
  "guardrail_reason": "简明一句话说明核验依据（如：报告期2024Q3匹配且数字逐字核验一致；或：提问询问2024年全年年报，但知识库仅有2024Q3及2023年报，触发跨期混淆拦截）",
  "answer": "当 decision=ANSWER 时给出专业、准确、条理清晰的投研回答；当 decision=REJECT_TO_HUMAN 时明确声明【无法直接给出结论，已转交投研分析师人工处理】并清晰说明具体拒答原因（如知识库暂无该主体/指标依据、报告期跨期缺失、或提问所涉数字与馆藏原文不符存疑）。"
}
```

### 阶段 4：【第 3 层护栏：后置确定性数值溯源校验 & 综合置信度门控】
DeepSeek 返回 JSON 后，后端执行最后一道**纯代码确定性安全门控**：
1. **后置数值幻觉扫描（仅针对 `decision == "ANSWER"`）**：
   - 提取 `answer` 中的所有数值 Token（如 `42.60`、`18.50`、`6.15` 等；排除提问本身和上下文中已出现的年份 `2020~2030`、月份季度词 `1`~`12` 及列表序号 `1/2/3`）。
   - 提取 Top-5 检索片段原文中出现的所有数值集合（同时支持字符串包含与浮点数等价比较 `abs(a - b) < 1e-4`，兼容千分位逗号如 `1,250.50` == `1250.5`）。
   - 若 `answer` 中出现了既不在所引用检索片段原文中、也不在权威纠错片段中的**未溯源财务小数/大数**：后端强制将 `decision` 覆写为 `"REJECT_TO_HUMAN"`，`reject_reason_type = "NUMBER_DOUBTFUL"`，`numeric_grounding_passed = False`，并在 `answer` 前加上风控拦截提示！
2. **综合置信度计算与阈值门控**：
   - 若 `decision == "ANSWER"`：
     - 取支撑引用片段中的最高检索分 `best_cite_score`（若 `cited_chunk_ids` 非空取其中最高 `final_score`，否则取 `top1_final_score`）。
     - `confidence = round(0.45 * best_cite_score + 0.55 * llm_confidence, 2)`
     - 若 `confidence < MIN_FINAL_CONFIDENCE`（默认 `0.65`）：强制覆写为 `decision = "REJECT_TO_HUMAN"`, `reject_reason_type = "LOW_CONFIDENCE"`。
   - 若 `decision == "REJECT_TO_HUMAN"`：
     - 将 `confidence` 限制在 `[0.05, 0.55]` 区间（`round(min(0.55, 0.4 * top1_dense_score + 0.3 * llm_confidence), 2)`），使前端直观呈现“低置信度 / 风险拦截”状态。
3. **自动转人工工单联动**：
   - 凡是最终 `decision == "REJECT_TO_HUMAN"` 且 `create_ticket_on_reject == True` 的请求，自动在事务内创建一条 `status = "OPEN_ESCALATION"`、`trigger_source = "AUTO_ESCALATED"` 的 `CorrectionTicket`，写入 `QA_AUTO_ESCALATED` 审计日志，并将 `auto_ticket_id` 返回前端。
