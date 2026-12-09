import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BadgeCheck,
  BadgeX,
  BookOpenCheck,
  Check,
  CheckCircle2,
  ChevronDown,
  ClipboardList,
  Clock3,
  FileClock,
  FilePenLine,
  Inbox,
  Loader2,
  Lock,
  RefreshCw,
  Scale,
  ShieldAlert,
  ShieldCheck,
  UserRoundCheck,
  X,
} from "lucide-react";
import { api } from "../../api/client";
import {
  AUDIT_ACTION_TONES,
  AUDIT_ENTITY_LABELS,
  ERROR_CATEGORIES,
  ROLE_LABELS,
  TICKET_STATUS_META,
  TICKET_STATUS_ORDER,
  hasCorrectionPermission,
} from "../../constants";
import {
  formatDateTime,
  formatTimeShort,
  initialOf,
} from "../../utils/format";
import { Modal } from "../ui/Modal";
import { useToast } from "../ui/Toast";

const TONES = {
  slate: {
    badge: "bg-slate-100 text-slate-600",
    dot: "bg-slate-400",
    icon: "bg-slate-100 text-slate-500",
    active: "border-slate-300 bg-slate-50 ring-2 ring-slate-200",
  },
  amber: {
    badge: "bg-amber-50 text-amber-700",
    dot: "bg-amber-500",
    icon: "bg-amber-50 text-amber-600",
    active: "border-amber-300 bg-amber-50/60 ring-2 ring-amber-200",
  },
  sky: {
    badge: "bg-sky-50 text-sky-700",
    dot: "bg-sky-500",
    icon: "bg-sky-50 text-sky-600",
    active: "border-sky-300 bg-sky-50/60 ring-2 ring-sky-200",
  },
  violet: {
    badge: "bg-violet-50 text-violet-700",
    dot: "bg-violet-500",
    icon: "bg-violet-50 text-violet-600",
    active: "border-violet-300 bg-violet-50/60 ring-2 ring-violet-200",
  },
  emerald: {
    badge: "bg-emerald-50 text-emerald-700",
    dot: "bg-emerald-500",
    icon: "bg-emerald-50 text-emerald-600",
    active: "border-emerald-300 bg-emerald-50/60 ring-2 ring-emerald-200",
  },
  rose: {
    badge: "bg-rose-50 text-rose-700",
    dot: "bg-rose-500",
    icon: "bg-rose-50 text-rose-600",
    active: "border-rose-300 bg-rose-50/60 ring-2 ring-rose-200",
  },
};

const STATUS_ICONS = {
  ALL: ClipboardList,
  OPEN_ESCALATION: Inbox,
  DRAFT_SAVED: FilePenLine,
  PENDING_REVIEW: FileClock,
  APPROVED_INDEXED: BadgeCheck,
  REJECTED: BadgeX,
};

const AUDIT_ACTION_LABELS = {
  DOC_UPLOADED: "上传文档",
  DOC_DELETED: "软删除文档",
  CORPUS_SEEDED: "预置语料初始化",
  QA_ANSWERED: "问答作答",
  QA_AUTO_ESCALATED: "问答拒答转人工",
  TICKET_MANUAL_FLAGGED: "分析师标记错题",
  CORRECTION_SAVED_DRAFT: "保存纠错草稿",
  CORRECTION_SUBMITTED_FOR_REVIEW: "提交待审核",
  REVIEW_BLOCKED_SAME_USER: "四眼原则拦截",
  REVIEW_APPROVED: "审核通过",
  REVIEW_REJECTED: "审核驳回",
  KB_UPDATED_FROM_CORRECTION: "纠错写入知识库",
};

function StatusBadge({ status, size = "md" }) {
  const meta = TICKET_STATUS_META[status] || TICKET_STATUS_META.ALL;
  const tone = TONES[meta.tone] || TONES.slate;
  return (
    <span className={`badge ${tone.badge} ${size === "sm" ? "py-0.5 text-[10px]" : ""}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${tone.dot}`} />
      {meta.label}
    </span>
  );
}

function DecisionBadge({ decision }) {
  const answer = decision === "ANSWER";
  return (
    <span
      className={`badge ${
        answer ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"
      }`}
    >
      {answer ? <CheckCircle2 size={11} /> : <ShieldAlert size={11} />}
      {answer ? "原系统作答" : "原系统拒答"}
    </span>
  );
}

