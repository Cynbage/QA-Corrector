import {
  Activity,
  BarChart3,
  Database,
  MessageSquareText,
  ShieldCheck,
} from "lucide-react";

const NAV_ITEMS = [
  {
    id: "qa",
    label: "智能问答",
    description: "有据可查的投研回答",
    icon: MessageSquareText,
  },
  {
    id: "knowledge",
    label: "知识库",
    description: "文档解析与切片索引",
    icon: Database,
  },
  {
    id: "tickets",
    label: "人工纠错与审核",
    description: "四眼复核闭环",
    icon: ShieldCheck,
    badge: true,
  },
  {
    id: "eval",
    label: "评估基准",
    description: "20 题量化复现",
    icon: BarChart3,
  },
];

function NavItem({ item, active, badgeCount, onClick }) {
  const Icon = item.icon;
  return (
    <button
      type="button"
      onClick={() => onClick(item.id)}
      className={`group relative flex w-full items-center gap-3 rounded-xl px-3 py-3 text-left transition ${
        active
          ? "bg-white/10 text-white shadow-inner shadow-white/5"
          : "text-slate-400 hover:bg-white/5 hover:text-slate-100"
      }`}
    >
      {active ? (
        <span className="absolute -left-3 top-1/2 h-6 w-1 -translate-y-1/2 rounded-r-full bg-indigo-400" />
      ) : null}
      <span
        className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg transition ${
          active
            ? "bg-indigo-500/20 text-indigo-200"
            : "bg-white/5 text-slate-500 group-hover:text-slate-300"
        }`}
      >
        <Icon size={18} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2 text-sm font-medium">
          {item.label}
          {item.badge && badgeCount > 0 ? (
            <span className="inline-flex min-w-[20px] items-center justify-center rounded-full bg-rose-500 px-1.5 py-0.5 text-[10px] font-semibold leading-none text-white shadow-sm">
              {badgeCount > 99 ? "99+" : badgeCount}
            </span>
          ) : null}
        </span>
        <span className="mt-0.5 block text-[11px] text-slate-500 group-hover:text-slate-400">
          {item.description}
        </span>
      </span>
    </button>
  );
}

export default function Sidebar({ activeView, onNavigate, health, pendingTotal }) {
  const online = Boolean(health);
  const llmConfigured = Boolean(health?.llm_configured);

  return (
    <aside className="flex w-64 shrink-0 flex-col bg-slate-900 text-slate-100">
      <nav className="flex-1 overflow-y-auto px-3 pb-3 pt-6">
        <p className="px-3 pb-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-600">
          工作台导航
        </p>
        <div className="space-y-1">
          {NAV_ITEMS.map((item) => (
            <NavItem
              key={item.id}
              item={item}
              active={activeView === item.id}
              badgeCount={pendingTotal}
              onClick={onNavigate}
            />
          ))}
        </div>
      </nav>

      <div className="m-4 rounded-2xl border border-white/10 bg-white/[0.04] p-4">
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-2 text-xs font-semibold text-slate-200">
            <span className="relative flex h-2 w-2">
              {online ? (
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
              ) : null}
              <span
                className={`relative inline-flex h-2 w-2 rounded-full ${
                  online ? "bg-emerald-400" : "bg-rose-400"
                }`}
              />
            </span>
            {online ? "系统连接正常" : "服务连接中"}
          </span>
          <Activity size={14} className={online ? "text-emerald-400" : "text-rose-400"} />
        </div>
        <div className="mt-3 border-t border-white/10 pt-3">
          <div className="flex items-center justify-between text-[10px]">
            <span className="text-slate-500">LLM 核验引擎</span>
            <span className={llmConfigured ? "text-emerald-400" : "text-amber-400"}>
              {llmConfigured ? "已配置" : "待配置"}
            </span>
          </div>
          <p className="mt-1 truncate text-[10px] text-slate-600">
            {health?.embedding_model || "BAAI/bge-small-zh-v1.5"}
          </p>
        </div>
      </div>
    </aside>
  );
}
