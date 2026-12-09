import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock3,
  Copy,
  FileText,
  Layers,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TicketCheck,
} from "lucide-react";
import { REJECT_REASON_LABELS } from "../../constants";
import {
  confidenceTone,
  decisionLabel,
  fileExtension,
  formatDateTime,
  formatScore,
  toPercent,
} from "../../utils/format";

const TONES = {
  emerald: {
    badge: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200",
    bar: "bg-emerald-500",
    border: "border-t-emerald-500",
    icon: CheckCircle2,
  },
  amber: {
    badge: "bg-amber-50 text-amber-700 ring-1 ring-amber-200",
    bar: "bg-amber-500",
    border: "border-t-amber-500",
    icon: AlertTriangle,
  },
  rose: {
    badge: "bg-rose-50 text-rose-700 ring-1 ring-rose-200",
    bar: "bg-rose-500",
    border: "border-t-rose-500",
    icon: ShieldAlert,
  },
};

const FILE_META = {
  pdf: { label: "PDF", className: "bg-rose-50 text-rose-600", icon: FileText },
  md: { label: "MD", className: "bg-sky-50 text-sky-600", icon: FileText },
  txt: { label: "TXT", className: "bg-slate-100 text-slate-600", icon: FileText },
};

function AnswerBody({ text }) {
  const lines = String(text || "").split(/\r?\n/);
  const blocks = [];
  let currentList = null;

  lines.forEach((line) => {
    const trimmed = line.trim();
    if (!trimmed) {
      currentList = null;
      return;
    }
    const match = trimmed.match(/^(?:\d+[.、)]|[-•])\s+(.*)$/);
    if (match) {
      if (!currentList) {
        currentList = [];
        blocks.push({ type: "list", items: currentList });
      }
      currentList.push(match[1]);
      return;
    }
    currentList = null;
    blocks.push({ type: "paragraph", text: trimmed });
  });

  if (!blocks.length) {
    return <p className="text-sm text-slate-500">暂无回答正文。</p>;
  }

  return (
    <div className="answer-prose">
      {blocks.map((block, index) =>
        block.type === "list" ? (
          <ol key={`list-${index}`} className="mb-3 space-y-1.5 pl-1 last:mb-0">
            {block.items.map((item, itemIndex) => (
              <li key={`${itemIndex}-${item.slice(0, 8)}`} className="flex gap-2.5">
                <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-400" />
                <span>{item}</span>
              </li>
            ))}
          </ol>
        ) : (
          <p key={`p-${index}`}>{block.text}</p>
        ),
      )}
    </div>
  );
}

function GuardrailTile({ label, value, tone = "slate", icon: Icon, hint }) {
  const toneStyles = {
    slate: "bg-slate-50 text-slate-600 ring-slate-200",
    emerald: "bg-emerald-50 text-emerald-700 ring-emerald-200",
    rose: "bg-rose-50 text-rose-700 ring-rose-200",
    indigo: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  };
  return (
    <div className="rounded-xl border border-slate-100 bg-white px-3 py-3">
      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400">
        {Icon ? <Icon size={12} /> : null}
        {label}
      </div>
      <div className="mt-1.5 flex items-center gap-1.5">
        <span
          className={`inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-semibold ring-1 ${toneStyles[tone] || toneStyles.slate}`}
        >
          {value}
        </span>
      </div>
      {hint ? <p className="mt-1.5 truncate text-[10px] text-slate-400">{hint}</p> : null}
    </div>
  );
}