function FunnelCard({ status, count, active, onClick }) {
  const meta = TICKET_STATUS_META[status];
  const tone = TONES[meta.tone] || TONES.slate;
  const Icon = STATUS_ICONS[status] || ClipboardList;
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-xl border bg-white p-3.5 text-left transition hover:-translate-y-0.5 hover:shadow-sm ${
        active ? tone.active : "border-slate-200 hover:border-slate-300"
      }`}
    >
      <div className="flex items-center justify-between">
        <span className={`flex h-7 w-7 items-center justify-center rounded-lg ${tone.icon}`}>
          <Icon size={14} />
        </span>
        <span className="stat-value text-xl text-slate-900">{count ?? 0}</span>
      </div>
      <p className="mt-2 truncate text-[11px] font-semibold text-slate-700">{meta.label}</p>
      <p className="mt-0.5 line-clamp-1 text-[9px] leading-4 text-slate-400">
        {meta.description}
      </p>
    </button>
  );
}

function TicketListItem({ ticket, active, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full border-l-2 px-4 py-3.5 text-left transition ${
        active
          ? "border-indigo-500 bg-indigo-50/60"
          : "border-transparent hover:bg-slate-50"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <StatusBadge status={ticket.status} size="sm" />
        <span className="text-[9px] text-slate-400">{formatTimeShort(ticket.updated_at)}</span>
      </div>
      <p className="mt-2 line-clamp-2 text-[11px] font-medium leading-5 text-slate-700">
        {ticket.question}
      </p>
      <div className="mt-1.5 flex items-center gap-2 text-[9px] text-slate-400">
        <span>{ticket.company || "未识别主体"}</span>
        <span>·</span>
        <span>{ticket.report_period || "未标注"}</span>
        {ticket.analyst_name ? (
          <>
            <span>·</span>
            <span className="truncate">{ticket.analyst_name.split("（")[0]}</span>
          </>
        ) : null}
      </div>
    </button>
  );
}

function CitationMini({ citation }) {
  const verified = citation.source_type === "verified_correction";
  return (
    <div
      className={`rounded-lg border p-2.5 ${
        verified ? "border-violet-200 bg-violet-50/60" : "border-slate-200 bg-white"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <p className="truncate text-[10px] font-semibold text-slate-700">{citation.filename}</p>
        <span className="shrink-0 text-[9px] tabular-nums text-slate-400">
          {Number(citation.score || 0).toFixed(2)}
        </span>
      </div>
      <p className="mt-1 line-clamp-3 whitespace-pre-line text-[9px] leading-4 text-slate-400">
        {citation.quote}
      </p>
    </div>
  );
}

function OriginalEvidence({ detail }) {
  const { ticket, qa_log: qaLog } = detail;
  const [expanded, setExpanded] = useState(false);
  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <button
        type="button"
        onClick={() => setExpanded((current) => !current)}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left"
      >
        <span className="flex items-center gap-2">
          <BookOpenCheck size={14} className="text-slate-400" />
          <span className="text-xs font-semibold text-slate-700">原始提问与系统原输出</span>
          <DecisionBadge decision={ticket.original_decision} />
        </span>
        <ChevronDown
          size={14}
          className={`text-slate-400 transition ${expanded ? "rotate-180" : ""}`}
        />
      </button>
      {expanded ? (
        <div className="space-y-3 border-t border-slate-100 px-4 py-4">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
              原始提问
            </p>
            <p className="mt-1 text-xs font-medium leading-6 text-slate-800">{ticket.question}</p>
          </div>
          <div className="rounded-lg bg-slate-50 p-3">
            <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
              系统原回答 / 拒答说明
            </p>
            <p className="mt-1.5 whitespace-pre-line text-[11px] leading-6 text-slate-600">
              {ticket.original_answer}
            </p>
          </div>
          {qaLog?.citations?.length ? (
            <div>
              <p className="mb-2 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                原检索参考片段 · {qaLog.citations.length} 条
              </p>
              <div className="grid gap-2 sm:grid-cols-2">
                {qaLog.citations.map((citation) => (
                  <CitationMini key={citation.chunk_id} citation={citation} />
                ))}
              </div>
            </div>
          ) : (
            <p className="text-[10px] text-slate-400">该次问答未返回引用片段</p>
          )}
        </div>
      ) : null}
    </section>
  );
}

