"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, askGenie, errorText } from "./api";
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

type Listeners = { onCart: (cart: Cart) => void; onOrder: (order: Order) => void; onTurnEnd: () => void };

/** The conversation with Genie: what was said, and sending the next message. */
export function useGenie({ onCart, onOrder, onTurnEnd }: Listeners) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [waitingForYes, setWaitingForYes] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const nextId = useRef(1);

  const add = useCallback((from: Message["from"], text: string) => {
    const id = nextId.current++;
    setMessages((all) => [...all, { id, from, text, steps: [], options: [], dishes: [] }]);
    return id;
  }, []);

  // The conversation is kept on the server, so a reload brings it back.
  useEffect(() => {
    let cancelled = false;
    api<{ messages: { role: string; content: string }[]; waiting_for_yes: boolean }>("/chat")
      .then((chat) => {
        if (cancelled) return;
        chat.messages.forEach((message) => add(message.role === "user" ? "user" : "genie", message.content));
        setWaitingForYes(chat.waiting_for_yes);
      })
      .catch(() => undefined) // an empty chat still works
      .finally(() => !cancelled && setLoaded(true));
    return () => {
      cancelled = true;
      setMessages([]);
    };
  }, [add]);

  async function send(text: string) {
    if (busy || !text.trim()) return;
    setBusy(true);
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

    let finished = false;
    try {
      for await (const event of askGenie(text.trim())) {
        handle(event);
        finished = event.type === "done" || event.type === "error";
      }
      if (!finished) throw new Error("cut off");
    } catch (error) {
      const reason = finished || (error instanceof Error && error.message !== "cut off") ? errorText(error) : CUT_OFF;
      change((m) => ({ ...m, text: `${m.text}\n\n${reason}`.trim() }));
    }
    setBusy(false);
    onTurnEnd();
  }

  async function startOver() {
    await api("/chat", "DELETE");
    setMessages([]);
    setWaitingForYes(false);
  }

  const announce = useCallback((text: string) => void add("update", text), [add]);

  return { messages, busy, loaded, waitingForYes, send, startOver, announce };
}

const CUT_OFF = "The connection dropped before Genie finished. Your order slip shows what was saved. Reload to see the reply.";
