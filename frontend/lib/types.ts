// The same shapes as backend/app/schemas.py.

export type Profile = {
  email: string | null;
  name: string;
  address: string;
  city: string;
  diet: string;
  allergens: string[];
  budget: number | null;
};

export type CartItem = {
  dish_id: string;
  name: string;
  price: number;
  quantity: number;
  line_total: number;
  problem: string | null;
  person: string | null; // a friend's name, in a group order
  person_id: string | null;
};

export type Cart = {
  restaurant_name: string | null;
  items: CartItem[];
  item_count: number;
  total: number;
  eta_minutes: number | null;
  diet: string;
  allergens_kept_out: string[];
  warnings: string[];
};

export type Order = {
  order_id: number;
  status: "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED";
  restaurant_name: string;
  items: { dish_id: string; name: string; price: number; quantity: number }[];
  total: number;
  deliver_to: string;
  placed_at: string;
  eta_minutes: number;
  can_cancel: boolean;
};

export type Dish = {
  dish_id: string;
  name: string;
  price: number;
  veg_type: string;
  spice_level: number;
  eta_minutes: number;
  restaurant_name: string;
};

export type PlaceResult = {
  order_placed: boolean;
  order: Order | null;
  confirmation_id: string | null;
  reasons: string[];
};

export type Preview = { confirmation_id: string; cart: Cart; deliver_to: string; reasons: string[] };

// What Genie streams while it works. See backend/app/agent/genie.py.
export type GenieEvent =
  | { type: "text"; text: string }
  | { type: "tool_call"; id: number; name: string; arguments: Record<string, unknown> }
  | { type: "tool_result"; id: number; ok: boolean; summary: string }
  | { type: "cart"; cart: Cart }
  | { type: "options"; options: string[] }
  | { type: "alternatives"; dishes: Dish[] }
  | { type: "preview" }
  | { type: "confirm_again" }
  | { type: "order"; order: Order }
  | { type: "error"; message: string }
  | { type: "done"; outcome: string };

export type Suggestion = Dish & { times_ordered: number };
export type Suggestions = { meal: string; usual: Suggestion[]; popular: Suggestion[] };

export type Friend = { person_id: string; name: string; diet: string; allergens: string[] };
export type MenuDish = Dish & { allowed: boolean; blocked_reason: string | null };
export type GroupMenu = {
  host_name: string;
  restaurant: { name: string; cuisine: string };
  dishes: MenuDish[];
  mine: Record<string, number>;
  warnings: string[];
};