function CorrectionForm({ ticket, actor, onSaved }) {
  const toast = useToast();
  const [form, setForm] = useState({
    errorCategory: ticket.error_category || "MISSING_KNOWLEDGE",
    company: ticket.company || "",
    reportPeriod: ticket.report_period || "",
    correctedAnswer: ticket.corrected_answer || "",
    evidenceNote: ticket.evidence_note || "",
    enqueueReview: ticket.status === "PENDING_REVIEW" ? true : Boolean(ticket.enqueue_review),
  });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setForm({
      errorCategory: ticket.error_category || "MISSING_KNOWLEDGE",
      company: ticket.company || "",
      reportPeriod: ticket.report_period || "",
      correctedAnswer: ticket.corrected_answer || "",
      evidenceNote: ticket.evidence_note || "",
      enqueueReview: Boolean(ticket.enqueue_review),
    });
  }, [ticket.id, ticket.updated_at]);

  const update = (key, value) => setForm((current) => ({ ...current, [key]: value }));

  async function handleSubmit() {
    const answer = form.correctedAnswer.trim();
    if (form.enqueueReview && answer.length < 5) {
      toast.warning("无法提交待审核", "提交待审核队列时，权威修正答案至少需要 5 个字符");
      return;
    }
    setSaving(true);
    try {
      const updated = await api.correctTicket({
        ticketId: ticket.id,
        errorCategory: form.errorCategory,
        correctedAnswer: form.correctedAnswer,
        evidenceNote: form.evidenceNote,
        company: form.company,
        reportPeriod: form.reportPeriod,
        enqueueReview: form.enqueueReview,
        actor,
      });
      toast.success(
        form.enqueueReview ? "纠错已提交待审" : "纠错草稿已保存",
        form.enqueueReview
          ? "工单已进入 PENDING_REVIEW，请切换至第二人进行四眼复核"
          : "工单保持 DRAFT_SAVED，可稍后继续编辑",
      );
      onSaved?.(updated);
    } catch (error) {
      toast.error("纠错保存失败", error.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="rounded-xl border border-indigo-100 bg-indigo-50/30 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="flex items-center gap-2 text-xs font-semibold text-indigo-900">
            <FilePenLine size={14} /> 分析师纠错面板
          </h4>
          <p className="mt-1 text-[10px] text-indigo-700/60">
            当前提交人：{actor?.name} · 修改后可选保存草稿或提交第二人审核
          </p>
        </div>
        <span className="badge bg-white text-indigo-600">
          {ticket.status === "OPEN_ESCALATION" ? "待接单" : "可编辑"}
        </span>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div>
          <label className="label">错误分类</label>
          <select
            className="input"
            value={form.errorCategory}
            onChange={(event) => update("errorCategory", event.target.value)}
          >
            {ERROR_CATEGORIES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label">关联主体</label>
          <input
            className="input"
            value={form.company}
            onChange={(event) => update("company", event.target.value)}
            placeholder="如 星海科技"
          />
        </div>
        <div>
          <label className="label">报告期</label>
          <input
            className="input"
            value={form.reportPeriod}
            onChange={(event) => update("reportPeriod", event.target.value)}
            placeholder="如 2024Q3"
          />
        </div>
        <div className="flex items-end">
          <div className="w-full rounded-xl border border-dashed border-indigo-200 bg-white/70 px-3 py-2">
            <p className="text-[10px] text-slate-400">纠错提交人</p>
            <p className="truncate text-xs font-semibold text-slate-700">{actor?.name}</p>
          </div>
        </div>
      </div>

      <div className="mt-3">
        <label className="label">权威修正答案 *</label>
        <textarea
          className="input min-h-[120px] resize-y leading-6"
          value={form.correctedAnswer}
          onChange={(event) => update("correctedAnswer", event.target.value)}
          placeholder="请填写经核实的标准答案，包含准确数字、单位与口径…"
        />
        <div className="mt-1 flex justify-between text-[10px]">
          <span className="text-slate-400">提交待审至少 5 个字符</span>
          <span
            className={
              form.correctedAnswer.trim().length >= 5
                ? "tabular-nums text-emerald-600"
                : "tabular-nums text-slate-400"
            }
          >
            {form.correctedAnswer.trim().length} 字
          </span>
        </div>
      </div>

      <div className="mt-3">
        <label className="label">权威依据与口径说明</label>
        <textarea
          className="input min-h-[76px] resize-y leading-6"
          value={form.evidenceNote}
          onChange={(event) => update("evidenceNote", event.target.value)}
          placeholder="如：依据公司更正公告第 2 页、2024 年半年度管理报表…"
        />
      </div>

      <div className="mt-4 flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-3 sm:flex-row sm:items-center sm:justify-between">
        <button
          type="button"
          onClick={() => update("enqueueReview", !form.enqueueReview)}
          className="flex items-start gap-2.5 text-left"
        >
          <span
            className={`mt-0.5 flex h-5 w-5 items-center justify-center rounded-md border ${
              form.enqueueReview
                ? "border-indigo-500 bg-indigo-600 text-white"
                : "border-slate-300 bg-white text-transparent"
            }`}
          >
            <Check size={13} />
          </span>
          <span>
            <span className="block text-[11px] font-semibold text-slate-700">
              ☑️ 提交并加入待审核队列
            </span>
            <span className="mt-0.5 block text-[10px] text-slate-400">
              不勾选则仅保存为草稿（DRAFT_SAVED）
            </span>
          </span>
        </button>
        <button type="button" className="btn-primary" onClick={handleSubmit} disabled={saving}>
          {saving ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />}
          {form.enqueueReview ? "提交第二人审核" : "保存草稿"}
        </button>
      </div>
    </section>
  );
}

function ReviewPanel({ ticket, actor, onReviewed, onRefresh }) {
  const toast = useToast();
  const [comment, setComment] = useState("");
  const [busyAction, setBusyAction] = useState(null);
  const [riskAlert, setRiskAlert] = useState(null);
  const sameUser = actor?.id && actor.id === ticket.analyst_id;

  async function handleReview(action) {
    setBusyAction(action);
    try {
      const updated = await api.reviewTicket({
        ticketId: ticket.id,
        action,
        reviewComment: comment,
        actor,
      });
      if (action === "APPROVE") {
        toast.success(
          "审核通过，已写入知识库",
          `权威纠错切片 ${updated.kb_chunk_id?.slice(0, 8)}… 已实时加入混合索引`,
        );
      } else {
        toast.info("已驳回纠错工单", "分析师可修改后重新提交审核");
      }
      onReviewed?.(updated);
    } catch (error) {
      if (error.status === 403) {
        setRiskAlert({
          code: error.code || "MAKER_CHECKER_VIOLATION",
          message: error.message,
        });
        toast.error("四眼原则风控拦截", error.message);
        // 弹窗关闭后再刷新审计时间轴，避免详情 loading 卸载弹窗
      } else {
        toast.error("审核操作失败", error.message);
      }
    } finally {
      setBusyAction(null);
    }
  }

  return (
    <section className="rounded-xl border border-violet-200 bg-violet-50/40 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="flex items-center gap-2 text-xs font-semibold text-violet-900">
            <UserRoundCheck size={14} /> 双人四眼复核面板
          </h4>
          <p className="mt-1 text-[10px] text-violet-700/60">
            待审核条目必须由第二人确认，纠错提交人不能审核自己的工单
          </p>
        </div>
        <span className="badge bg-white text-violet-700">
          <Scale size={11} /> PENDING_REVIEW
        </span>
      </div>

      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
            系统原输出
          </p>
          <p className="mt-1.5 line-clamp-6 whitespace-pre-line text-[11px] leading-5 text-slate-600">
            {ticket.original_answer}
          </p>
        </div>
        <div className="rounded-xl border border-violet-200 bg-white p-3">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-violet-500">
            分析师修正答案
          </p>
          <p className="mt-1.5 line-clamp-6 whitespace-pre-line text-[11px] leading-5 text-slate-700">
            {ticket.corrected_answer || "—"}
          </p>
          <div className="mt-2 rounded-lg bg-violet-50 px-2.5 py-2">
            <p className="text-[9px] font-semibold text-violet-500">权威依据</p>
            <p className="mt-0.5 line-clamp-3 text-[10px] leading-4 text-violet-800/80">
              {ticket.evidence_note || "—"}
            </p>
          </div>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
        <div className="flex items-center gap-2">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-50 text-[11px] font-semibold text-indigo-600">
            {initialOf(ticket.analyst_name)}
          </span>
          <div>
            <p className="text-[9px] text-slate-400">纠错提交人</p>
            <p className="text-[11px] font-semibold text-slate-700">
              {ticket.analyst_name || ticket.analyst_id}
            </p>
          </div>
        </div>
        <ArrowRight size={14} className="text-slate-300" />
        <div className="flex items-center gap-2">
          <span
            className={`flex h-7 w-7 items-center justify-center rounded-lg text-[11px] font-semibold ${
              sameUser ? "bg-amber-100 text-amber-700" : "bg-violet-100 text-violet-700"
            }`}
          >
            {initialOf(actor?.short)}
          </span>
          <div>
            <p className="text-[9px] text-slate-400">当前操作人</p>
            <p className="text-[11px] font-semibold text-slate-700">{actor?.name}</p>
          </div>
        </div>
        <span
          className={`ml-auto badge ${
            sameUser ? "bg-amber-50 text-amber-700" : "bg-emerald-50 text-emerald-700"
          }`}
        >
          {sameUser ? "同一人 · 四眼风险" : "第二人复核"}
        </span>
      </div>

      {sameUser ? (
        <div className="mt-3 flex items-start gap-2.5 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2.5">
          <AlertTriangle size={15} className="mt-0.5 shrink-0 text-amber-600" />
          <p className="text-[10px] leading-5 text-amber-800">
            提示：您是本单纠错提交人，根据四眼原则需由第二人确认；若点击审核将被后端风控拦截并记入审计日志
            <span className="font-semibold">（REVIEW_BLOCKED_SAME_USER）</span>。
            您仍可点击下方按钮，现场演示 403 拦截与审计留痕。
          </p>
        </div>
      ) : null}

      <div className="mt-3">
        <label className="label">审核意见</label>
        <textarea
          className="input min-h-[70px] resize-y leading-6"
          value={comment}
          onChange={(event) => setComment(event.target.value)}
          placeholder="填写核对结论、口径说明或驳回理由…"
        />
      </div>

      <div className="mt-3 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <button
          type="button"
          className="btn-secondary text-rose-600 hover:bg-rose-50"
          onClick={() => handleReview("REJECT")}
          disabled={Boolean(busyAction)}
        >
          {busyAction === "REJECT" ? (
            <Loader2 size={14} className="animate-spin" />
          ) : (
            <X size={14} />
          )}
          ❌ 驳回修改
        </button>
        <button
          type="button"
          className="btn-primary"
          onClick={() => handleReview("APPROVE")}
          disabled={Boolean(busyAction)}
        >
          {busyAction === "APPROVE" ? (
            <Loader2 size={14} className="animate-spin" />
          ) : (
            <CheckCircle2 size={14} />
          )}
          ✅ 审核通过并写入知识库
        </button>
      </div>

      <Modal
        open={Boolean(riskAlert)}
        onClose={() => setRiskAlert(null)}
        title="四眼原则风控拦截"
        size="sm"
        footer={
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              setRiskAlert(null);
              onRefresh?.();
            }}
          >
            已知晓
          </button>
        }
      >
        <div className="flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4">
          <ShieldAlert size={20} className="mt-0.5 shrink-0 text-rose-500" />
          <div>
            <p className="font-mono text-[11px] font-semibold text-rose-700">
              {riskAlert?.code}
            </p>
            <p className="mt-1 text-xs leading-6 text-rose-800">{riskAlert?.message}</p>
            <p className="mt-2 text-[10px] text-rose-500">
              拦截记录已写入 audit_logs，请查看下方审计时间轴中的 REVIEW_BLOCKED_SAME_USER。
            </p>
          </div>
        </div>
      </Modal>
    </section>
  );
}

