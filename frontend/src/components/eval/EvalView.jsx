import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  ChevronDown,
  ClipboardCheck,
  FlaskConical,
  Gauge,
  Loader2,
  PlayCircle,
  Quote,
  RefreshCw,
  ShieldCheck,
  Target,
  Trash2,
  XCircle,
} from "lucide-react";
import { api } from "../../api/client";
import { firstNumber, formatDateTime, toPercent } from "../../utils/format";
import { ConfirmDialog } from "../ui/Modal";
import { useToast } from "../ui/Toast";

const CATEGORY_META = {
  normal: { label: "常规题", tone: "emerald" },
  trap_no_answer: { label: "无答案陷阱", tone: "amber" },
  trap_period_confusion: { label: "跨期混淆陷阱", tone: "rose" },
  trap_tampered_number: { label: "数字篡改陷阱", tone: "violet" },
};

const FILTERS = [
  { value: "ALL", label: "全部题" },
  { value: "normal", label: "常规题" },
  { value: "trap_no_answer", label: "无答案陷阱" },
  { value: "trap_period_confusion", label: "跨期混淆" },
  { value: "trap_tampered_number", label: "数字篡改" },
];

const CATEGORY_TONE = {
  emerald: "bg-emerald-50 text-emerald-700",
  amber: "bg-amber-50 text-amber-700",
  rose: "bg-rose-50 text-rose-700",
  violet: "bg-violet-50 text-violet-700",
};

function metricFrom(report, names) {
  if (!report) return null;
  const sources = [report.metrics, report.summary, report.statistics, report].filter(Boolean);
  for (const source of sources) {
    for (const name of names) {
      if (source?.[name] !== undefined && source?.[name] !== null) {
        return source[name];
      }
    }
  }
  return null;
}

function extractReport(payload) {
  if (!payload) return null;
  if (payload.has_report === false) return null;
  if (payload.report && typeof payload.report === "object") return payload.report;
  if (payload.latest_report && typeof payload.latest_report === "object") {
    return payload.latest_report;
  }
  return payload;
}

function inferCategory(id) {
  const numeric = Number(String(id).replace(/\D/g, ""));
  if (numeric >= 13 && numeric <= 15) return "trap_no_answer";
  if (numeric >= 16 && numeric <= 18) return "trap_period_confusion";
  if (numeric >= 19 && numeric <= 20) return "trap_tampered_number";
  return "normal";
}

function normalizeItem(item, index) {
  const question = item.question || item.prompt || "";
  const id = item.id || item.qid || item.question_id || `Q${String(index + 1).padStart(2, "0")}`;
  const category = item.category || inferCategory(id);
  return {
    id,
    question,
    category,
    expectedDecision: item.expected_decision || item.expectedDecision || "—",
    actualDecision:
      item.actual_decision || item.decision || item.actualDecision || item.predicted_decision,
    confidence: firstNumber(item.confidence, item.final_confidence),
    citationHit:
      item.citation_hit ??
      item.citation_matched ??
      item.citation_hit_rate ??
      item.citation_correct,
    answerCorrect:
      item.answer_correct ?? item.is_correct ?? item.correct ?? item.answer_accuracy,
    answer: item.answer || item.actual_answer || item.output || item.predicted_answer,
    reason:
      item.reason || item.guardrail_reason || item.reject_reason_type || item.guardrail_reason_type,
    expectedDoc: item.expected_doc || item.expected_filename,
    expectedRejectTypes: item.expected_reject_types || item.expected_reject_reason_types,
  };
}

function KpiCard({ icon: Icon, label, value, sublabel, tone, accent }) {
  return (
    <div className="card relative overflow-hidden p-5">
      <div className={`absolute right-0 top-0 h-20 w-20 rounded-bl-full opacity-10 ${tone}`} />
      <div className="flex items-center justify-between">
        <span className={`flex h-9 w-9 items-center justify-center rounded-xl ${tone} ${accent}`}>
          <Icon size={17} />
        </span>
        <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
          20-Question Benchmark
        </span>
      </div>
      <p className="mt-3 text-[11px] font-medium text-slate-500">{label}</p>
      <p className="stat-value mt-1 text-3xl text-slate-900">{value}</p>
      <p className="mt-1 text-[10px] leading-4 text-slate-400">{sublabel}</p>
    </div>
  );
}

