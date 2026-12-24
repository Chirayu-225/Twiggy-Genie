"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { api, ApiError, goToLogin, tokenStore } from "@/lib/api";
import { streamChat } from "@/lib/chat";
import { chatReducer, historyToMessages, initialChatState } from "@/lib/chatState";
import { decideScroll, distanceFromBottom } from "@/lib/scroll";
import type { Cart, ConversationSummary, HistoryMessage, Order } from "@/lib/types";
import { AppHeader } from "./AppHeader";
import { CartPanel } from "./CartPanel";
import { GroupShare, useGroupOrder } from "./GroupShare";
import { Composer } from "./Composer";
import { MessageList } from "./MessageList";
import { OrderCard } from "./OrderCard";
import { PreviewCard } from "./PreviewCard";
import { Sidebar } from "./Sidebar";
import { SuggestionsPanel } from "./SuggestionsPanel";
import { useSpokenReplies } from "./useVoice";

const SUGGESTIONS = ["Veg biryani under 300", "Something spicy, no peanuts, in 30 minutes", "Show my last order"];

export function ChatScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const firstConversation = useRef(params.get("c"));
  const [state, dispatch] = useReducer(chatReducer, initialChatState);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [panel, setPanel] = useState<"none" | "chats" | "cart">("none");
  const abort = useRef<AbortController | null>(null);
  const scroller = useRef<HTMLDivElement | null>(null);
  const content = useRef<HTMLDivElement | null>(null);
  // Distance from the bottom at the last scroll event: where the user was before new content arrived.
  const lastDistance = useRef(0);
  const [hasNew, setHasNew] = useState(false);

  // Read a new answer aloud when it is complete. Saved chats that are only opened stay silent.
  const voice = useSpokenReplies();
  const { speak } = voice;
  const answering = useRef(false);
  useEffect(() => {
    if (answering.current && !state.streaming) {
      const last = state.messages[state.messages.length - 1];
      if (last?.role === "assistant" && !last.text.endsWith("(stopped)")) speak(last.text);
    }
    answering.current = state.streaming;
  }, [state.streaming, state.messages, speak]);

  const loadConversations = useCallback(async () => {
    try {
      setConversations(await api<ConversationSummary[]>("/api/chat/conversations?limit=50"));
    } catch {
      /* the list is optional */
    }
  }, []);

  const loadConversation = useCallback(
    async (id: number) => {
      try {
        const saved = await api<{ messages: HistoryMessage[] }>(`/api/chat/conversations/${id}`);
        lastDistance.current = 0; // a chat that was just opened starts at the bottom
        dispatch({ type: "history", conversationId: id, messages: historyToMessages(saved.messages) });
      } catch {
        dispatch({ type: "reset" });
        router.replace("/chat");
      }
    },
    [router],
  );

  useEffect(() => {
    if (!tokenStore.get()) {
      router.replace("/login");
      return;
    }
    api<ConversationSummary[]>("/api/chat/conversations?limit=50")
      .then(setConversations)
      .catch(() => undefined);
    api<Cart>("/api/cart")
      .then((cart) => dispatch({ type: "cart_loaded", cart }))
      .catch(() => undefined);
    const first = Number(firstConversation.current);
    if (first > 0) void loadConversation(first);
  }, [router, loadConversation]);

  // Any growth of the message area (streamed text, tool rows, the preview card) follows the scroll rule.
  useEffect(() => {
    const box = scroller.current;
    const inner = content.current;
    if (!box || !inner) return;
    const observer = new ResizeObserver(() => {
      if (decideScroll(lastDistance.current) === "scroll") {
        box.scrollTop = box.scrollHeight;
        lastDistance.current = 0;
      } else {
        setHasNew(true);
      }
    });
    observer.observe(inner);
    return () => observer.disconnect();
  }, []);

  function onScroll() {
    if (!scroller.current) return;
    lastDistance.current = distanceFromBottom(scroller.current);
    if (decideScroll(lastDistance.current) === "scroll") setHasNew(false);
  }

  function jumpToBottom() {
    const box = scroller.current;
    if (box) box.scrollTop = box.scrollHeight;
    lastDistance.current = 0;
    setHasNew(false);
  }

  async function send(text: string) {
    const message = text.trim();
    if (!message || state.streaming) return;
    const isNew = state.conversationId === null;
    voice.silence();
    lastDistance.current = 0; // the user's own message always scrolls to the bottom
    dispatch({ type: "send", text: message });
    const controller = new AbortController();
    abort.current = controller;
    try {
      await streamChat({
        message,
        conversationId: state.conversationId,
        signal: controller.signal,
        onEvent: (event) => {
          dispatch({ type: "event", event });
          if (event.type === "start" && isNew) window.history.replaceState(null, "", `/chat?c=${event.data.conversation_id}`);
        },
      });
      dispatch({ type: "ended" });
    } catch (error) {
      if (controller.signal.aborted) dispatch({ type: "stopped" });
      else if (error instanceof ApiError && error.status === 401) goToLogin();
      else if (error instanceof ApiError) dispatch({ type: "failed", code: error.code, message: error.message });
      else dispatch({ type: "failed", code: "NETWORK", message: "Network error" });
    } finally {
      abort.current = null;
      void loadConversations();
    }
  }

  function startNew() {
    lastDistance.current = 0;
    setHasNew(false);
    dispatch({ type: "reset" });
    setPanel("none");
    router.push("/chat");
  }

  function open(id: number) {
    setPanel("none");
    router.push(`/chat?c=${id}`);
    void loadConversation(id);
  }

  async function remove(id: number) {
    try {
      await api(`/api/chat/conversations/${id}`, { method: "DELETE" });
      if (id === state.conversationId) startNew();
      await loadConversations();
    } catch (e) {
      window.alert(e instanceof ApiError ? e.message : "Could not delete the chat.");
    }
  }

  const onCart = useCallback((cart: Cart) => dispatch({ type: "cart_loaded", cart }), []);
  const onOrder = useCallback((order: Order) => dispatch({ type: "order_updated", order }), []);

  const group = useGroupOrder(onCart, state.order?.id ?? null);

  const sidebar = (
    <Sidebar
      conversations={conversations}
      activeId={state.conversationId}
      disabled={state.streaming}
      onNew={startNew}
      onOpen={open}
      onDelete={remove}
    />
  );
  const side = (
    <div className="space-y-3 p-3">
      <CartPanel cart={state.cart} disabled={state.streaming} onChange={onCart} />
      <GroupShare group={group} canShare={Boolean(state.cart?.item_count)} />
      {state.order && <OrderCard order={state.order} onChange={onOrder} />}
      <SuggestionsPanel disabled={state.streaming} onCart={onCart} />
    </div>
  );

  return (
    <div className="flex h-full flex-col">
      <AppHeader>
        <button
          type="button"
          onClick={() => setPanel(panel === "chats" ? "none" : "chats")}
          aria-expanded={panel === "chats"}
          className="rounded border border-stone-300 px-2 py-1 text-sm md:hidden"
        >
          Chats
        </button>
      </AppHeader>
      <div className="flex min-h-0 flex-1">
        <aside className="hidden w-64 shrink-0 border-r border-stone-200 bg-white md:block">{sidebar}</aside>

        <main className="flex min-w-0 flex-1 flex-col">
          <div className="relative flex min-h-0 flex-1 flex-col">
          <div ref={scroller} onScroll={onScroll} className="flex-1 overflow-y-auto px-3 py-4 md:px-6">
            <div ref={content}>
            {state.messages.length === 0 ? (
              <div className="mx-auto mt-10 max-w-lg text-center">
                <h1 className="text-2xl font-semibold">What would you like to eat?</h1>
                <p className="mt-2 text-stone-700">Genie follows your diet, allergies and budget from your profile.</p>
                <div className="mt-6 flex flex-wrap justify-center gap-2">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => send(s)}
                      className="rounded-full border border-orange-300 bg-white px-3 py-1.5 text-sm hover:bg-orange-50"
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <MessageList messages={state.messages} />
            )}
            {state.preview && (
              <div className="mt-4 max-w-md">
                <PreviewCard
                  preview={state.preview}
                  stale={state.previewStale}
                  busy={state.streaming}
                  onYes={send}
                  onCancel={() => dispatch({ type: "dismiss_preview" })}
                />
              </div>
            )}
            </div>
          </div>
          {hasNew && (
            <button
              type="button"
              onClick={jumpToBottom}
              className="absolute bottom-3 left-1/2 -translate-x-1/2 rounded-full border border-orange-300 bg-white px-3 py-1.5 text-sm shadow hover:bg-orange-50"
            >
              New messages ↓
            </button>
          )}
          </div>
          <div className="border-t border-stone-200 bg-white p-3">
            <Composer streaming={state.streaming} onSend={send} onStop={() => abort.current?.abort()} />
            <div className="mt-2 flex items-center justify-between text-xs text-stone-600">
              <span>{state.model ? `Answered by ${state.model}` : " "}</span>
              {voice.supported && (
                <button
                  type="button"
                  onClick={voice.toggle}
                  aria-pressed={voice.on}
                  className="ml-auto mr-2 rounded border border-stone-300 px-2 py-1 text-sm text-stone-800 aria-pressed:border-orange-700 aria-pressed:text-orange-800"
                >
                  Spoken replies: {voice.on ? "on" : "off"}
                </button>
              )}
              <button
                type="button"
                onClick={() => setPanel(panel === "cart" ? "none" : "cart")}
                aria-expanded={panel === "cart"}
                className="rounded border border-stone-300 px-2 py-1 text-sm text-stone-800 lg:hidden"
              >
                Cart{state.cart?.item_count ? ` (${state.cart.item_count})` : ""}
              </button>
            </div>
          </div>
        </main>

        <aside className="hidden w-80 shrink-0 overflow-y-auto border-l border-stone-200 bg-stone-50 lg:block">{side}</aside>
      </div>

      {panel !== "none" && (
        <div className="fixed inset-0 z-20 flex" role="dialog" aria-modal="true" aria-label={panel === "chats" ? "Chats" : "Cart"}>
          <button type="button" aria-label="Close" className="flex-1 bg-black/40" onClick={() => setPanel("none")} />
          <div className={`absolute inset-y-0 w-80 max-w-[85%] overflow-y-auto bg-white shadow-xl ${panel === "chats" ? "left-0" : "right-0"}`}>
            <div className="flex justify-end p-2">
              <button type="button" onClick={() => setPanel("none")} className="rounded border border-stone-300 px-2 py-1 text-sm">
                Close
              </button>
            </div>
            {panel === "chats" ? sidebar : side}
          </div>
        </div>
      )}
    </div>
  );
}