function ApprovedPanel({ ticket, onReplay }) {
  return (
    <section className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-emerald-100 text-emerald-600">
            <BadgeCheck size={18} />
          </span>
          <div>
            <h4 className="text-xs font-semibold text-emerald-900">
              双人复核通过 · 权威纠错已写入知识库
            </h4>
            <p className="mt-1 text-[10px] text-emerald-700/80">
              复核人：{ticket.reviewer_name} · {formatDateTime(ticket.reviewed_at)}
            </p>
            <p className="mt-2 rounded-lg bg-white/80 px-2.5 py-1.5 font-mono text-[10px] text-emerald-700">
              kb_chunk_id: {ticket.kb_chunk_id || "—"}
            </p>
            {ticket.review_comment ? (
              <p className="mt-2 text-[10px] text-emerald-800/80">
                审核意见：{ticket.review_comment}
              </p>
            ) : null}
          </div>
        </div>
        <button type="button" className="btn-primary btn-sm" onClick={() => onReplay?.(ticket.question)}>
          返回问答台一键复测该问题
          <ArrowRight size={13} />
        </button>
      </div>
    </section>
  );
}

function AuditTimeline({ logs }) {
  if (!logs?.length) {
    return (
      <div className="rounded-xl border border-dashed border-slate-200 px-4 py-8 text-center text-[11px] text-slate-400">
        暂无审计留痕
      </div>
    );
  }
  return (
    <ol className="relative space-y-4 border-l border-slate-200 pl-5">
      {logs.map((log) => {
        const tone = TONES[AUDIT_ACTION_TONES[log.action]] || TONES.slate;
        const label = AUDIT_ACTION_LABELS[log.action] || log.action;
        return (
          <li key={log.id} className="relative">
            <span
              className={`absolute -left-[27px] top-1 h-3 w-3 rounded-full border-2 border-white ${tone.dot}`}
            />
            <div className="flex flex-wrap items-center gap-2">
              <span className={`badge ${tone.badge}`}>{label}</span>
              <span className="text-[10px] text-slate-400">{formatDateTime(log.created_at)}</span>
            </div>
            <p className="mt-1 text-[11px] leading-5 text-slate-600">{log.detail}</p>
            <p className="mt-0.5 text-[10px] text-slate-400">
              {log.actor_name} · {ROLE_LABELS[log.actor_role] || log.actor_role}
            </p>
          </li>
        );
      })}
    </ol>
  );
}

