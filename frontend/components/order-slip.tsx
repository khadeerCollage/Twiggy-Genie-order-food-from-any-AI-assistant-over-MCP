"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { api, errorText, rupees } from "@/lib/api";
import { isFinished, STAGES, statusLabel } from "@/lib/order-status";
import type { Order } from "@/lib/types";

/** The pink copy: a placed order, followed live. */
export function OrderSlip({ order, onChange }: { order: Order; onChange: (order: Order) => void }) {
  const [problem, setProblem] = useState<string | null>(null);
  const update = useEffectEvent(onChange);
  const id = order.order_id;
  const finished = isFinished(order);

  useEffect(() => {
    if (finished) return;
    // The browser reconnects by itself if the stream drops.
    const events = new EventSource(`/api/orders/${id}/events`);
    events.onmessage = (event) => update(JSON.parse(event.data));
    return () => events.close();
  }, [id, finished]);

  async function cancel() {
    setProblem(null);
    try {
      onChange(await api<Order>(`/orders/${id}/cancel`, "POST"));
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  const reached = STAGES.findIndex((stage) => stage.status === order.status);
  return (
    <section aria-label={`Order ${id}`} className="slip bg-slip-pink">
      <h2 className="flex justify-between gap-3 text-xl font-extrabold">
        <span>Order {id}</span>
        <span>{statusLabel(order)}</span>
      </h2>
      <p>{order.restaurant_name}</p>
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
      {order.can_cancel && (
        <button className="button-quiet mt-4" onClick={cancel}>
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
