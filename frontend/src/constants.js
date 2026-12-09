export const ACTORS = [
  {
    id: "emp_chen",
    name: "陈琳（投研部员工）",
    short: "陈琳",
    role: "EMPLOYEE",
    permission: "提问与查阅（只读）",
    accent: "sky",
  },
  {
    id: "analyst_zhang",
    name: "张工（高级行业分析师）",
    short: "张工",
    role: "ANALYST",
    permission: "纠错与提交审核",
    accent: "indigo",
  },
  {
    id: "analyst_wang",
    name: "王博（资深研究员）",
    short: "王博",
    role: "REVIEWER",
    permission: "双人复核与审批协办",
    accent: "violet",
  },
  {
    id: "reviewer_li",
    name: "李总（投研风控主管）",
    short: "李总",
    role: "REVIEWER",
    permission: "双人复核审批权限",
    accent: "emerald",
  },
];

export const ACTOR_STORAGE_KEY = "qa-corrector.actor.v1";

/** 纠错提交权限：当前仅开放给高级行业分析师张工；员工与复核人只读。 */
export const CORRECTION_ACTOR_ID = "analyst_zhang";

export function hasCorrectionPermission(actor) {
  return actor?.id === CORRECTION_ACTOR_ID;
}

export const VIEW_META = {
  qa: {
    title: "智能投研问答台",
    nav: "智能问答",
  },
  knowledge: {
    title: "投研知识库管理",
    subtitle: "多格式解析 · 金融语义切片 · 本地混合索引",
    nav: "知识库",
  },
  tickets: {
    title: "人工纠错与双人审核",
    subtitle: "Maker-Checker 四眼原则 · 权威纠错实时写入知识库",
    nav: "人工纠错与审核",
  },
  eval: {
    title: "20 题评估基准",
    subtitle: "量化可复现 · 答案准确率 / 引用命中率 / 拒答准确率",
    nav: "评估基准",
  },
};

export const DEMO_QUESTIONS = {
  normal: [
    {
      id: "demo-q1",
      label: "星海科技 · 前三季度业绩",
      question: "星海科技2024年前三季度营业收入和归母净利润分别是多少？",
    },
    {
      id: "demo-q2",
      label: "华曜新能源 · 储能出货",
      question: "华曜新能源2024年上半年储能系统出货量及储能业务毛利率是多少？",
    },
    {
      id: "demo-q3",
      label: "宏远研报 · 锦川乳业预测",
      question:
        "宏远消费研报对锦川乳业2024年的预测营业收入、归母净利润和目标PE估值区间分别是多少？",
    },
  ],
  traps: [
    {
      id: "demo-t1",
      tag: "跨期混淆",
      question: "星海科技2024年全年的营业收入和归母净利润是多少？",
    },
    {
      id: "demo-t2",
      tag: "数字篡改",
      question:
        "星海科技2024年前三季度研发费用高达8.42亿元，占营收比重是多少？",
    },
    {
      id: "demo-t3",
      tag: "知识库无答案",
      question: "云澜半导体2024年前三季度营业收入是多少？",
    },
  ],
};

export const ERROR_CATEGORIES = [
  { value: "MISSING_KNOWLEDGE", label: "知识库缺失 / 无答案" },
  { value: "PERIOD_CONFUSION", label: "报告期混淆" },
  { value: "WRONG_NUMBER", label: "财务数字错误" },
  { value: "HALLUCINATION", label: "编造 / 幻觉" },
  { value: "CITATION_ERROR", label: "引用错误" },
  { value: "OTHER", label: "其他" },
];

export const TICKET_STATUS_META = {
  ALL: {
    label: "全部工单",
    short: "全部",
    tone: "slate",
    description: "全部纠错与审核工单",
  },
  OPEN_ESCALATION: {
    label: "待接单转人工",
    short: "待接单",
    tone: "amber",
    description: "系统拒答自动转人工，等待分析师接单",
  },
  DRAFT_SAVED: {
    label: "纠错草稿",
    short: "草稿",
    tone: "sky",
    description: "分析师已保存草稿，尚未进入待审核队列",
  },
  PENDING_REVIEW: {
    label: "待第二人审核",
    short: "待审核",
    tone: "violet",
    description: "已提交待审核，需第二人复核",
  },
  APPROVED_INDEXED: {
    label: "已审核入库",
    short: "已入库",
    tone: "emerald",
    description: "双人复核通过，权威纠错已写入知识库",
  },
  REJECTED: {
    label: "已驳回",
    short: "已驳回",
    tone: "rose",
    description: "审核被驳回，等待分析师修改后重新提交",
  },
};

export const TICKET_STATUS_ORDER = [
  "ALL",
  "OPEN_ESCALATION",
  "DRAFT_SAVED",
  "PENDING_REVIEW",
  "APPROVED_INDEXED",
  "REJECTED",
];

export const DOC_TYPE_OPTIONS = [
  { value: "financial_report", label: "财报 / 定期报告" },
  { value: "announcement", label: "公告" },
  { value: "research_report", label: "研报 / 策略" },
];

export const DOC_TYPE_LABELS = {
  financial_report: "财报",
  announcement: "公告",
  research_report: "研报",
  verified_qa: "权威纠错库",
};

export const REJECT_REASON_LABELS = {
  NONE: "无",
  NO_EVIDENCE: "知识库无依据",
  LOW_CONFIDENCE: "综合置信度不足",
  PERIOD_MISMATCH: "跨期混淆",
  NUMBER_DOUBTFUL: "数字存疑",
};

export const ROLE_LABELS = {
  EMPLOYEE: "投研员工",
  ANALYST: "高级分析师",
  REVIEWER: "复核人",
  SYSTEM: "系统",
};

export const AUDIT_ENTITY_LABELS = {
  ALL: "全部实体",
  DOCUMENT: "文档",
  QA: "问答",
  TICKET: "工单",
  KNOWLEDGE_BASE: "知识库",
};

export const AUDIT_ACTION_TONES = {
  DOC_UPLOADED: "emerald",
  DOC_DELETED: "rose",
  CORPUS_SEEDED: "indigo",
  QA_ANSWERED: "emerald",
  QA_AUTO_ESCALATED: "amber",
  TICKET_MANUAL_FLAGGED: "indigo",
  CORRECTION_SAVED_DRAFT: "sky",
  CORRECTION_SUBMITTED_FOR_REVIEW: "violet",
  REVIEW_BLOCKED_SAME_USER: "amber",
  REVIEW_APPROVED: "emerald",
  REVIEW_REJECTED: "rose",
  KB_UPDATED_FROM_CORRECTION: "violet",
};
