import { useEffect, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  FileStack,
  Layers,
  ShieldCheck,
} from "lucide-react";
import { ACTORS, ROLE_LABELS, VIEW_META } from "../../constants";
import { initialOf } from "../../utils/format";

const ACCENTS = {
  sky: {
    avatar: "bg-sky-100 text-sky-700",
    ring: "ring-sky-200",
    chip: "bg-sky-50 text-sky-700",
  },
  indigo: {
    avatar: "bg-indigo-100 text-indigo-700",
    ring: "ring-indigo-200",
    chip: "bg-indigo-50 text-indigo-700",
  },
  violet: {
    avatar: "bg-violet-100 text-violet-700",
    ring: "ring-violet-200",
    chip: "bg-violet-50 text-violet-700",
  },
  emerald: {
    avatar: "bg-emerald-100 text-emerald-700",
    ring: "ring-emerald-200",
    chip: "bg-emerald-50 text-emerald-700",
  },
};

function RoleSwitcher({ actor, onActorChange }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const accent = ACCENTS[actor.accent] || ACCENTS.indigo;

  useEffect(() => {
    if (!open) return undefined;
    const handleClick = (event) => {
      if (ref.current && !ref.current.contains(event.target)) setOpen(false);
    };
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((current) => !current)}
        className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white py-1.5 pl-1.5 pr-3 text-left shadow-sm transition hover:border-slate-300 hover:shadow"
      >
        <span
          className={`flex h-9 w-9 items-center justify-center rounded-lg text-sm font-semibold ${accent.avatar}`}
        >
          {initialOf(actor.short)}
        </span>
        <span className="hidden min-w-0 sm:block">
          <span className="flex items-center gap-1.5">
            <span className="max-w-[150px] truncate text-xs font-semibold text-slate-800">
              {actor.name}
            </span>
            <span className={`badge py-0.5 text-[10px] ${accent.chip}`}>
              {ROLE_LABELS[actor.role]}
            </span>
          </span>
          <span className="mt-0.5 block text-[10px] text-slate-400">
            {actor.permission}
          </span>
        </span>
        <ChevronDown
          size={15}
          className={`shrink-0 text-slate-400 transition ${open ? "rotate-180" : ""}`}
        />
      </button>

      {open ? (
        <div className="absolute right-0 top-full z-50 mt-2 w-[330px] animate-fade-in overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-float">
          <div className="border-b border-slate-100 px-4 py-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-400">
              当前操作身份切换器
            </p>
            <p className="mt-1 text-[11px] text-slate-400">
              演示环境中可一键切换身份，体验四眼原则校验
            </p>
          </div>
          <div className="p-2">
            {ACTORS.map((item) => {
              const itemAccent = ACCENTS[item.accent] || ACCENTS.indigo;
              const selected = item.id === actor.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    onActorChange(item);
                    setOpen(false);
                  }}
                  className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left transition ${
                    selected ? "bg-slate-50" : "hover:bg-slate-50"
                  }`}
                >
                  <span
                    className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-sm font-semibold ${itemAccent.avatar}`}
                  >
                    {initialOf(item.short)}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-xs font-semibold text-slate-800">
                      {item.name}
                    </span>
                    <span className="mt-0.5 flex items-center gap-2 text-[10px] text-slate-400">
                      <span className={`rounded px-1.5 py-0.5 ${itemAccent.chip}`}>
                        {ROLE_LABELS[item.role]}
                      </span>
                      {item.permission}
                    </span>
                  </span>
                  {selected ? <Check size={16} className="text-indigo-600" /> : null}
                </button>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}

export default function Topbar({
  activeView,
  actor,
  onActorChange,
  health,
  counts,
  onNavigate,
}) {
  const meta = VIEW_META[activeView] || VIEW_META.qa;
  const stats = health?.stats;
  const pendingTotal = (counts?.OPEN_ESCALATION || 0) + (counts?.PENDING_REVIEW || 0);

  return (
    <header className="flex h-[76px] shrink-0 items-center justify-between gap-4 border-b border-slate-200 bg-white px-6">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <h1 className="truncate text-[17px] font-semibold tracking-tight text-slate-900">
            {meta.title}
          </h1>
          <span className="badge bg-slate-100 text-slate-500">V1.0</span>
        </div>
        {meta.subtitle ? (
          <p className="mt-0.5 truncate text-[11px] text-slate-400">{meta.subtitle}</p>
        ) : null}
      </div>

      <div className="flex items-center gap-3">
        <div className="hidden items-center gap-2 lg:flex">
          <button
            type="button"
            onClick={() => onNavigate("knowledge")}
            className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50/80 px-3 py-1.5 text-[11px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-white"
          >
            <FileStack size={13} className="text-indigo-500" />
            投研文档
            <span className="font-semibold tabular-nums text-slate-900">
              {stats?.document_count ?? "—"}
            </span>
          </button>
          <button
            type="button"
            onClick={() => onNavigate("knowledge")}
            className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50/80 px-3 py-1.5 text-[11px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-white"
          >
            <Layers size={13} className="text-sky-500" />
            切片
            <span className="font-semibold tabular-nums text-slate-900">
              {stats?.active_chunk_count ?? "—"}
            </span>
          </button>
          <button
            type="button"
            onClick={() => onNavigate("tickets")}
            className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50/80 px-3 py-1.5 text-[11px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-white"
          >
            <ShieldCheck size={13} className="text-amber-500" />
            待办
            <span className="font-semibold tabular-nums text-slate-900">
              {pendingTotal}
            </span>
          </button>
        </div>

        <div className="hidden h-8 w-px bg-slate-200 xl:block" />

        <div className="hidden items-center gap-2 xl:flex">
          <span className="text-[10px] font-medium uppercase tracking-[0.14em] text-slate-400">
            当前操作人
          </span>
        </div>

        <RoleSwitcher actor={actor} onActorChange={onActorChange} />
      </div>
    </header>
  );
}
