"use client";

import { useState } from "react";
import { api, errorText, rupees } from "@/lib/api";
import type { Cart, Order, PlaceResult, Preview } from "@/lib/types";
import { GroupLink } from "./group-link";

type Reviewed = { id: string; cart: string; address: string; reasons: string[]; again: boolean };

const DIET_NAMES: Record<string, string> = { veg: "vegetarian", jain: "Jain", eggetarian: "vegetarian and egg", nonveg: "all" };

/** The order slip. White while choosing, yellow when it needs a yes. */
export function CartSlip({
  cart,
  profileAllergens,
  profileDiet,
  waitingForYes,
  genieBusy,
  onCart,
  onOrder,
  onYes,
  onOutOfDate,
}: {
  cart: Cart;
  profileAllergens: string[];
  profileDiet: string;
  waitingForYes: boolean;
  genieBusy: boolean;
  onCart: (cart: Cart) => void;
  onOrder: (order: Order) => void;
  onYes: () => void;
  onOutOfDate: () => void; // something failed, so the slip may not match the server
}) {
  // The order can also be placed without Genie, so it still works if the AI is down.
  const [reviewed, setPending] = useState<Reviewed | null>(null);
  // A review counts only for exactly the cart it was made for. Genie, or another
  // device, may have changed the cart since.
  const pending = reviewed && reviewed.cart === JSON.stringify(cart) ? reviewed : null;
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const disabled = busy || genieBusy;
  // Missing for a minute after an update, because the website goes live before the server.
  const fromChat = (cart.allergens_kept_out ?? []).filter((allergen) => !profileAllergens.includes(allergen));

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(errorText(error));
      setPending(null);
      onOutOfDate();
    } finally {
      setBusy(false);
    }
  }

  const setQuantity = (dish_id: string, quantity: number) =>
    run(async () => {
      setPending(null); // the server cancels the old confirmation too
      onCart(await api<Cart>("/cart/items", "POST", { dish_id, quantity, mode: "set" }));
    });

  const removeFriendItem = (person_id: string, dish_id: string) =>
    run(async () => {
      await api(`/cart/friends/${person_id}/${dish_id}`, "DELETE");
      onOutOfDate();
    });

  const forgetChatRules = () => run(async () => onCart(await api<Cart>("/cart/rules", "DELETE")));

  const review = () =>
    run(async () => {
      const preview = await api<Preview>("/orders/preview", "POST", {});
      onCart(preview.cart); // show exactly what will be ordered, even if this page was old
      setPending({
        id: preview.confirmation_id,
        cart: JSON.stringify(preview.cart),
        address: preview.deliver_to,
        reasons: preview.reasons,
        again: false,
      });
    });

  const place = () =>
    run(async () => {
      const result = await api<PlaceResult>("/orders", "POST", { confirmation_id: pending!.id });
      if (result.order) {
        setPending(null);
        onOrder(result.order);
      } else {
        setPending({ ...pending!, id: result.confirmation_id!, reasons: result.reasons, again: true });
      }
    });

  const yellow = cart.items.length > 0 && (pending !== null || waitingForYes);
  return (
    <section aria-label="Your order slip" className={`slip ${yellow ? "bg-slip-yellow" : "bg-slip-white"}`}>
      <h2 className="text-xl font-extrabold">{cart.restaurant_name ?? "Your order slip"}</h2>
      {cart.items.length === 0 ? (
        <p className="mt-1 text-soft">Nothing on it yet. Ask Genie for a dish.</p>
      ) : (
        <>
          <ul className="mt-3 space-y-3">
            {cart.items.map((item) => (
              <li key={`${item.person_id} ${item.dish_id}`}>
                <div className="flex justify-between gap-3">
                  <span className="font-semibold">
                    {item.name}
                    {item.person && <span className="block font-normal">for {item.person}</span>}
                  </span>
                  <span className="tabular-nums">{rupees(item.line_total)}</span>
                </div>
                <div className="mt-1 flex items-center gap-2">
                  {item.person_id ? (
                    // Friends choose their own amount. The host can only take it off.
                    <>
                      <span>{item.quantity} x</span>
                      <button
                        className="button-quiet"
                        aria-label={`Remove ${item.name} for ${item.person}`}
                        disabled={disabled}
                        onClick={() => removeFriendItem(item.person_id!, item.dish_id)}
                      >
                        Remove
                      </button>
                    </>
                  ) : item.problem ? (
                    // The food rules refuse any amount of it, so removing is the only choice.
                    <button className="button-quiet" disabled={disabled} onClick={() => setQuantity(item.dish_id, 0)}>
                      Remove
                    </button>
                  ) : (
                    <>
                      <QuantityButton
                        label={item.quantity === 1 ? `Remove ${item.name}` : `One less ${item.name}`}
                        sign="−"
                        disabled={disabled}
                        onClick={() => setQuantity(item.dish_id, item.quantity - 1)}
                      />
                      <span className="min-w-6 text-center tabular-nums">{item.quantity}</span>
                      <QuantityButton
                        label={`One more ${item.name}`}
                        sign="+"
                        disabled={disabled || item.quantity >= 50}
                        onClick={() => setQuantity(item.dish_id, item.quantity + 1)}
                      />
                    </>
                  )}
                </div>
                {item.problem && <p className="mt-1 font-semibold text-chilli">{item.problem}</p>}
              </li>
            ))}
          </ul>
          <div className="mt-4 flex justify-between border-t-2 border-dashed border-ink/40 pt-2 text-xl font-extrabold">
            <span>Total</span>
            <span className="tabular-nums">{rupees(cart.total)}</span>
          </div>
          <p className="text-soft">
            About {cart.eta_minutes} minutes{pending ? `, to ${pending.address}` : ""}
          </p>
          {pending?.reasons.map((reason) => (
            <p key={reason} className="mt-2 font-semibold">
              {reason}
            </p>
          ))}
          <div className="mt-4">
            {pending ? (
              <button className="button w-full" disabled={disabled} onClick={place}>
                {pending.again ? "Yes, I'm sure. Place order" : "Place order"}
              </button>
            ) : waitingForYes ? (
              <button className="button w-full" disabled={disabled} onClick={onYes}>
                Yes, order it
              </button>
            ) : (
              <button className="button w-full" disabled={disabled} onClick={review}>
                Review order
              </button>
            )}
          </div>
        </>
      )}
      <GroupLink canStart={cart.items.length > 0} onChange={onOutOfDate} />
      {cart.warnings.map((warning) => (
        <p key={warning} className="mt-3">
          {warning}
        </p>
      ))}
      {(fromChat.length > 0 || cart.diet !== profileDiet) && (
        <p className="mt-3">
          Because of what you said in chat:{" "}
          {[cart.diet !== profileDiet && `only ${DIET_NAMES[cart.diet]} dishes`, ...fromChat.map((a) => `no ${a.replaceAll("_", " ")}`)]
            .filter(Boolean)
            .join(", ")}
          .{" "}
          <button className="link" disabled={disabled} onClick={forgetChatRules}>
            Go back to my profile
          </button>
        </p>
      )}
      {problem && (
        <p role="alert" className="mt-3 font-semibold text-chilli">
          {problem}
        </p>
      )}
    </section>
  );
}

function QuantityButton(props: { label: string; sign: string; disabled: boolean; onClick: () => void }) {
  return (
    <button
      aria-label={props.label}
      disabled={props.disabled}
      onClick={props.onClick}
      className="grid size-8 place-items-center rounded-md border-[1.5px] border-ink/60 text-lg leading-none hover:bg-ink/10 disabled:opacity-40"
    >
      {props.sign}
    </button>
  );
}
