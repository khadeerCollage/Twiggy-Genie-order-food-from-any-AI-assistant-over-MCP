"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { OrderSlip } from "@/components/order-slip";
import { api, errorText } from "@/lib/api";
import type { Order } from "@/lib/types";

export default function OrdersPage() {
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    api<Order[]>("/orders").then(setOrders, (error) => setProblem(errorText(error)));
  }, []);

  const replace = (changed: Order) =>
    setOrders((all) => all!.map((order) => (order.order_id === changed.order_id ? changed : order)));

  return (
    <div className="h-full overflow-y-auto py-4 pb-12">
      <h1 className="text-3xl font-extrabold">Your orders</h1>
      {problem && (
        <p role="alert" className="mt-4 font-semibold text-chilli">
          {problem}
        </p>
      )}
      {!orders && !problem && <p className="mt-4">Loading your orders…</p>}
      {orders?.length === 0 && (
        <p className="mt-4">
          You haven&apos;t ordered yet.{" "}
          <Link href="/" className="link">
            Ask Genie for a dish
          </Link>
          .
        </p>
      )}
      <div className="mt-5 grid items-start gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {orders?.map((order) => (
          <OrderSlip key={order.order_id} order={order} onChange={replace} />
        ))}
      </div>
    </div>
  );
}
