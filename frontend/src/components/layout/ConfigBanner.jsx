import { useState } from "react";
import { ChevronDown, KeyRound, X } from "lucide-react";

export default function ConfigBanner({ health }) {
  const [visible, setVisible] = useState(true);
  const [expanded, setExpanded] = useState(false);

  if (!health || health.llm_configured || !visible) return null;

  return (
    <div className="border-b border-amber-200/70 bg-gradient-to-r from-amber-50 via-orange-50 to-amber-50 px-6 py-2.5">
      <div className="flex items-center gap-3">
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-amber-100 text-amber-600">
          <KeyRound size={14} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold text-amber-900">
            尚未配置 DeepSeek API Key，智能问答的生成式核验环节将返回 503
          </p>
          <p className="mt-0.5 text-[11px] text-amber-700/80">
            请在项目根目录 <code className="rounded bg-amber-100/70 px-1 py-0.5 font-mono">.env</code>{" "}
            中配置 <code className="rounded bg-amber-100/70 px-1 py-0.5 font-mono">DEEPSEEK_API_KEY</code>，
            重启后端后即可完成证据核验与受控生成。
          </p>
        </div>
        <button
          type="button"
          onClick={() => setExpanded((current) => !current)}
          className="flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium text-amber-800 transition hover:bg-amber-100"
        >
          {expanded ? "收起" : "查看配置步骤"}
          <ChevronDown size={13} className={`transition ${expanded ? "rotate-180" : ""}`} />
        </button>
        <button
          type="button"
          onClick={() => setVisible(false)}
          className="rounded-lg p-1 text-amber-500 transition hover:bg-amber-100 hover:text-amber-700"
          aria-label="关闭配置提示"
        >
          <X size={15} />
        </button>
      </div>

      {expanded ? (
        <div className="mt-2 grid gap-2 rounded-xl border border-amber-200/70 bg-white/60 p-3 text-[11px] text-amber-900 md:grid-cols-3">
          <div>
            <span className="font-semibold">1. 复制模板</span>
            <p className="mt-1 font-mono text-[10px] text-amber-700">copy .env.example .env</p>
          </div>
          <div>
            <span className="font-semibold">2. 填入密钥</span>
            <p className="mt-1 font-mono text-[10px] text-amber-700">
              DEEPSEEK_API_KEY=sk-...
            </p>
          </div>
          <div>
            <span className="font-semibold">3. 重启服务</span>
            <p className="mt-1 font-mono text-[10px] text-amber-700">
              uvicorn app.main:app --reload
            </p>
          </div>
        </div>
      ) : null}
    </div>
  );
}
