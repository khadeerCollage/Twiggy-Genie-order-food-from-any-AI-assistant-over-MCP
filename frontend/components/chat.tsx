"use client";

import { useEffect, useRef, useState } from "react";
import type { Cart } from "@/lib/types";
import type { Message, Step } from "@/lib/use-genie";
import { LANGUAGES, useListening, useSpeaking } from "@/lib/use-voice";
import { DishList } from "./dish-list";
import { Suggestions } from "./suggestions";

const MAX_LENGTH = 1000; // the server's limit for one message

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
  problem,
  onSend,
  onStartOver,
  onCart,
}: {
  messages: Message[];
  busy: boolean;
  loaded: boolean;
  waitingForYes: boolean;
  problem: string | null;
  onSend: (text: string) => void;
  onStartOver: () => void;
  onCart: (cart: Cart) => void;
}) {
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);
  // Delivery updates don't count: they must not hide the choices Genie just offered.
  const last = messages.findLast((message) => message.from !== "update");

  const [language, setLanguage] = useState(LANGUAGES[0].code);
  const [readAloud, setReadAloud] = useState(false);
  const beforeSpeech = useRef(""); // what was typed before speaking, so speech adds to it
  // Speech can run past the box's limit, which the server would refuse.
  const listening = useListening((text) => setDraft(`${beforeSpeech.current} ${text}`.trim().slice(0, MAX_LENGTH)));
  const { supported: canSpeak, speak, silence } = useSpeaking();
  const wasBusy = useRef(false);

  // Read a reply once, when it is complete.
  useEffect(() => {
    if (wasBusy.current && !busy && readAloud && last?.from === "genie") speak(last.text);
    wasBusy.current = busy;
  }, [busy, readAloud, last, speak]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, waitingForYes, busy]);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy || !loaded || !draft.trim()) return;
    say(draft);
    setDraft("");
  }

  /** Send, and keep the keyboard focus in the box: the button that was pressed disappears. */
  function say(text: string) {
    listening.cancel();
    silence();
    onSend(text);
    input.current?.focus({ preventScroll: true });
  }

  function speakOrStop() {
    if (listening.listening) return listening.stop();
    silence(); // or the microphone hears Genie
    beforeSpeech.current = draft;
    listening.start(language);
  }

  return (
    <section aria-label="Chat with Genie" className="flex min-h-0 flex-1 flex-col">
      <div role="log" aria-live="polite" aria-busy={busy} className="min-h-0 flex-1 space-y-5 overflow-y-auto py-2 pr-2">
        {loaded && messages.length === 0 && <Suggestions onPick={say} onCart={onCart} />}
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
            onSend={say}
          />
        ))}
        {waitingForYes && !busy && (
          <div className="flex flex-wrap gap-3">
            <button className="button" onClick={() => say("yes")}>
              Yes, order it
            </button>
            <button className="button-quiet" onClick={() => input.current?.focus()}>
              Change something
            </button>
          </div>
        )}
        <div ref={end} />
      </div>

      <form onSubmit={submit} className="flex gap-2 pt-2 pb-2">
        <label htmlFor="message" className="sr-only">
          Message to Genie
        </label>
        <input
          id="message"
          ref={input}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          maxLength={MAX_LENGTH}
          autoComplete="off"
          placeholder={waitingForYes ? "Say yes, or what to change" : "What do you feel like eating?"}
          className="field min-w-0 flex-1"
        />
        {listening.supported && (
          <button
            type="button"
            className={listening.listening ? "button" : "button-quiet"}
            aria-pressed={listening.listening}
            onClick={speakOrStop}
          >
            {listening.listening ? "Stop" : "Speak"}
          </button>
        )}
        <button className="button" disabled={busy || !loaded || !draft.trim()}>
          Send
        </button>
      </form>
      <div className="flex min-h-9 flex-wrap items-center gap-x-5 gap-y-1 pb-3 text-soft">
        {listening.supported && (
          <label className="flex items-center gap-2">
            Speak in
            <select
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
              disabled={listening.listening}
              className="rounded border border-soft bg-white px-1 py-0.5 text-ink"
            >
              {LANGUAGES.map((option) => (
                <option key={option.code} value={option.code}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        )}
        {canSpeak && (
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={readAloud}
              onChange={(event) => {
                setReadAloud(event.target.checked);
                if (!event.target.checked) silence();
              }}
            />
            Read replies aloud
          </label>
        )}
        <span role="status" className="text-chilli">
          {listening.problem ?? problem}
        </span>
      </div>
    </section>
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
      {message.text && <p className="break-words whitespace-pre-wrap">{plainText(message.text)}</p>}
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
        <DishList
          dishes={message.dishes}
          button="Choose"
          onChoose={(dish) => onSend(`Get me the ${dish.name} from ${dish.restaurant_name}`)}
        />
      )}
    </div>
  );
}

/** AI models like Markdown stars. We show plain text, so they would only be noise. */
const plainText = (text: string) => text.replace(/^(\s*)\*\s+/gm, "$1- ").replaceAll("**", "");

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
