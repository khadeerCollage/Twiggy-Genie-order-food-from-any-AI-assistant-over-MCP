"use client";

import { useEffect, useRef, useState } from "react";
import { rupees } from "@/lib/api";
import type { Message, Step } from "@/lib/use-genie";
import { VegMark } from "./veg-mark";

const EXAMPLES = [
  "Something spicy under 300 that arrives in 30 minutes",
  "Masala dosa for two",
  "A light lunch, no dairy",
  "Bhai, kuch meetha khilao",
];

const TOOL_LABELS: Record<string, string> = {
  search_restaurants: "Searched restaurants",
  get_menu: "Read a menu",
  add_to_cart: "Changed the cart",
  view_cart: "Checked the cart",
  preview_order: "Prepared the order",
  place_order: "Placed the order",
  track_order: "Checked the delivery",
  cancel_order: "Cancelled the order",
};

export function Chat({
  messages,
  busy,
  loaded,
  waitingForYes,
  onSend,
  onStartOver,
}: {
  messages: Message[];
  busy: boolean;
  loaded: boolean;
  waitingForYes: boolean;
  onSend: (text: string) => void;
  onStartOver: () => void;
}) {
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const last = messages[messages.length - 1];

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, waitingForYes, busy]);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy || !draft.trim()) return;
    onSend(draft);
    setDraft("");
  }

  return (
    <section aria-label="Chat with Genie" className="flex min-h-0 flex-1 flex-col">
      <div role="log" aria-live="polite" aria-busy={busy} className="min-h-0 flex-1 space-y-5 overflow-y-auto py-2 pr-2">
        {loaded && messages.length === 0 && <EmptyChat onPick={onSend} />}
        {messages.length > 0 && (
          <button className="link" disabled={busy} onClick={onStartOver}>
            Start a new chat
          </button>
        )}
        {messages.map((message) => (
          <ChatMessage
            key={message.id}
            message={message}
            working={busy && message === last}
            answerable={!busy && message === last}
            onSend={onSend}
          />
        ))}
        {waitingForYes && !busy && (
          <div className="flex flex-wrap gap-3">
            <button className="button" onClick={() => onSend("yes")}>
              Yes, order it
            </button>
            <button className="button-quiet" onClick={() => input.current?.focus()}>
              Change something
            </button>
          </div>
        )}
        <div ref={end} />
      </div>

      <form onSubmit={submit} className="flex gap-2 pt-2 pb-4">
        <label htmlFor="message" className="sr-only">
          Message to Genie
        </label>
        <input
          id="message"
          ref={input}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          maxLength={1000}
          autoComplete="off"
          placeholder={waitingForYes ? "Say yes, or what to change" : "What do you feel like eating?"}
          className="field min-w-0 flex-1"
        />
        <button className="button" disabled={busy || !draft.trim()}>
          Send
        </button>
      </form>
    </section>
  );
}

function EmptyChat({ onPick }: { onPick: (text: string) => void }) {
  return (
    <div className="max-w-lg pt-4">
      <h1 className="text-4xl leading-tight font-extrabold text-balance [font-stretch:85%]">What do you feel like eating?</h1>
      <p className="mt-2">Name a dish, a taste, a price or a time. English, Hinglish, Hindi and Telugu all work.</p>
      <ul className="mt-4 space-y-2">
        {EXAMPLES.map((example) => (
          <li key={example}>
            <button className="link text-left" onClick={() => onPick(example)}>
              {example}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ChatMessage({
  message,
  working,
  answerable,
  onSend,
}: {
  message: Message;
  working: boolean;
  answerable: boolean;
  onSend: (text: string) => void;
}) {
  if (message.from === "user") {
    return (
      <p className="ml-auto w-fit max-w-[85%] rounded-lg bg-turmeric px-4 py-2 break-words whitespace-pre-wrap">{message.text}</p>
    );
  }
  if (message.from === "update") {
    return <p className="w-fit rounded-md bg-slip-pink px-3 py-1.5 font-semibold">{message.text}</p>;
  }
  return (
    <div className="max-w-[60ch] space-y-3">
      {message.steps.length > 0 && <Trace steps={message.steps} />}
      {message.text && <p className="break-words whitespace-pre-wrap">{message.text}</p>}
      {working && !message.text && <p className="text-soft">Genie is working on it…</p>}
      {answerable && message.options.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {message.options.map((option) => (
            <button key={option} className="button-quiet" onClick={() => onSend(option)}>
              {option}
            </button>
          ))}
        </div>
      )}
      {answerable && message.dishes.length > 0 && (
        <ul className="space-y-2">
          {message.dishes.map((dish) => (
            <li key={dish.dish_id} className="flex items-center gap-3 rounded-md bg-white px-3 py-2">
              <VegMark type={dish.veg_type} />
              <span className="flex-1">
                <span className="font-semibold">{dish.name}</span>, {rupees(dish.price)}
                <span className="block text-soft">
                  {dish.restaurant_name}, {dish.eta_minutes} min
                </span>
              </span>
              <button className="button-quiet" onClick={() => onSend(`Get me the ${dish.name} from ${dish.restaurant_name}`)}>
                Choose
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** What Genie did, in plain words, with the real tool call one click away. */
function Trace({ steps }: { steps: Step[] }) {
  return (
    <ol aria-label="What Genie did" className="space-y-1 border-l-4 border-steel-dark pl-3 text-base text-soft">
      {steps.map((step) => (
        <li key={step.id}>
          <details>
            <summary>
              <span className="font-semibold text-ink">{TOOL_LABELS[step.name] ?? step.name}</span>
              {step.ok === undefined ? "…" : step.ok ? "" : ", refused"}
            </summary>
            <code className="block text-sm break-words">
              {step.name}({JSON.stringify(step.arguments)})
            </code>
          </details>
          {step.summary && <p className={step.ok ? "" : "text-chilli"}>{step.summary}</p>}
        </li>
      ))}
    </ol>
  );
}