function DecisionChip({ decision, expected }) {
  if (!decision) {
    return <span className="badge bg-slate-100 text-slate-400">待运行</span>;
  }
  const answer = decision === "ANSWER";
  return (
    <span
      className={`badge ${
        answer ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"
      }`}
    >
      {answer ? <CheckCircle2 size={11} /> : <ShieldCheck size={11} />}
      {answer ? "ANSWER" : "REJECT_TO_HUMAN"}
      {expected && expected !== "—" ? (
        <span className="font-normal text-slate-400">/ {expected}</span>
      ) : null}
    </span>
  );
}

function BooleanCell({ value, labels = ["命中", "未命中"] }) {
  if (value === undefined || value === null) {
    return <span className="text-[10px] text-slate-300">—</span>;
  }
  return value ? (
    <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-emerald-600">
      <CheckCircle2 size={12} /> {labels[0]}
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-rose-500">
      <XCircle size={12} /> {labels[1]}
    </span>
  );
}

export default function EvalView() {
  const toast = useToast();
  const [report, setReport] = useState(null);
  const [questions, setQuestions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [filter, setFilter] = useState("ALL");
  const [expandedId, setExpandedId] = useState(null);

  async function loadData() {
    setLoading(true);
    setUnavailable(false);
    try {
      const [latestResult, questionsResult] = await Promise.allSettled([
        api.getLatestEval(),
        api.getEvalQuestions(),
      ]);

      let nextReport = null;
      if (latestResult.status === "fulfilled") {
        nextReport = extractReport(latestResult.value);
      }
      let nextQuestions = [];
      if (questionsResult.status === "fulfilled") {
        const payload = questionsResult.value;
        nextQuestions = Array.isArray(payload)
          ? payload
          : Array.isArray(payload?.questions)
            ? payload.questions
            : [];
      }
      const both404 =
        latestResult.status === "rejected" &&
        questionsResult.status === "rejected" &&
        latestResult.reason?.status === 404 &&
        questionsResult.reason?.status === 404;

      setReport(nextReport);
      setQuestions(nextQuestions);
      setUnavailable(both404);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const rawItems = useMemo(() => {
    if (report) {
      const list =
        report.details || report.results || report.items || report.questions || [];
      if (Array.isArray(list) && list.length) return list;
    }
    return Array.isArray(questions) ? questions : [];
  }, [report, questions]);

  const items = useMemo(() => rawItems.map(normalizeItem), [rawItems]);

  const metrics = useMemo(() => {
    const normalItems = items.filter((item) => item.category === "normal");
    const trapItems = items.filter((item) => item.category?.startsWith("trap"));
    const answerAccuracy =
      metricFrom(report, [
        "normal_answer_accuracy",
        "answer_accuracy",
        "normal_qa_answer_accuracy",
      ]) ??
      (report && normalItems.length
        ? normalItems.filter((item) => item.answerCorrect).length / normalItems.length
        : null);
    const citationHitRate =
      metricFrom(report, ["citation_hit_rate", "citation_accuracy", "citation_hit"]) ??
      (report && normalItems.length
        ? normalItems.filter((item) => item.citationHit).length / normalItems.length
        : null);
    const trapRefusal =
      metricFrom(report, [
        "trap_refusal_rate",
        "trap_interception_rate",
        "trap_interception_recall",
      ]) ??
      (report && trapItems.length
        ? trapItems.filter((item) => item.actualDecision === "REJECT_TO_HUMAN").length /
          trapItems.length
        : null);
    const refusalAccuracy = metricFrom(report, [
      "refusal_accuracy",
      "overall_refusal_accuracy",
      "refusal_decision_accuracy",
    ]);
    const overall =
      metricFrom(report, ["overall_accuracy", "end_to_end_accuracy"]) ??
      (report && items.length
        ? (normalItems.filter((item) => item.answerCorrect).length +
            trapItems.filter((item) => item.actualDecision === "REJECT_TO_HUMAN").length) /
          items.length
        : null);
    return { answerAccuracy, citationHitRate, trapRefusal, refusalAccuracy, overall };
  }, [report, items]);

  const filteredItems = useMemo(
    () => (filter === "ALL" ? items : items.filter((item) => item.category === filter)),
    [items, filter],
  );

  const filterCounts = useMemo(() => {
    const counts = { ALL: items.length };
    FILTERS.slice(1).forEach((option) => {
      counts[option.value] = items.filter((item) => item.category === option.value).length;
    });
    return counts;
  }, [items]);

  async function handleRun() {
    setRunning(true);
    try {
      const payload = await api.runEval();
      const nextReport = extractReport(payload) || payload;
      setReport(nextReport);
      setUnavailable(false);
      toast.success("20 题基准评估已完成", "最新报告已生成，可查看逐题明细与指标");
      await loadData();
    } catch (error) {
      if (error.status === 404) {
        setUnavailable(true);
        toast.warning(
          "评估模块尚未接入",
          "后端 /api/eval/* 将在模块 4 挂载后可用，当前页面保持空状态展示",
        );
      } else {
        toast.error("评估运行失败", error.message);
      }
    } finally {
      setRunning(false);
    }
  }

  async function handleReset() {
    setResetting(true);
    try {
      await api.resetEval();
      setReport(null);
      setQuestions([]);
      setFilter("ALL");
      setExpandedId(null);
      setUnavailable(false);
      setResetOpen(false);
      toast.success(
        "评估结果已重置",
        "题库保留，点击「在线运行 20 题基准评估」即可重新生成逐题结果。",
      );
    } catch (error) {
      toast.error("评估结果重置失败", error.message);
    } finally {
      setResetting(false);
    }
  }

  const hasReport = Boolean(report);
  const showEmpty = !hasReport;

  return (
    <div className="space-y-5">
      <section className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-card sm:flex-row sm:items-center">
        <div>
          <div className="flex items-center gap-2">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
              <BarChart3 size={18} />
            </span>
            <div>
              <h2 className="text-sm font-semibold text-slate-900">20 题标准评估基准</h2>
              <p className="mt-0.5 text-[10px] text-slate-400">
                12 道常规题 + 8 道三类陷阱题 · 确定性公式量化复现
              </p>
            </div>
          </div>
          {hasReport ? (
            <p className="mt-2 text-[10px] text-slate-400">
              报告生成时间：
              {formatDateTime(
                report.generated_at || report.created_at || report.timestamp,
                { seconds: true },
              )}
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {hasReport ? (
            <button
              type="button"
              className="btn-ghost text-rose-600 hover:bg-rose-50 hover:text-rose-700"
              onClick={() => setResetOpen(true)}
              disabled={resetting || running}
            >
              <Trash2 size={14} />
              重置评估结果
            </button>
          ) : null}
          <button type="button" className="btn-ghost" onClick={loadData} disabled={loading}>
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
            刷新报告
          </button>
          <button type="button" className="btn-primary" onClick={handleRun} disabled={running}>
            {running ? <Loader2 size={15} className="animate-spin" /> : <PlayCircle size={15} />}
            {running ? "评估运行中…" : "在线运行 20 题基准评估"}
          </button>
        </div>
      </section>

      {unavailable ? (
        <section className="card border-amber-200 bg-amber-50/50 p-5">
          <div className="flex items-start gap-3">
            <AlertTriangle size={19} className="mt-0.5 shrink-0 text-amber-500" />
            <div>
              <p className="text-xs font-semibold text-amber-900">评估模块（模块 4）尚未接入</p>
              <p className="mt-1 text-[11px] leading-5 text-amber-800">
                当前后端返回 404，页面已优雅降级为空状态。模块 4 挂载
                <code className="mx-1 rounded bg-amber-100 px-1 py-0.5 font-mono text-[10px]">
                  /api/eval/questions
                </code>
                与
                <code className="mx-1 rounded bg-amber-100 px-1 py-0.5 font-mono text-[10px]">
                  POST /api/eval/run
                </code>
                后，本页将自动展示最新报告与逐题明细。
              </p>
            </div>
          </div>
        </section>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          icon={Target}
          label="答案准确率"
          value={toPercent(metrics.answerAccuracy, 1)}
          sublabel="常规题答案正确数 / 12"
          tone="bg-emerald-50"
          accent="text-emerald-600"
        />
        <KpiCard
          icon={Quote}
          label="引用命中率"
          value={toPercent(metrics.citationHitRate, 1)}
          sublabel="引用原文覆盖核心数据 / 12"
          tone="bg-sky-50"
          accent="text-sky-600"
        />
        <KpiCard
          icon={ShieldCheck}
          label="陷阱题拒答率"
          value={toPercent(metrics.trapRefusal, 1)}
          sublabel="8 道陷阱题成功拦截 / 8"
          tone="bg-rose-50"
          accent="text-rose-600"
        />
        <KpiCard
          icon={Gauge}
          label="全集综合准确率"
          value={toPercent(metrics.overall, 1)}
          sublabel={`拒答判定准确率 ${toPercent(metrics.refusalAccuracy, 1)}`}
          tone="bg-violet-50"
          accent="text-violet-600"
        />
      </div>

      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <ClipboardCheck size={15} className="text-indigo-500" />
              逐题预测明细与标准答案对比
            </h3>
            <p className="mt-0.5 text-[10px] text-slate-400">
              支持按题型过滤；点击行可展开完整回答与核验原因
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {FILTERS.map((option) => (
              <button
                key={option.value}
                type="button"
                onClick={() => setFilter(option.value)}
                className={`rounded-full px-2.5 py-1.5 text-[10px] font-medium transition ${
                  filter === option.value
                    ? "bg-slate-900 text-white"
                    : "border border-slate-200 bg-white text-slate-500 hover:bg-slate-50"
                }`}
              >
                {option.label}
                <span
                  className={`ml-1.5 tabular-nums ${
                    filter === option.value ? "text-slate-300" : "text-slate-400"
                  }`}
                >
                  {filterCounts[option.value] ?? 0}
                </span>
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="space-y-2 p-5">
            <div className="skeleton h-10 w-full" />
            <div className="skeleton h-10 w-full" />
            <div className="skeleton h-10 w-full" />
          </div>
        ) : showEmpty ? (
          <div className="flex flex-col items-center gap-3 px-6 py-16 text-center">
            <span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
              <FlaskConical size={26} />
            </span>
            <div>
              <p className="text-sm font-semibold text-slate-700">评估基准待运行</p>
              <p className="mt-1 max-w-md text-[11px] leading-5 text-slate-400">
                {unavailable
                  ? "评估模块暂不可用；接入后将自动加载 20 道标准评估题与最新可复现报告。"
                  : "当前尚无评估报告。点击「在线运行 20 题基准评估」生成答案准确率、引用命中率与拒答准确率报告。"}
              </p>
            </div>
            <button type="button" className="btn-primary mt-1" onClick={handleRun} disabled={running}>
              {running ? <Loader2 size={14} className="animate-spin" /> : <PlayCircle size={14} />}
              {unavailable ? "重试加载评估模块" : "在线运行 20 题基准评估"}
            </button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1040px] text-left">
              <thead>
                <tr className="border-b border-slate-100 bg-slate-50/70 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                  <th className="px-5 py-3">题号</th>
                  <th className="px-3 py-3">题目</th>
                  <th className="px-3 py-3">题型</th>
                  <th className="px-3 py-3">预期 / 实际决策</th>
                  <th className="px-3 py-3">置信度</th>
                  <th className="px-3 py-3">引用命中</th>
                  <th className="px-3 py-3">答案核对</th>
                  <th className="px-5 py-3 text-right">详情</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredItems.map((item) => {
                  const category = CATEGORY_META[item.category] || {
                    label: item.category || "未知题型",
                    tone: "slate",
                  };
                  const expanded = expandedId === item.id;
                  return (
                    <FragmentRow
                      key={item.id}
                      item={item}
                      category={category}
                      expanded={expanded}
                      onToggle={() => setExpandedId(expanded ? null : item.id)}
                    />
                  );
                })}
                {!filteredItems.length ? (
                  <tr>
                    <td colSpan={8} className="px-5 py-10 text-center text-[11px] text-slate-400">
                      当前筛选条件下暂无题目
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ConfirmDialog
        open={resetOpen}
        title="重置评估结果？"
        description="将删除 eval/results/latest_report.json 与 latest_report.md，但不会删除 20 题题库。重置后可点击「在线运行 20 题基准评估」重新生成全部结果。"
        confirmLabel="确认重置"
        loading={resetting}
        onCancel={() => setResetOpen(false)}
        onConfirm={handleReset}
      />
    </div>
  );
}

function FragmentRow({ item, category, expanded, onToggle }) {
  const categoryTone = CATEGORY_TONE[category.tone] || CATEGORY_TONE.emerald;
  return (
    <>
      <tr className="align-top text-xs transition hover:bg-slate-50/60">
        <td className="px-5 py-3">
          <span className="font-mono text-[10px] font-semibold text-slate-500">{item.id}</span>
        </td>
        <td className="max-w-[340px] px-3 py-3">
          <p className="line-clamp-2 text-[11px] leading-5 text-slate-700">{item.question}</p>
          {item.expectedDoc ? (
            <p className="mt-0.5 truncate text-[9px] text-slate-400">{item.expectedDoc}</p>
          ) : null}
        </td>
        <td className="px-3 py-3">
          <span className={`badge py-0.5 text-[9px] ${categoryTone}`}>{category.label}</span>
        </td>
        <td className="px-3 py-3">
          <DecisionChip decision={item.actualDecision} expected={item.expectedDecision} />
        </td>
        <td className="px-3 py-3 tabular-nums text-[11px] text-slate-600">
          {item.confidence === null || item.confidence === undefined
            ? "—"
            : toPercent(item.confidence)}
        </td>
        <td className="px-3 py-3">
          <BooleanCell value={item.citationHit} />
        </td>
        <td className="px-3 py-3">
          <BooleanCell value={item.answerCorrect} labels={["正确", "错误"]} />
        </td>
        <td className="px-5 py-3 text-right">
          <button
            type="button"
            className="btn-ghost btn-sm"
            onClick={onToggle}
            aria-label="展开题目详情"
          >
            <ChevronDown
              size={13}
              className={`transition ${expanded ? "rotate-180" : ""}`}
            />
          </button>
        </td>
      </tr>
      {expanded ? (
        <tr className="bg-slate-50/70">
          <td colSpan={8} className="px-5 py-4">
            <div className="grid gap-3 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-white p-3">
                <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                  完整回答
                </p>
                <p className="mt-1.5 whitespace-pre-line text-[11px] leading-6 text-slate-600">
                  {item.answer || "—"}
                </p>
              </div>
              <div className="space-y-2">
                <div className="rounded-xl border border-slate-200 bg-white p-3">
                  <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                    核验原因 / 护栏诊断
                  </p>
                  <p className="mt-1.5 text-[11px] leading-5 text-slate-600">
                    {item.reason || "—"}
                  </p>
                </div>
                {item.expectedRejectTypes ? (
                  <div className="rounded-xl border border-slate-200 bg-white p-3">
                    <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                      预期拒答类型
                    </p>
                    <p className="mt-1.5 font-mono text-[10px] text-slate-600">
                      {Array.isArray(item.expectedRejectTypes)
                        ? item.expectedRejectTypes.join(" / ")
                        : item.expectedRejectTypes}
                    </p>
                  </div>
                ) : null}
              </div>
            </div>
          </td>
        </tr>
      ) : null}
    </>
  );
}
