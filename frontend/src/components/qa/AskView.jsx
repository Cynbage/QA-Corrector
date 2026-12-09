import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  BookOpenCheck,
  CheckCircle2,
  ChevronRight,
  CircleDot,
  Clock3,
  Database,
  Loader2,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wand2,
} from "lucide-react";
import { api } from "../../api/client";
import {
  DEMO_QUESTIONS,
  REJECT_REASON_LABELS,
  TICKET_STATUS_META,
} from "../../constants";
import { confidenceTone, formatTimeShort, toPercent, truncate } from "../../utils/format";
import AnswerCard from "./AnswerCard";
import CorrectionDrawer from "./CorrectionDrawer";
import { useToast } from "../ui/Toast";

const PHASES = [
  { label: "混合检索", detail: "Dense 余弦 + 金融 BM25 召回候选证据" },
  { label: "证据核验", detail: "DeepSeek 跨期对齐 / 数字冲突 / 无答案核验" },
  { label: "后置门控", detail: "逐字数字溯源与综合置信度阈值校验" },
];

function DecisionChip({ decision, rejectReason }) {
  if (decision === "ANSWER") {
    return (
      <span className="badge bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200">
        <CheckCircle2 size={11} /> 合规作答
      </span>
    );
  }
  return (
    <span className="badge bg-rose-50 text-rose-700 ring-1 ring-rose-200">
      <ShieldAlert size={11} />
      {REJECT_REASON_LABELS[rejectReason] || "风控拦截"}
    </span>
  );
}