function AuditLedger() {
  const toast = useToast();
  const [entityType, setEntityType] = useState("ALL");
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    try {
      const data = await api.getAuditLogs({ limit: 150, entityType });
      setLogs(Array.isArray(data) ? data : []);
    } catch (error) {
      toast.error("审计日志加载失败", error.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entityType]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {Object.entries(AUDIT_ENTITY_LABELS).map(([value, label]) => (
            <button
              key={value}
              type="button"
              onClick={() => setEntityType(value)}
              className={`rounded-full px-3 py-1.5 text-[11px] font-medium transition ${
                entityType === value
                  ? "bg-slate-900 text-white"
                  : "border border-slate-200 bg-white text-slate-500 hover:bg-slate-50"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <button type="button" className="btn-ghost btn-sm" onClick={load} disabled={loading}>
          <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          刷新
        </button>
      </div>

      <section className="card overflow-hidden">
        {loading ? (
          <div className="space-y-3 p-5">
            <div className="skeleton h-10 w-full" />
            <div className="skeleton h-10 w-full" />
          </div>
        ) : logs.length ? (
          <div className="divide-y divide-slate-100">
            {logs.map((log) => {
              const tone = TONES[AUDIT_ACTION_TONES[log.action]] || TONES.slate;
              return (
                <div key={log.id} className="px-5 py-3.5 transition hover:bg-slate-50/60">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`badge ${tone.badge}`}>
                      {AUDIT_ACTION_LABELS[log.action] || log.action}
                    </span>
                    <span className="badge bg-slate-100 text-slate-500">
                      {AUDIT_ENTITY_LABELS[log.entity_type] || log.entity_type}
                    </span>
                    <span className="text-[10px] text-slate-400">{formatDateTime(log.created_at)}</span>
                    <span className="ml-auto text-[10px] text-slate-400">
                      {log.actor_name} · {ROLE_LABELS[log.actor_role] || log.actor_role}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] leading-5 text-slate-600">{log.detail}</p>
                  <details className="mt-1.5">
                    <summary className="cursor-pointer select-none text-[10px] text-slate-400 hover:text-slate-600">
                      查看实体与状态快照
                    </summary>
                    <div className="mt-1.5 grid gap-2 rounded-lg bg-slate-50 p-2.5 text-[9px] leading-4 text-slate-500 sm:grid-cols-2">
                      <div>
                        <span className="font-semibold text-slate-500">entity：</span>
                        {log.entity_type} / {log.entity_id}
                      </div>
                      <div className="break-all">
                        <span className="font-semibold text-slate-500">before：</span>
                        {log.before_state_json || "null"}
                      </div>
                      <div className="break-all sm:col-span-2">
                        <span className="font-semibold text-slate-500">after：</span>
                        {log.after_state_json || "null"}
                      </div>
                    </div>
                  </details>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="px-5 py-12 text-center text-xs text-slate-400">暂无审计日志</div>
        )}
      </section>
    </div>
  );
}

export default function TicketsView({
  actor,
  focusTicketId,
  onFocusConsumed,
  onReplayQuestion,
  refreshGlobals,
}) {
  const toast = useToast();
  const [tab, setTab] = useState("tickets");
  const [status, setStatus] = useState("ALL");
  const [data, setData] = useState({ total: 0, counts: {}, tickets: [] });
  const [listLoading, setListLoading] = useState(true);
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  async function loadTickets() {
    setListLoading(true);
    try {
      const result = await api.listTickets(status);
      setData(result || { total: 0, counts: {}, tickets: [] });
    } catch (error) {
      toast.error("工单列表加载失败", error.message);
    } finally {
      setListLoading(false);
    }
  }

  useEffect(() => {
    loadTickets();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status, refreshKey]);

  useEffect(() => {
    if (!focusTicketId) return;
    setStatus("ALL");
    setSelectedId(focusTicketId);
    onFocusConsumed?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusTicketId]);

  useEffect(() => {
    const list = data.tickets || [];
    if (!list.length) {
      if (!listLoading) setSelectedId(null);
      return;
    }
    if (!selectedId) {
      setSelectedId(list[0].id);
      return;
    }
    if (status !== "ALL" && !list.some((ticket) => ticket.id === selectedId)) {
      setSelectedId(list[0].id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, listLoading, selectedId, status]);

  async function loadDetail(ticketId = selectedId) {
    if (!ticketId) {
      setDetail(null);
      return;
    }
    setDetailLoading(true);
    try {
      const result = await api.getTicket(ticketId);
      setDetail(result);
    } catch (error) {
      toast.error("工单详情加载失败", error.message);
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  }

  useEffect(() => {
    loadDetail(selectedId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, refreshKey]);

  function handleChanged() {
    setStatus("ALL");
    setRefreshKey((current) => current + 1);
    refreshGlobals?.();
  }

  const counts = data.counts || {};
  const tickets = data.tickets || [];
  const selectedTicket = detail?.ticket;
  const isEditableStatus =
    selectedTicket &&
    ["OPEN_ESCALATION", "DRAFT_SAVED", "REJECTED"].includes(selectedTicket.status);
  const canCorrect = Boolean(isEditableStatus && hasCorrectionPermission(actor));
  const canAttemptReview = actor?.role !== "EMPLOYEE";

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-sm">
          <button
            type="button"
            onClick={() => setTab("tickets")}
            className={`rounded-lg px-4 py-1.5 text-[11px] font-semibold transition ${
              tab === "tickets" ? "bg-slate-900 text-white" : "text-slate-500 hover:bg-slate-50"
            }`}
          >
            工单处理工作台
          </button>
          <button
            type="button"
            onClick={() => setTab("audit")}
            className={`rounded-lg px-4 py-1.5 text-[11px] font-semibold transition ${
              tab === "audit" ? "bg-slate-900 text-white" : "text-slate-500 hover:bg-slate-50"
            }`}
          >
            全局审计留痕账本
          </button>
        </div>
        <div className="flex items-center gap-2 text-[10px] text-slate-400">
          <Lock size={12} />
          所有审核动作均不可篡改留痕
        </div>
      </div>

      {tab === "audit" ? (
        <AuditLedger />
      ) : (
        <>
          <div className="grid gap-2.5 sm:grid-cols-3 xl:grid-cols-6">
            {TICKET_STATUS_ORDER.map((statusKey) => (
              <FunnelCard
                key={statusKey}
                status={statusKey}
                count={counts[statusKey]}
                active={status === statusKey}
                onClick={() => setStatus(statusKey)}
              />
            ))}
          </div>

          <div className="grid gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
            <section className="card overflow-hidden">
              <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
                <div>
                  <h3 className="text-xs font-semibold text-slate-800">工单列表</h3>
                  <p className="mt-0.5 text-[10px] text-slate-400">
                    {TICKET_STATUS_META[status]?.label || "全部"} · {tickets.length} 条
                  </p>
                </div>
                <button
                  type="button"
                  className="btn-ghost btn-sm"
                  onClick={() => setRefreshKey((current) => current + 1)}
                  disabled={listLoading}
                >
                  <RefreshCw size={12} className={listLoading ? "animate-spin" : ""} />
                </button>
              </div>
              {listLoading ? (
                <div className="space-y-3 p-4">
                  <div className="skeleton h-16 w-full" />
                  <div className="skeleton h-16 w-full" />
                  <div className="skeleton h-16 w-full" />
                </div>
              ) : tickets.length ? (
                <div className="max-h-[calc(100vh-330px)] divide-y divide-slate-100 overflow-y-auto">
                  {tickets.map((ticket) => (
                    <TicketListItem
                      key={ticket.id}
                      ticket={ticket}
                      active={ticket.id === selectedId}
                      onClick={() => setSelectedId(ticket.id)}
                    />
                  ))}
                </div>
              ) : (
                <div className="flex flex-col items-center gap-2 px-4 py-12 text-center">
                  <Inbox size={24} className="text-slate-300" />
                  <p className="text-[11px] text-slate-400">该筛选条件下暂无工单</p>
                </div>
              )}
            </section>

            <section className="min-w-0 space-y-4">
              {detailLoading ? (
                <div className="card space-y-3 p-5">
                  <div className="skeleton h-6 w-1/2" />
                  <div className="skeleton h-24 w-full" />
                  <div className="skeleton h-32 w-full" />
                </div>
              ) : !selectedTicket ? (
                <div className="card flex flex-col items-center gap-2 px-6 py-20 text-center">
                  <ShieldCheck size={28} className="text-slate-300" />
                  <p className="text-xs text-slate-400">
                    从左侧选择一条工单，查看纠错、四眼审核与审计时间轴
                  </p>
                </div>
              ) : (
                <>
                  <div className="card p-5">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <StatusBadge status={selectedTicket.status} />
                          <span className="badge bg-slate-100 text-slate-500">
                            {selectedTicket.trigger_source === "AUTO_ESCALATED"
                              ? "系统自动转人工"
                              : "分析师主动标记"}
                          </span>
                        </div>
                        <p className="mt-2 text-sm font-semibold leading-6 text-slate-900">
                          {selectedTicket.question}
                        </p>
                        <p className="mt-1.5 flex flex-wrap items-center gap-2 text-[10px] text-slate-400">
                          <span>工单 {selectedTicket.id.slice(0, 8)}…</span>
                          <span>·</span>
                          <span>{selectedTicket.company || "未识别主体"}</span>
                          <span>·</span>
                          <span>{selectedTicket.report_period || "未标注报告期"}</span>
                          <span>·</span>
                          <span className="flex items-center gap-1">
                            <Clock3 size={10} /> {formatDateTime(selectedTicket.updated_at)}
                          </span>
                        </p>
                      </div>
                      <div className="flex items-center gap-2 rounded-xl bg-slate-50 px-3 py-2">
                        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-white text-[11px] font-semibold text-slate-600 shadow-sm">
                          {initialOf(actor?.short)}
                        </span>
                        <div>
                          <p className="text-[9px] text-slate-400">当前操作人</p>
                          <p className="text-[11px] font-semibold text-slate-700">{actor?.name}</p>
                        </div>
                      </div>
                    </div>
                    <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-[10px] leading-5 text-slate-500">
                      触发原因：{selectedTicket.trigger_reason}
                    </p>
                  </div>

                  <OriginalEvidence detail={detail} />

                  {selectedTicket.status === "PENDING_REVIEW" ? (
                    canAttemptReview ? (
                      <ReviewPanel
                        ticket={selectedTicket}
                        actor={actor}
                        onReviewed={handleChanged}
                        onRefresh={() => loadDetail(selectedTicket.id)}
                      />
                    ) : (
                      <section className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
                        <Lock size={16} className="mt-0.5 shrink-0 text-amber-500" />
                        <p className="text-[11px] leading-5 text-amber-800">
                          当前角色无审核权限：待审核工单只能由高级行业分析师或投研风控主管复核，
                          且提交人不能审核自己的工单。
                        </p>
                      </section>
                    )
                  ) : null}

                  {selectedTicket.status === "APPROVED_INDEXED" ? (
                    <ApprovedPanel ticket={selectedTicket} onReplay={onReplayQuestion} />
                  ) : null}

                  {selectedTicket.status === "REJECTED" ? (
                    <div className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3">
                      <BadgeX size={16} className="mt-0.5 shrink-0 text-rose-500" />
                      <p className="text-[11px] leading-5 text-rose-800">
                        审核已驳回：{selectedTicket.review_comment || "未填写驳回意见"}。
                        分析师可修改后重新提交待审核队列。
                      </p>
                    </div>
                  ) : null}

                  {canCorrect ? (
                    <CorrectionForm
                      ticket={selectedTicket}
                      actor={actor}
                      onSaved={handleChanged}
                    />
                  ) : null}

                  {isEditableStatus && !canCorrect ? (
                    <section className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
                      <Lock size={16} className="mt-0.5 shrink-0 text-amber-500" />
                      <p className="text-[11px] leading-5 text-amber-800">
                        当前角色为只读视图：仅高级行业分析师张工可以填写纠错、保存草稿或提交第二人审核。
                      </p>
                    </section>
                  ) : null}

                  <section className="card p-5">
                    <div className="flex items-center justify-between">
                      <h4 className="flex items-center gap-2 text-xs font-semibold text-slate-800">
                        <Clock3 size={14} className="text-slate-400" />
                        工单全程审计时间轴
                      </h4>
                      <span className="badge bg-slate-100 text-slate-500">
                        {detail?.audit_logs?.length || 0} 条留痕
                      </span>
                    </div>
                    <div className="mt-4">
                      <AuditTimeline logs={detail?.audit_logs || []} />
                    </div>
                  </section>
                </>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}
