"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CartSlip } from "@/components/cart-slip";
import { Chat } from "@/components/chat";
import { OrderSlip } from "@/components/order-slip";
import { api, rupees } from "@/lib/api";
import { isFinished, statusLabel, statusNews } from "@/lib/order-status";
import { useSession } from "@/lib/session";
import type { Cart, Order } from "@/lib/types";
import { useGenie } from "@/lib/use-genie";

/** Chat on the left, the order slip on the right. On a phone the slip folds away above the chat. */
export default function ChatPage() {
  const { profile } = useSession();
  const [cart, setCart] = useState<Cart | null>(null);
  const [order, setOrder] = useState<Order | null>(null);
  const [slipOpen, setSlipOpen] = useState(false);
  const lastStatus = useRef<string | null>(null); // so each delivery status is announced once

  const showOrder = useCallback((latest: Order | null) => {
    lastStatus.current = latest && `${latest.order_id} ${latest.status}`;
    setOrder(latest);
  }, []);

  const refresh = useCallback(() => {
    api<Cart>("/cart").then(setCart, () => undefined);
    // Genie may have cancelled the order, so look at the latest one too. A finished
    // order stays only if it was already on the screen, not for ever after.
    api<Order[]>("/orders").then(
      ([latest]) => {
        const onScreen = latest && lastStatus.current?.startsWith(`${latest.order_id} `);
        if (latest && (onScreen || !isFinished(latest))) showOrder(latest);
      },
      () => undefined,
    );
  }, [showOrder]);

  useEffect(refresh, [refresh]);

  const genie = useGenie({ onCart: setCart, onOrder: showOrder, onTurnEnd: refresh });

  function orderChanged(changed: Order) {
    const status = `${changed.order_id} ${changed.status}`;
    if (status !== lastStatus.current) genie.announce(statusNews(changed));
    showOrder(changed);
  }

  function placedWithoutGenie(placed: Order) {
    genie.announce(statusNews(placed));
    showOrder(placed);
    refresh();
  }

  const summary = [
    cart && cart.item_count > 0 && `Order slip: ${cart.item_count} ${cart.item_count === 1 ? "item" : "items"}, ${rupees(cart.total)}`,
    order && `Order ${order.order_id}: ${statusLabel(order).toLowerCase()}`,
  ].filter(Boolean);

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 md:grid md:grid-cols-[minmax(0,1fr)_21rem] md:grid-rows-[minmax(0,1fr)] md:gap-8">
      <div className="md:hidden">
        <button
          aria-expanded={slipOpen}
          onClick={() => setSlipOpen(!slipOpen)}
          className={`w-full rounded-md px-3 py-2 text-left font-semibold ${genie.waitingForYes ? "bg-slip-yellow" : "bg-white"}`}
        >
          {summary.join(". ") || "Order slip: empty"}
          <span className="link float-right">{slipOpen ? "Hide" : "Show"}</span>
        </button>
      </div>
      <aside
        className={`${slipOpen ? "block" : "hidden"} max-h-[55dvh] space-y-4 overflow-y-auto pb-2 md:order-2 md:block md:max-h-none md:pt-2`}
      >
        {order && <OrderSlip key={order.order_id} order={order} onChange={orderChanged} />}
        {cart && (
          <CartSlip
            cart={cart}
            profileAllergens={profile!.allergens}
            waitingForYes={genie.waitingForYes}
            genieBusy={genie.busy}
            onCart={setCart}
            onOrder={placedWithoutGenie}
            onYes={() => genie.send("yes")}
          />
        )}
      </aside>
      <Chat
        messages={genie.messages}
        busy={genie.busy}
        loaded={genie.loaded}
        waitingForYes={genie.waitingForYes}
        onSend={genie.send}
        onStartOver={genie.startOver}
        onCart={(changed) => {
          setCart(changed);
          setSlipOpen(true); // on a phone the slip is folded away
        }}
      />
    </div>
  );
}
