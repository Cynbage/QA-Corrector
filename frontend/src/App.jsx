import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api/client";
import { ACTORS, ACTOR_STORAGE_KEY } from "./constants";
import ConfigBanner from "./components/layout/ConfigBanner";
import Sidebar from "./components/layout/Sidebar";
import Topbar from "./components/layout/Topbar";
import AskView from "./components/qa/AskView";
import KnowledgeView from "./components/knowledge/KnowledgeView";
import TicketsView from "./components/tickets/TicketsView";
import EvalView from "./components/eval/EvalView";
import { useToast } from "./components/ui/Toast";

function loadStoredActor() {
  try {
    const stored = window.localStorage.getItem(ACTOR_STORAGE_KEY);
    return ACTORS.find((item) => item.id === stored) || ACTORS[0];
  } catch {
    return ACTORS[0];
  }
}

export default function App() {
  const toast = useToast();
  const [activeView, setActiveView] = useState("qa");
  const [actor, setActor] = useState(loadStoredActor);
  const [health, setHealth] = useState(null);
  const [counts, setCounts] = useState({});
  const [qaRequest, setQaRequest] = useState(null);
  const [focusTicketId, setFocusTicketId] = useState(null);
  const mainRef = useRef(null);

  const refreshGlobals = useCallback(async () => {
    const [healthResult, ticketResult] = await Promise.allSettled([
      api.getHealth(),
      api.listTickets("ALL"),
    ]);
    if (healthResult.status === "fulfilled") {
      setHealth(healthResult.value);
    } else {
      setHealth(null);
    }
    if (ticketResult.status === "fulfilled") {
      setCounts(ticketResult.value?.counts || {});
    }
  }, []);

  useEffect(() => {
    refreshGlobals();
    const timer = setInterval(refreshGlobals, 30000);
    return () => clearInterval(timer);
  }, [refreshGlobals]);

  useEffect(() => {
    mainRef.current?.scrollTo({ top: 0, behavior: "smooth" });
  }, [activeView]);

  const navigate = useCallback((view) => {
    setActiveView(view);
  }, []);

  const handleActorChange = useCallback(
    (nextActor) => {
      setActor(nextActor);
      try {
        window.localStorage.setItem(ACTOR_STORAGE_KEY, nextActor.id);
      } catch {
        // localStorage 不可用时仍允许本次会话切换
      }
      toast.info(
        "已切换操作身份",
        `${nextActor.name} · ${nextActor.permission}`,
      );
    },
    [toast],
  );

  const handleOpenTicket = useCallback((ticketId) => {
    if (!ticketId) return;
    setFocusTicketId(ticketId);
    setActiveView("tickets");
  }, []);

  const handleReplayQuestion = useCallback((question) => {
    if (!question) return;
    setQaRequest({ question, autoRun: true, nonce: Date.now() });
    setActiveView("qa");
    toast.info("已回到问答台", "正在自动复测该问题，验证权威纠错实时生效");
  }, [toast]);

  const pendingTotal =
    (counts.OPEN_ESCALATION || 0) + (counts.PENDING_REVIEW || 0);

  return (
    <div className="flex h-screen overflow-hidden bg-slate-50">
      <Sidebar
        activeView={activeView}
        onNavigate={navigate}
        health={health}
        pendingTotal={pendingTotal}
      />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar
          activeView={activeView}
          actor={actor}
          onActorChange={handleActorChange}
          health={health}
          counts={counts}
          onNavigate={navigate}
        />
        <ConfigBanner health={health} />
        <main ref={mainRef} className="flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-[1520px] px-6 py-6 lg:px-8">
            {activeView === "qa" ? (
              <AskView
                actor={actor}
                externalRequest={qaRequest}
                onExternalConsumed={() => setQaRequest(null)}
                onOpenTicket={handleOpenTicket}
                refreshGlobals={refreshGlobals}
              />
            ) : null}
            {activeView === "knowledge" ? (
              <KnowledgeView actor={actor} refreshGlobals={refreshGlobals} />
            ) : null}
            {activeView === "tickets" ? (
              <TicketsView
                actor={actor}
                focusTicketId={focusTicketId}
                onFocusConsumed={() => setFocusTicketId(null)}
                onReplayQuestion={handleReplayQuestion}
                refreshGlobals={refreshGlobals}
              />
            ) : null}
            {activeView === "eval" ? <EvalView /> : null}
          </div>
        </main>
      </div>
    </div>
  );
}
