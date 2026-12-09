import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";

const ToastContext = createContext(null);

const TONE_STYLES = {
  success: {
    icon: CheckCircle2,
    iconClass: "text-emerald-500",
    ring: "ring-emerald-100",
    bar: "bg-emerald-500",
  },
  error: {
    icon: XCircle,
    iconClass: "text-rose-500",
    ring: "ring-rose-100",
    bar: "bg-rose-500",
  },
  warning: {
    icon: AlertTriangle,
    iconClass: "text-amber-500",
    ring: "ring-amber-100",
    bar: "bg-amber-500",
  },
  info: {
    icon: Info,
    iconClass: "text-sky-500",
    ring: "ring-sky-100",
    bar: "bg-sky-500",
  },
};

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const timers = useRef(new Map());

  const dismiss = useCallback((id) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
    const timer = timers.current.get(id);
    if (timer) {
      clearTimeout(timer);
      timers.current.delete(id);
    }
  }, []);

  const push = useCallback(
    ({ type = "info", title, message, duration = 4200 }) => {
      const id = `${Date.now()}-${Math.random().toString(16).slice(2)}`;
      setToasts((current) => [...current.slice(-2), { id, type, title, message }]);
      if (duration > 0) {
        const timer = setTimeout(() => dismiss(id), duration);
        timers.current.set(id, timer);
      }
      return id;
    },
    [dismiss],
  );

  const value = useMemo(
    () => ({
      push,
      success: (title, message) => push({ type: "success", title, message }),
      error: (title, message) => push({ type: "error", title, message }),
      warning: (title, message) => push({ type: "warning", title, message }),
      info: (title, message) => push({ type: "info", title, message }),
      dismiss,
    }),
    [push, dismiss],
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed right-5 top-24 z-[100] flex w-[380px] max-w-[calc(100vw-2.5rem)] flex-col gap-2.5">
        {toasts.map((toast) => {
          const tone = TONE_STYLES[toast.type] || TONE_STYLES.info;
          const Icon = tone.icon;
          return (
            <div
              key={toast.id}
              className="pointer-events-auto animate-toast-in overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-float"
            >
              <div className="flex items-start gap-3 p-4">
                <div
                  className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-white ring-4 ${tone.ring}`}
                >
                  <Icon className={tone.iconClass} size={18} />
                </div>
                <div className="min-w-0 flex-1">
                  {toast.title ? (
                    <p className="text-sm font-semibold text-slate-900">{toast.title}</p>
                  ) : null}
                  {toast.message ? (
                    <p className="mt-0.5 text-xs leading-5 text-slate-500">
                      {toast.message}
                    </p>
                  ) : null}
                </div>
                <button
                  type="button"
                  onClick={() => dismiss(toast.id)}
                  className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
                  aria-label="关闭提示"
                >
                  <X size={15} />
                </button>
              </div>
              <div className={`h-0.5 w-full ${tone.bar} opacity-70`} />
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const context = useContext(ToastContext);
  if (!context) {
    throw new Error("useToast 必须在 ToastProvider 内使用");
  }
  return context;
}
