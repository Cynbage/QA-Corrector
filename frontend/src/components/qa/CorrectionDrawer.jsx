import { useEffect, useMemo, useState } from "react";
import { CheckSquare, Loader2, ShieldCheck, Square } from "lucide-react";
import { ERROR_CATEGORIES } from "../../constants";
import { api } from "../../api/client";
import { Drawer } from "../ui/Drawer";
import { useToast } from "../ui/Toast";

export default function CorrectionDrawer({ open, onClose, qa, actor, onSubmitted }) {
  const toast = useToast();
  const [form, setForm] = useState({
    errorCategory: "MISSING_KNOWLEDGE",
    company: "",
    reportPeriod: "",
    correctedAnswer: "",
    evidenceNote: "",
    enqueueReview: true,
  });
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open || !qa) return;
    setForm({
      errorCategory: qa.decision === "REJECT_TO_HUMAN" ? "MISSING_KNOWLEDGE" : "WRONG_NUMBER",
      company: qa.guardrail?.parsed_company || "",
      reportPeriod: qa.guardrail?.parsed_period || "",
      correctedAnswer: "",
      evidenceNote: "",
      enqueueReview: true,
    });
  }, [open, qa]);

  const errorCategoryLabel = useMemo(
    () => ERROR_CATEGORIES.find((item) => item.value === form.errorCategory)?.label,
    [form.errorCategory],
  );

  const update = (key, value) => setForm((current) => ({ ...current, [key]: value }));

  const handleSubmit = async () => {
    if (!qa?.qa_id) {
      toast.error("无法提交纠错", "缺少关联的问答记录 ID");
      return;
    }
    const answer = form.correctedAnswer.trim();
    if (form.enqueueReview && answer.length < 5) {
      toast.warning("无法提交待审核", "提交待审核队列时，权威修正答案至少需要 5 个字符");
      return;
    }
    setSubmitting(true);
    try {
      const ticket = await api.createTicketFromQa({
        qaLogId: qa.qa_id,
        errorCategory: form.errorCategory,
        correctedAnswer: form.correctedAnswer,
        evidenceNote: form.evidenceNote,
        company: form.company,
        reportPeriod: form.reportPeriod,
        enqueueReview: form.enqueueReview,
        actor,
      });
      toast.success(
        form.enqueueReview ? "已提交待审核队列" : "纠错草稿已保存",
        form.enqueueReview
          ? `工单 ${ticket.id.slice(0, 8)}… 已进入 PENDING_REVIEW，需由第二人复核`
          : `工单 ${ticket.id.slice(0, 8)}… 已保存为 DRAFT_SAVED 草稿`,
      );
      onSubmitted?.(ticket);
      onClose?.();
    } catch (error) {
      toast.error("纠错提交失败", error.message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Drawer
      open={open}
      onClose={submitting ? () => {} : onClose}
      title="标记错误 / 人工纠错"
      subtitle={
        qa
          ? `关联问答 ${qa.qa_id?.slice(0, 8) || "—"}… · 当前操作人 ${actor?.name || ""}`
          : undefined
      }
      width="max-w-xl"
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose} disabled={submitting}>
            取消
          </button>
          <button type="button" className="btn-primary" onClick={handleSubmit} disabled={submitting}>
            {submitting ? <Loader2 size={15} className="animate-spin" /> : <ShieldCheck size={15} />}
            {form.enqueueReview ? "提交纠错并送审" : "保存纠错草稿"}
          </button>
        </>
      }
    >
      {qa ? (
        <div className="space-y-5">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
              原始提问
            </p>
            <p className="mt-1.5 text-sm font-medium leading-6 text-slate-800">{qa.question}</p>
            <p className="mt-2 line-clamp-3 text-xs leading-5 text-slate-500">
              {qa.answer}
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="error-category">
                错误类型
              </label>
              <select
                id="error-category"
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
              <p className="mt-1.5 text-[11px] text-slate-400">{errorCategoryLabel}</p>
            </div>
            <div>
              <label className="label" htmlFor="qa-company">
                关联主体
              </label>
              <input
                id="qa-company"
                className="input"
                placeholder="如：星海科技"
                value={form.company}
                onChange={(event) => update("company", event.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="qa-period">
                报告期
              </label>
              <input
                id="qa-period"
                className="input"
                placeholder="如：2024Q3"
                value={form.reportPeriod}
                onChange={(event) => update("reportPeriod", event.target.value)}
              />
            </div>
            <div className="flex items-end">
              <div className="w-full rounded-xl border border-dashed border-slate-200 bg-slate-50/80 px-3 py-2.5">
                <p className="text-[11px] text-slate-400">纠错提交人</p>
                <p className="mt-0.5 truncate text-xs font-semibold text-slate-700">
                  {actor?.name}
                </p>
              </div>
            </div>
          </div>

          <div>
            <label className="label" htmlFor="corrected-answer">
              标准正确答案 <span className="text-rose-500">*</span>
            </label>
            <textarea
              id="corrected-answer"
              className="input min-h-[140px] resize-y leading-6"
              placeholder="请填写经核实的标准答案，建议包含准确数字、单位与口径…"
              value={form.correctedAnswer}
              onChange={(event) => update("correctedAnswer", event.target.value)}
            />
            <div className="mt-1 flex items-center justify-between text-[11px]">
              <span className="text-slate-400">提交待审核时至少 5 个字符</span>
              <span
                className={`tabular-nums ${
                  form.correctedAnswer.trim().length >= 5
                    ? "text-emerald-500"
                    : "text-slate-400"
                }`}
              >
                {form.correctedAnswer.trim().length} 字
              </span>
            </div>
          </div>

          <div>
            <label className="label" htmlFor="evidence-note">
              权威依据与口径说明
            </label>
            <textarea
              id="evidence-note"
              className="input min-h-[90px] resize-y leading-6"
              placeholder="如：依据公司 2024 年三季报第 2 页研发投入披露…"
              value={form.evidenceNote}
              onChange={(event) => update("evidenceNote", event.target.value)}
            />
          </div>

          <button
            type="button"
            onClick={() => update("enqueueReview", !form.enqueueReview)}
            className={`flex w-full items-start gap-3 rounded-xl border p-4 text-left transition ${
              form.enqueueReview
                ? "border-indigo-300 bg-indigo-50/70 ring-2 ring-indigo-500/10"
                : "border-slate-200 bg-white hover:border-slate-300"
            }`}
          >
            <span
              className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md ${
                form.enqueueReview ? "text-indigo-600" : "text-slate-300"
              }`}
            >
              {form.enqueueReview ? <CheckSquare size={20} /> : <Square size={20} />}
            </span>
            <span>
              <span className="block text-sm font-semibold text-slate-800">
                提交并加入待审核队列
              </span>
              <span className="mt-0.5 block text-[11px] leading-5 text-slate-500">
                不勾选则仅保存草稿（DRAFT_SAVED）。勾选后进入 PENDING_REVIEW，必须由第二人复核，
                纠错提交人不能审核自己的工单。
              </span>
            </span>
          </button>
        </div>
      ) : null}
    </Drawer>
  );
}
