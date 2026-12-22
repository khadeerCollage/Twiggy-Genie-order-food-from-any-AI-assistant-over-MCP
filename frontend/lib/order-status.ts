import type { Order } from "./types";

export const STAGES: { status: Order["status"]; label: string; news: string }[] = [
  { status: "PLACED", label: "Placed", news: "is placed" },
  { status: "ACCEPTED", label: "Accepted", news: "was accepted by the restaurant" },
  { status: "PREPARING", label: "Cooking", news: "is being cooked" },
  { status: "OUT_FOR_DELIVERY", label: "On the way", news: "is on the way" },
  { status: "DELIVERED", label: "Delivered", news: "was delivered. Enjoy your meal!" },
];

export const isFinished = (order: Order) => order.status === "DELIVERED" || order.status === "CANCELLED";

export const statusLabel = (order: Order) =>
  STAGES.find((stage) => stage.status === order.status)?.label ?? "Cancelled";

export const statusNews = (order: Order) =>
  `Order ${order.order_id} ${STAGES.find((stage) => stage.status === order.status)?.news ?? "was cancelled"}`;