function CitationCard({ citation }) {
  const extension = fileExtension(citation.filename);
  const meta = FILE_META[extension] || FILE_META.txt;
  const verified = citation.source_type === "verified_correction";
  const Icon = verified ? ShieldCheck : meta.icon;

  return (
    <div
      className={`group rounded-xl border p-4 transition hover:shadow-sm ${
        verified
          ? "border-violet-200 bg-violet-50/50"
          : "border-slate-200 bg-white hover:border-slate-300"
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-2.5">
          <span
            className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
              verified ? "bg-violet-100 text-violet-700" : meta.className
            }`}
          >
            <Icon size={15} />
          </span>
          <div className="min-w-0">
            <p className="line-clamp-2 text-xs font-semibold leading-5 text-slate-800">
              {citation.filename}
            </p>
            <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10px]">
              <span className={`badge py-0.5 ${meta.className}`}>{meta.label}</span>
              {citation.report_period ? (
                <span className="badge bg-slate-100 py-0.5 text-slate-600">
                  {citation.report_period}
                </span>
              ) : null}
              {verified ? (
                <span className="badge bg-violet-100 py-0.5 text-violet-700">
                  🛡️ 双人复核权威纠错知识
                </span>
              ) : null}
            </div>
          </div>
        </div>
        <span className="shrink-0 rounded-lg bg-slate-50 px-2 py-1 text-[10px] font-semibold tabular-nums text-slate-500 ring-1 ring-slate-200">
          匹配 {formatScore(citation.score)}
        </span>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-slate-400">
        <span className="flex items-center gap-1">
          <Layers size={11} /> {citation.section_title || "正文"}
        </span>
        {citation.page_num ? <span>Page {citation.page_num}</span> : null}
        {citation.company ? <span>{citation.company}</span> : null}
      </div>

      <blockquote
        className={`scroll-thin mt-2.5 max-h-40 overflow-y-auto border-l-2 pl-3 text-[11px] leading-5 whitespace-pre-line ${
          verified
            ? "border-violet-300 text-violet-900/80"
            : "border-indigo-200 text-slate-500"
        }`}
      >
        {citation.quote}
      </blockquote>
    </div>
  );
}

