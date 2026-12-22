"use client";

import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { api, ApiError, askGenie, errorText, quickApi } from "./api";
import type { Cart, Dish, GenieEvent, Order } from "./types";

export type Step = { id: number; name: string; arguments: Record<string, unknown>; ok?: boolean; summary?: string };

export type Message = {
  id: number;
  from: "user" | "genie" | "update"; // "update" is a delivery status
  text: string;
  steps: Step[];
  options: string[];
  dishes: Dish[];
};

type SavedChat = { messages: { role: string; content: string }[]; waiting_for_yes: boolean; answering: boolean };

type Listeners = { onCart: (cart: Cart) => void; onOrder: (order: Order) => void; onTurnEnd: () => void };

/** The conversation with Genie: what was said, and sending the next message. */
export function useGenie({ onCart, onOrder, onTurnEnd }: Listeners) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [waitingForYes, setWaitingForYes] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const nextId = useRef(1);

  const add = useCallback((from: Message["from"], text: string) => {
    const id = nextId.current++;
    setMessages((all) => [...all, { id, from, text, steps: [], options: [], dishes: [] }]);
    return id;
  }, []);

  const turnEnded = useEffectEvent(onTurnEnd);

  // The conversation is kept on the server, so a reload brings it back. If the
  // user left while Genie was answering, we look again until the reply is there.
  useEffect(() => {
    let cancelled = false;
    let wasAnswering = false;
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const chat = await api<SavedChat>("/chat");
        if (cancelled) return;
        setMessages([]);
        chat.messages.forEach((message) => add(message.role === "user" ? "user" : "genie", message.content));
        if (chat.answering) add("genie", "");
        setBusy(chat.answering);
        setWaitingForYes(chat.waiting_for_yes);
        if (chat.answering) timer = setTimeout(load, 2000);
        else if (wasAnswering) turnEnded(); // the reply may have changed the cart
        wasAnswering = chat.answering;
      } catch {
        // An empty chat still works.
        if (!cancelled) setBusy(false);
      }
      if (!cancelled) setLoaded(true);
    }
    load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
      setMessages([]);
    };
  }, [add]);

  async function send(text: string) {
    if (busy || !text.trim()) return;
    setBusy(true);
    setProblem(null);
    setWaitingForYes(false);
    add("user", text.trim());
    const id = add("genie", "");
    const change = (edit: (message: Message) => Message) =>
      setMessages((all) => all.map((message) => (message.id === id ? edit(message) : message)));

    function handle(event: GenieEvent) {
      switch (event.type) {
        case "text":
          return change((m) => ({ ...m, text: m.text + event.text }));
        case "tool_call":
          return change((m) => ({ ...m, steps: [...m.steps, event] }));
        case "tool_result":
          return change((m) => ({ ...m, steps: m.steps.map((s) => (s.id === event.id ? { ...s, ...event, name: s.name } : s)) }));
        case "options":
          return change((m) => ({ ...m, options: event.options }));
        case "alternatives":
          return change((m) => ({ ...m, dishes: event.dishes }));
        case "cart":
          return onCart(event.cart);
        case "preview":
        case "confirm_again":
          return setWaitingForYes(true);
        case "order":
          return onOrder(event.order);
        case "error":
          return change((m) => ({ ...m, text: `${m.text}\n\n${event.message}`.trim() }));
      }
    }

    /** The server always finishes and saves a reply. If the connection died, we fetch it from there. */
    async function fetchReply(): Promise<boolean> {
      const giveUp = Date.now() + 90_000;
      while (Date.now() < giveUp) {
        try {
          const chat = await quickApi<SavedChat>("/chat");
          if (!chat.answering) {
            const [asked, reply] = chat.messages.slice(-2);
            if (asked?.content !== text.trim() || reply?.role !== "assistant") return false;
            change((m) => ({ ...m, text: reply.content }));
            setWaitingForYes(chat.waiting_for_yes);
            return true;
          }
        } catch {
          // Still no connection. Try again.
        }
        await new Promise((resolve) => setTimeout(resolve, 1500));
      }
      return false;
    }

    let finished = false;
    try {
      for await (const event of askGenie(text.trim())) {
        handle(event);
        finished = event.type === "done" || event.type === "error";
      }
      if (!finished) throw new Error("cut off");
    } catch (error) {
      // Once the reply is complete, a connection error no longer matters.
      const refused = error instanceof ApiError && error.status > 0; // 0: no answer at all, so it may have arrived
      const reason = error instanceof ApiError ? errorText(error) : CUT_OFF;
      if (!finished && (refused || !(await fetchReply()))) change((m) => ({ ...m, text: `${m.text}\n\n${reason}`.trim() }));
    }
    setBusy(false);
    onTurnEnd();
  }

  async function startOver() {
    try {
      await api("/chat", "DELETE");
      setMessages([]);
      setWaitingForYes(false);
      setProblem(null);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  const announce = useCallback((text: string) => void add("update", text), [add]);

  return { messages, busy, loaded, problem, waitingForYes, send, startOver, announce };
}

const CUT_OFF = "The connection dropped before Genie finished. Your order slip shows what was saved. Reload to see the reply.";
