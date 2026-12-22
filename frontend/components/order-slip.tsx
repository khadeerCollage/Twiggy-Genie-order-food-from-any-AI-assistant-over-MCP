"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { api, errorText, rupees } from "@/lib/api";
import { isFinished, STAGES, statusLabel } from "@/lib/order-status";
import type { Order } from "@/lib/types";

/** The pink copy: a placed order, followed live. */
export function OrderSlip({ order, onChange }: { order: Order; onChange: (order: Order) => void }) {
  const [problem, setProblem] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const update = useEffectEvent(onChange);
  const id = order.order_id;
  const finished = isFinished(order);

  useEffect(() => {
    if (finished) return;
    let events: EventSource | undefined;
    let retry: ReturnType<typeof setTimeout>;
    function follow() {
      events?.close();
      events = new EventSource(`/api/orders/${id}/events`);
      events.onmessage = (event) => {
        stillHere();
        update(JSON.parse(event.data));
      };
      events.addEventListener("still_here", stillHere);
      stillHere();
      // The browser reconnects by itself after a dropped stream, but gives up
      // for good after an error page, for example while the server restarts.
      events.onerror = () => {
        if (events?.readyState !== EventSource.CLOSED) return;
        clearTimeout(retry);
        retry = setTimeout(follow, 10_000);
      };
    }
    // The server writes every 5 seconds. A long silence means the line is dead, so start a new one.
    function stillHere() {
      clearTimeout(retry);
      retry = setTimeout(follow, 20_000);
    }
    follow();
    return () => {
      clearTimeout(retry);
      events?.close();
    };
  }, [id, finished]);

  async function cancel() {
    setProblem(null);
    setCancelling(true);
    try {
      onChange(await api<Order>(`/orders/${id}/cancel`, "POST"));
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setCancelling(false);
    }
  }

  const reached = STAGES.findIndex((stage) => stage.status === order.status);
  return (
    <section aria-label={`Order ${id}`} className="slip bg-slip-pink">
      <h2 className="flex justify-between gap-3 text-xl font-extrabold">
        <span>Order {id}</span>
        <span>{statusLabel(order)}</span>
      </h2>
      <p>
        {order.restaurant_name}, {new Date(order.placed_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}
      </p>
      <ul className="mt-2">
        {order.items.map((item) => (
          <li key={item.dish_id}>
            {item.quantity} x {item.name}
          </li>
        ))}
      </ul>
      <p className="mt-2 font-semibold">
        {rupees(order.total)}, to {order.deliver_to}
      </p>
      {order.status !== "CANCELLED" && (
        <ol className="mt-4 flex gap-1.5">
          {STAGES.map((stage, index) => (
            <li key={stage.status} aria-current={index === reached ? "step" : undefined} className="flex-1 text-sm leading-tight">
              <span className={`mb-1 block h-2 rounded-full ${index <= reached ? "bg-leaf" : "bg-ink/20"}`} />
              <span className={index === reached ? "font-bold" : ""}>{stage.label}</span>
            </li>
          ))}
        </ol>
      )}
      {!finished && <p className="mt-2 text-sm">This is a demo, so the whole delivery takes only 5 minutes.</p>}
      {order.can_cancel && (
        <button className="button-quiet mt-4" disabled={cancelling} onClick={cancel}>
          Cancel order
        </button>
      )}
      {problem && (
        <p role="alert" className="mt-2 font-semibold text-chilli">
          {problem}
        </p>
      )}
    </section>
  );
}