export default function AnswerCard({ result, actor, canCorrect = false, onOpenTicket, onCorrect, onCopy }) {
  if (!result) return null;

  const isAnswer = result.decision === "ANSWER";
  const tone = TONES[confidenceTone(result.confidence, result.decision)] || TONES.rose;
  const DecisionIcon = isAnswer ? ShieldCheck : ShieldAlert;
  const confidencePercent = Math.max(0, Math.min(100, Math.round(Number(result.confidence) * 100)));
  const guardrail = result.guardrail || {};
  const autoTicketId = result.auto_ticket_id;

  return (
    <section className={`card overflow-hidden border-t-4 ${tone.border}`}>
      <div className="border-b border-slate-100 px-5 py-5 sm:px-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <span
              className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${
                isAnswer ? "bg-emerald-50 text-emerald-600" : "bg-rose-50 text-rose-600"
              }`}
            >
              <DecisionIcon size={20} />
            </span>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className={`badge ${tone.badge}`}>
                  {isAnswer ? "✅ 合规有据作答" : "🛡️ 风控拦截 · 已拒答转人工"}
                </span>
                {!isAnswer ? (
                  <span className="badge bg-rose-50 text-rose-700 ring-1 ring-rose-200">
                    {REJECT_REASON_LABELS[result.reject_reason_type] || result.reject_reason_type}
                  </span>
                ) : null}
                {guardrail.has_verified_correction_hit ? (
                  <span className="badge bg-violet-50 text-violet-700 ring-1 ring-violet-200">
                    🛡️ 权威纠错命中
                  </span>
                ) : null}
              </div>
              <p className="mt-2 max-w-3xl text-sm font-medium leading-6 text-slate-800">
                {result.question}
              </p>
              <p className="mt-1.5 flex flex-wrap items-center gap-2 text-[10px] text-slate-400">
                <span>{decisionLabel(result.decision)}</span>
                <span>·</span>
                <span className="flex items-center gap-1">
                  <Clock3 size={11} /> {result.latency_ms ?? "—"} ms
                </span>
                <span>·</span>
                <span>{formatDateTime(result.created_at)}</span>
              </p>
            </div>
          </div>

          <div className="w-full max-w-[210px] shrink-0">
            <div className="flex items-end justify-between">
              <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                综合置信度
              </span>
              <span className={`stat-value text-lg ${isAnswer ? "text-slate-900" : "text-rose-600"}`}>
                {toPercent(result.confidence)}
              </span>
            </div>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-slate-100">
              <div
                className={`h-full rounded-full transition-all ${tone.bar}`}
                style={{ width: `${confidencePercent}%` }}
              />
            </div>
            <p className="mt-1.5 text-right text-[10px] text-slate-400">
              Top-1 检索分 {formatScore(guardrail.top_retrieval_score)}
            </p>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2 px-5 py-4 sm:grid-cols-4 sm:px-6">
        <GuardrailTile
          label="识别主体"
          icon={Sparkles}
          value={guardrail.parsed_company || "未识别"}
          tone="indigo"
        />
        <GuardrailTile
          label="目标报告期"
          icon={Layers}
          value={guardrail.parsed_period || "未识别"}
          tone="indigo"
        />
        <GuardrailTile
          label="时期对齐核验"
          icon={guardrail.period_check_passed ? CheckCircle2 : AlertTriangle}
          value={guardrail.period_check_passed ? "已对齐" : "跨期风险"}
          tone={guardrail.period_check_passed ? "emerald" : "rose"}
          hint={`阈值核验 · ${guardrail.period_check_passed ? "通过" : "未通过"}`}
        />
        <GuardrailTile
          label="数字溯源核验"
          icon={guardrail.numeric_grounding_passed ? ShieldCheck : ShieldAlert}
          value={guardrail.numeric_grounding_passed ? "全部溯源" : "数字存疑"}
          tone={guardrail.numeric_grounding_passed ? "emerald" : "rose"}
          hint={
            guardrail.claim_numbers_in_query?.length
              ? `提问主张：${guardrail.claim_numbers_in_query.join(" / ")}`
              : "逐字比对投研文档原文"
          }
        />
      </div>

      {guardrail.reason ? (
        <div
          className={`mx-5 flex items-start gap-2 rounded-xl px-3.5 py-2.5 text-[11px] leading-5 sm:mx-6 ${
            isAnswer ? "bg-slate-50 text-slate-500" : "bg-rose-50 text-rose-700"
          }`}
        >
          <ShieldCheck size={14} className="mt-0.5 shrink-0" />
          <span>{guardrail.reason}</span>
        </div>
      ) : null}

      <div className="px-5 py-5 sm:px-6">
        <div className={isAnswer ? "" : "rounded-xl bg-rose-50/50 p-4 ring-1 ring-rose-100"}>
          <AnswerBody text={result.answer} />
        </div>

        {!isAnswer && autoTicketId ? (
          <div className="mt-4 flex flex-col gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-100 text-amber-600">
                <TicketCheck size={17} />
              </span>
              <div>
                <p className="text-xs font-semibold text-amber-900">
                  已自动创建转人工纠错工单
                </p>
                <p className="mt-0.5 font-mono text-[11px] text-amber-700">
                  {autoTicketId}
                </p>
              </div>
            </div>
            <button
              type="button"
              className="btn-secondary btn-sm shrink-0 bg-white"
              onClick={() => onOpenTicket?.(autoTicketId)}
            >
              前往纠错工作台处理该工单
              <ArrowRight size={13} />
            </button>
          </div>
        ) : null}
      </div>

      <div className="border-t border-slate-100 px-5 py-4 sm:px-6">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="flex items-center gap-2 text-xs font-semibold text-slate-700">
            <FileText size={14} className="text-indigo-500" />
            原文引用溯源
            <span className="badge bg-slate-100 text-slate-500">
              {result.citations?.length || 0} 条
            </span>
          </h3>
          <span className="text-[10px] text-slate-400">
            引用证据与回答数字逐字对应，可点击核对原文
          </span>
        </div>
        {result.citations?.length ? (
          <div className="grid gap-3 md:grid-cols-2">
            {result.citations.map((citation) => (
              <CitationCard key={citation.chunk_id} citation={citation} />
            ))}
          </div>
        ) : (
          <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 py-5 text-center text-[11px] text-slate-400">
            本次回答无可展示的原文引用
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/60 px-5 py-3 sm:px-6">
        <span className="text-[10px] text-slate-400">
          提问人：{actor?.name || "—"} · 问答 ID：{result.qa_id?.slice(0, 8)}…
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            className="btn-ghost btn-sm"
            onClick={() => onCopy?.(result.answer)}
          >
            <Copy size={13} />
            复制回答
          </button>
          {canCorrect ? (
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={() => onCorrect?.(result)}
            >
              <AlertTriangle size={13} />
              标记错误 / 人工纠错
            </button>
          ) : null}
        </div>
      </div>
    </section>
  );
}