export default function AskView({
  actor,
  externalRequest,
  onExternalConsumed,
  onOpenTicket,
  refreshGlobals,
}) {
  const toast = useToast();
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState(null);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(false);
  const [phase, setPhase] = useState(0);
  const [error, setError] = useState(null);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [correctionTarget, setCorrectionTarget] = useState(null);
  const resultRef = useRef(null);
  const lastExternalNonce = useRef(0);

  async function loadHistory() {
    setHistoryLoading(true);
    try {
      const data = await api.getQaHistory(30);
      setHistory(Array.isArray(data) ? data : []);
    } catch (loadError) {
      setHistory([]);
      toast.error("问答历史加载失败", loadError.message);
    } finally {
      setHistoryLoading(false);
    }
  }

  useEffect(() => {
    loadHistory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!loading) {
      setPhase(0);
      return undefined;
    }
    const timer = setInterval(() => {
      setPhase((current) => Math.min(current + 1, PHASES.length - 1));
    }, 2300);
    return () => clearInterval(timer);
  }, [loading]);

  async function runAsk(value) {
    const trimmed = String(value ?? question).trim();
    if (!trimmed || loading) return;
    setQuestion(trimmed);
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const data = await api.askQuestion({ question: trimmed, actor });
      setResult(data);
      toast[data.decision === "ANSWER" ? "success" : "warning"](
        data.decision === "ANSWER" ? "已获得有据可查的回答" : "触发风控护栏，已拒答转人工",
        data.decision === "ANSWER"
          ? `综合置信度 ${toPercent(data.confidence)}，引用 ${data.citations?.length || 0} 条原文证据`
          : data.guardrail?.reason || "请前往人工纠错工作台处理自动工单",
      );
      setTimeout(() => resultRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 120);
      loadHistory();
      refreshGlobals?.();
    } catch (askError) {
      setError(askError);
      toast.error(
        askError.status === 503 ? "大模型未配置" : "问答核验失败",
        askError.message,
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (!externalRequest?.nonce || externalRequest.nonce === lastExternalNonce.current) {
      return;
    }
    lastExternalNonce.current = externalRequest.nonce;
    const nextQuestion = externalRequest.question || "";
    setQuestion(nextQuestion);
    if (externalRequest.autoRun && nextQuestion) {
      runAsk(nextQuestion);
    }
    onExternalConsumed?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [externalRequest?.nonce]);

  const handleCopy = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success("已复制到剪贴板");
    } catch {
      toast.warning("复制失败", "当前浏览器不允许访问剪贴板");
    }
  };

  const showCorrection = (target) => {
    if (!target) return;
    setCorrectionTarget({
      ...target,
      guardrail: target.guardrail || {},
    });
  };

  return (
    <div className="space-y-6">
      <section className="relative overflow-hidden rounded-2xl bg-slate-900 px-6 py-6 text-white shadow-float sm:px-8">
        <div
          className="pointer-events-none absolute inset-0 opacity-60"
          style={{
            backgroundImage:
              "radial-gradient(circle at 82% 12%, rgba(99,102,241,0.45), transparent 34%), radial-gradient(circle at 12% 100%, rgba(14,165,233,0.22), transparent 32%)",
          }}
        />
        <div className="relative flex flex-col justify-between gap-5 lg:flex-row lg:items-center">
          <div>
            <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-indigo-300">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
              Controlled Agentic RAG
            </div>
            <h2 className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">
              让每一个投研结论，都有原文可查
            </h2>
            <p className="mt-1.5 max-w-2xl text-xs leading-6 text-slate-400">
              本地 BAAI/bge-small-zh-v1.5 混合检索 + DeepSeek 证据核验 + 三层防幻觉护栏；
              遇到超期、篡改或知识库缺失时，系统明确拒答并自动转人工复核。
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {[
              { icon: Search, text: "Dense + BM25" },
              { icon: ShieldCheck, text: "三层护栏" },
              { icon: Database, text: "原文逐字溯源" },
              { icon: BookOpenCheck, text: "权威纠错优先" },
            ].map((item) => (
              <span
                key={item.text}
                className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/5 px-3 py-1.5 text-[10px] font-medium text-slate-300"
              >
                <item.icon size={12} className="text-indigo-300" />
                {item.text}
              </span>
            ))}
          </div>
        </div>
      </section>

      <section className="card p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <Wand2 size={15} className="text-indigo-500" />
              一键演示题库
            </h3>
            <p className="mt-1 text-[11px] text-slate-400">
              点击任意胶囊即可直接发起提问，覆盖常规精准问答与三类陷阱拦截
            </p>
          </div>
          <span className="badge bg-slate-100 text-slate-500">点击即发送</span>
        </div>

        <div className="mt-4 grid gap-4 xl:grid-cols-2">
          <div className="rounded-xl border border-emerald-100 bg-emerald-50/40 p-3.5">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-emerald-500" />
              <p className="text-[11px] font-semibold text-emerald-800">
                常规财报 / 研报精准问答
              </p>
              <span className="text-[10px] text-emerald-600/70">3 题</span>
            </div>
            <div className="mt-2.5 space-y-2">
              {DEMO_QUESTIONS.normal.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  disabled={loading}
                  onClick={() => runAsk(item.question)}
                  className="group flex w-full items-center justify-between gap-3 rounded-lg border border-emerald-100 bg-white px-3 py-2.5 text-left transition hover:border-emerald-300 hover:shadow-sm disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <span className="min-w-0">
                    <span className="block text-[10px] font-semibold text-emerald-600">
                      {item.label}
                    </span>
                    <span className="mt-0.5 block truncate text-[11px] text-slate-600">
                      {item.question}
                    </span>
                  </span>
                  <ChevronRight
                    size={14}
                    className="shrink-0 text-emerald-300 transition group-hover:translate-x-0.5 group-hover:text-emerald-500"
                  />
                </button>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-rose-100 bg-rose-50/40 p-3.5">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-rose-500" />
              <p className="text-[11px] font-semibold text-rose-800">
                三大陷阱风控拦截实测
              </p>
              <span className="text-[10px] text-rose-500/70">各 1 题</span>
            </div>
            <div className="mt-2.5 space-y-2">
              {DEMO_QUESTIONS.traps.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  disabled={loading}
                  onClick={() => runAsk(item.question)}
                  className="group flex w-full items-center justify-between gap-3 rounded-lg border border-rose-100 bg-white px-3 py-2.5 text-left transition hover:border-rose-300 hover:shadow-sm disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <span className="min-w-0">
                    <span className="badge bg-rose-50 py-0.5 text-[9px] text-rose-600">
                      {item.tag}
                    </span>
                    <span className="mt-1 block truncate text-[11px] text-slate-600">
                      {item.question}
                    </span>
                  </span>
                  <ArrowUpRight
                    size={14}
                    className="shrink-0 text-rose-300 transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-rose-500"
                  />
                </button>
              ))}
            </div>
          </div>
        </div>
      </section>

      <section className="card p-5">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            runAsk(question);
          }}
        >
          <div className="flex items-center justify-between">
            <label htmlFor="ask-question" className="label mb-0">
              向投研知识库提问
            </label>
            <span className="text-[10px] text-slate-400">
              Ctrl / ⌘ + Enter 快速提交
            </span>
          </div>
          <div className="relative mt-2">
            <textarea
              id="ask-question"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
                  event.preventDefault();
                  runAsk(question);
                }
              }}
              rows={3}
              placeholder="例如：星海科技2024年前三季度营业收入和归母净利润分别是多少？"
              className="input min-h-[110px] resize-y pr-4 text-sm leading-6"
              disabled={loading}
            />
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-400">
              <span className="badge bg-emerald-50 text-emerald-600">拒答自动转人工 · 开启</span>
              <span className="badge bg-slate-100 text-slate-500">
                Top-5 检索 · 阈值 0.48
              </span>
              <span>
                {actor?.role === "EMPLOYEE" ? "当前身份：投研员工" : `当前身份：${actor?.name}`}
              </span>
            </div>
            <button type="submit" className="btn-primary" disabled={loading || !question.trim()}>
              {loading ? <Loader2 size={15} className="animate-spin" /> : <Sparkles size={15} />}
              {loading ? "护栏核验中…" : "开始核验并回答"}
            </button>
          </div>
        </form>
      </section>

      {loading ? (
        <section className="card overflow-hidden p-5">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-700">
            <Loader2 size={15} className="animate-spin text-indigo-500" />
            正在执行受控 Agentic RAG 四阶段核验
          </div>
          <div className="mt-4 grid gap-2 sm:grid-cols-3">
            {PHASES.map((item, index) => {
              const done = index < phase;
              const active = index === phase;
              return (
                <div
                  key={item.label}
                  className={`rounded-xl border px-3 py-3 transition ${
                    active
                      ? "border-indigo-200 bg-indigo-50/60"
                      : done
                        ? "border-emerald-100 bg-emerald-50/40"
                        : "border-slate-100 bg-slate-50/50"
                  }`}
                >
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold">
                    {done ? (
                      <CheckCircle2 size={13} className="text-emerald-500" />
                    ) : active ? (
                      <CircleDot size={13} className="animate-pulse text-indigo-500" />
                    ) : (
                      <CircleDot size={13} className="text-slate-300" />
                    )}
                    <span className={active ? "text-indigo-700" : "text-slate-600"}>
                      {item.label}
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-2 text-[10px] leading-4 text-slate-400">
                    {item.detail}
                  </p>
                </div>
              );
            })}
          </div>
          <div className="mt-4 space-y-2">
            <div className="skeleton h-3 w-3/4" />
            <div className="skeleton h-3 w-full" />
            <div className="skeleton h-3 w-5/6" />
          </div>
        </section>
      ) : null}

      {error ? (
        <section className="card border-rose-200 bg-rose-50/50 p-5">
          <div className="flex items-start gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-rose-100 text-rose-600">
              <AlertTriangle size={18} />
            </span>
            <div>
              <p className="text-sm font-semibold text-rose-900">
                {error.status === 503 ? "大模型核验引擎尚未配置" : "问答请求未完成"}
              </p>
              <p className="mt-1 text-xs leading-5 text-rose-700">{error.message}</p>
              {error.status === 503 ? (
                <p className="mt-2 rounded-lg bg-white/70 px-3 py-2 font-mono text-[10px] text-rose-600">
                  在根目录 .env 中配置 DEEPSEEK_API_KEY=sk-... 后重启后端服务
                </p>
              ) : null}
              <button
                type="button"
                onClick={() => runAsk(question)}
                className="mt-3 inline-flex items-center gap-1 text-[11px] font-semibold text-rose-700 hover:text-rose-900"
              >
                <RefreshCw size={12} /> 重新尝试
              </button>
            </div>
          </div>
        </section>
      ) : null}

      <div ref={resultRef}>
        {result ? (
          <AnswerCard
            result={result}
            actor={actor}
            onOpenTicket={onOpenTicket}
            onCorrect={showCorrection}
            onCopy={handleCopy}
          />
        ) : null}
      </div>

      <section className="card overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <Clock3 size={15} className="text-slate-400" />
              最近问答历史
            </h3>
            <p className="mt-0.5 text-[11px] text-slate-400">
              任意历史记录均可标记错误并进入人工纠错闭环
            </p>
          </div>
          <button
            type="button"
            className="btn-ghost btn-sm"
            onClick={loadHistory}
            disabled={historyLoading}
          >
            <RefreshCw size={13} className={historyLoading ? "animate-spin" : ""} />
            刷新
          </button>
        </div>

        {historyLoading ? (
          <div className="space-y-3 p-5">
            <div className="skeleton h-14 w-full" />
            <div className="skeleton h-14 w-full" />
          </div>
        ) : history.length ? (
          <div className="divide-y divide-slate-100">
            {history.map((item) => {
              const tone = confidenceTone(item.confidence, item.decision);
              const ticketMeta = item.ticket_status
                ? TICKET_STATUS_META[item.ticket_status]
                : null;
              return (
                <div
                  key={item.qa_id}
                  className="flex flex-col gap-3 px-5 py-4 transition hover:bg-slate-50/70 sm:flex-row sm:items-center"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <DecisionChip
                        decision={item.decision}
                        rejectReason={item.reject_reason_type}
                      />
                      <span
                        className={`text-[10px] font-semibold tabular-nums ${
                          tone === "emerald"
                            ? "text-emerald-600"
                            : tone === "amber"
                              ? "text-amber-600"
                              : "text-rose-600"
                        }`}
                      >
                        {toPercent(item.confidence)}
                      </span>
                      {ticketMeta ? (
                        <span className="badge bg-slate-100 text-slate-500">
                          工单 · {ticketMeta.short}
                        </span>
                      ) : null}
                      <span className="text-[10px] text-slate-400">
                        {formatTimeShort(item.created_at)}
                      </span>
                    </div>
                    <p className="mt-1.5 truncate text-xs font-medium text-slate-700">
                      {item.question}
                    </p>
                    <p className="mt-0.5 line-clamp-1 text-[11px] text-slate-400">
                      {truncate(item.answer, 140)}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <button
                      type="button"
                      className="btn-ghost btn-sm"
                      onClick={() => {
                        setResult({ ...item, auto_ticket_id: null });
                        setTimeout(
                          () => resultRef.current?.scrollIntoView({ behavior: "smooth" }),
                          60,
                        );
                      }}
                    >
                      回看
                    </button>
                    {item.ticket_id ? (
                      <button
                        type="button"
                        className="btn-ghost btn-sm text-indigo-600"
                        onClick={() => onOpenTicket?.(item.ticket_id)}
                      >
                        查看工单
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="btn-secondary btn-sm"
                      onClick={() => showCorrection(item)}
                    >
                      <AlertTriangle size={12} />
                      标记错误
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="flex flex-col items-center gap-2 px-5 py-10 text-center">
            <BookOpenCheck size={22} className="text-slate-300" />
            <p className="text-xs text-slate-400">暂无问答历史，试试上方演示题库</p>
          </div>
        )}
      </section>

      <CorrectionDrawer
        open={Boolean(correctionTarget)}
        onClose={() => setCorrectionTarget(null)}
        qa={correctionTarget}
        actor={actor}
        onSubmitted={() => {
          refreshGlobals?.();
          loadHistory();
        }}
      />
    </div>
  );
}
