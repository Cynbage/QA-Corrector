const BASE = "/api";

export class ApiError extends Error {
  constructor(message, { status, detail, code } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.code = code || detail?.code;
  }
}

function buildUrl(path, query) {
  if (!query) return `${BASE}${path}`;
  const params = new URLSearchParams();
  Object.entries(query).forEach(([key, value]) => {
    if (value === undefined || value === null || value === "") return;
    params.set(key, value);
  });
  const qs = params.toString();
  return `${BASE}${path}${qs ? `?${qs}` : ""}`;
}

async function request(path, { method = "GET", json, formData, query } = {}) {
  const headers = {};
  let body;
  if (formData) {
    body = formData;
  } else if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  }

  let response;
  try {
    response = await fetch(buildUrl(path, query), { method, headers, body });
  } catch (error) {
    throw new ApiError("无法连接后端服务，请确认 FastAPI 已在 8000 端口启动。", {
      status: 0,
    });
  }

  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }

  if (!response.ok) {
    const detail = payload?.detail ?? payload;
    const message =
      (typeof detail === "string" && detail) ||
      detail?.message ||
      (Array.isArray(detail) ? detail.map((item) => item.msg).join("；") : "") ||
      `请求失败（HTTP ${response.status}）`;
    throw new ApiError(message, {
      status: response.status,
      detail,
      code: detail?.code,
    });
  }
  return payload;
}

export const api = {
  getHealth: () => request("/health"),

  askQuestion: ({ question, actor, createTicketOnReject = true }) =>
    request("/qa/ask", {
      method: "POST",
      json: {
        question,
        asker_id: actor?.id || "emp_chen",
        asker_name: actor?.name || "陈琳（投研部员工）",
        create_ticket_on_reject: createTicketOnReject,
      },
    }),

  getQaHistory: (limit = 30) => request("/qa/history", { query: { limit } }),

  listDocuments: () => request("/documents"),

  seedCorpus: (resetAll = false) =>
    request("/documents/seed", {
      method: "POST",
      json: { reset_all: resetAll },
    }),

  uploadDocument: ({ file, company, reportPeriod, docType, actor }) => {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("company", company || "");
    formData.append("report_period", reportPeriod || "");
    formData.append("doc_type", docType || "financial_report");
    formData.append("actor_id", actor?.id || "analyst_zhang");
    formData.append("actor_name", actor?.name || "张工（高级行业分析师）");
    return request("/documents/upload", { method: "POST", formData });
  },

  getDocumentChunks: (documentId) =>
    request(`/documents/${documentId}/chunks`),

  deleteDocument: (documentId, actor) =>
    request(`/documents/${documentId}`, {
      method: "DELETE",
      query: {
        actor_id: actor?.id || "analyst_zhang",
        actor_name: actor?.name || "张工（高级行业分析师）",
      },
    }),

  listTickets: (status = "ALL") =>
    request("/tickets", { query: { status } }),

  getTicket: (ticketId) => request(`/tickets/${ticketId}`),

  createTicketFromQa: ({
    qaLogId,
    errorCategory,
    correctedAnswer,
    evidenceNote,
    company,
    reportPeriod,
    enqueueReview,
    actor,
  }) =>
    request("/tickets/from-qa", {
      method: "POST",
      json: {
        qa_log_id: qaLogId,
        error_category: errorCategory || null,
        corrected_answer: correctedAnswer ?? null,
        evidence_note: evidenceNote ?? null,
        company: company || null,
        report_period: reportPeriod || null,
        enqueue_review: Boolean(enqueueReview),
        analyst_id: actor?.id || "analyst_zhang",
        analyst_name: actor?.name || "张工（高级行业分析师）",
      },
    }),

  correctTicket: ({
    ticketId,
    errorCategory,
    correctedAnswer,
    evidenceNote,
    company,
    reportPeriod,
    enqueueReview,
    actor,
  }) =>
    request(`/tickets/${ticketId}/correct`, {
      method: "PUT",
      json: {
        error_category: errorCategory || null,
        corrected_answer: correctedAnswer ?? null,
        evidence_note: evidenceNote ?? null,
        company: company || null,
        report_period: reportPeriod || null,
        enqueue_review: Boolean(enqueueReview),
        analyst_id: actor?.id || "analyst_zhang",
        analyst_name: actor?.name || "张工（高级行业分析师）",
      },
    }),

  reviewTicket: ({ ticketId, action, reviewComment, actor }) =>
    request(`/tickets/${ticketId}/review`, {
      method: "POST",
      json: {
        action,
        review_comment: reviewComment || null,
        reviewer_id: actor?.id || "reviewer_li",
        reviewer_name: actor?.name || "李总（投研风控主管）",
      },
    }),

  getAuditLogs: ({ limit = 100, entityType = "ALL" } = {}) =>
    request("/audit-logs", {
      query: { limit, entity_type: entityType },
    }),

  getEvalQuestions: () => request("/eval/questions"),
  getLatestEval: () => request("/eval/latest"),
  resetEval: () => request("/eval/reset", { method: "POST" }),
  runEval: () => request("/eval/run", { method: "POST" }),
};
