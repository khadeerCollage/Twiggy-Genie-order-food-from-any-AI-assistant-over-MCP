"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { FoodFields, readFood } from "@/components/profile-form";
import { VegMark } from "@/components/veg-mark";
import { api, errorText, rupees } from "@/lib/api";
import type { Friend, GroupMenu } from "@/lib/types";

/** What a friend sees after opening the shared link. */
export default function GroupPage() {
  const { code } = useParams<{ code: string }>();
  const [friend, setFriend] = useState<Friend | null>(null);
  const [menu, setMenu] = useState<GroupMenu | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<GroupMenu>): Promise<boolean> {
    setBusy(true);
    setProblem(null);
    try {
      setMenu(await action());
      return true;
    } catch (error) {
      setProblem(errorText(error));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function enter(me: Friend) {
    if (await run(() => api<GroupMenu>(`/group/${code}/menu`, "POST", me))) {
      setFriend(me);
      localStorage.setItem(friendKey(code), JSON.stringify(me));
    }
  }

  function join(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    enter({ person_id: myId(code), name: String(form.get("name")), ...readFood(form) });
  }

  // A reload opens the menu again without the form, and coming back to the tab
  // shows the latest: the host may have removed a dish or placed the order.
  useEffect(() => {
    const me = rememberedFriend(code);
    const reopen = () => {
      if (me && document.visibilityState === "visible") enter(me);
    };
    reopen();
    document.addEventListener("visibilitychange", reopen);
    return () => document.removeEventListener("visibilitychange", reopen);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per link
  }, [code]);

  const choose = (dish_id: string, quantity: number) =>
    run(() => api<GroupMenu>(`/group/${code}/items`, "PUT", { friend, dish_id, quantity }));

  const alert = problem && (
    <p role="alert" className="font-semibold text-chilli">
      {problem}
    </p>
  );

  if (!friend || !menu) {
    return (
      <form onSubmit={join} className="mx-auto max-w-xl space-y-5 px-5 py-10">
        <h1 className="text-4xl leading-tight font-extrabold [font-stretch:85%]">Add your dishes to a friend&apos;s order</h1>
        <p>Your diet and allergies are checked for your dishes only. Your friend confirms and pays for the order.</p>
        <label className="block">
          <span className="font-semibold">Your name</span>
          <input name="name" required maxLength={30} autoComplete="given-name" className="field mt-1" />
        </label>
        <FoodFields />
        {alert}
        <button className="button" disabled={busy}>
          {busy ? "Opening…" : "See the menu"}
        </button>
      </form>
    );
  }

  const mine = menu.dishes.filter((dish) => menu.mine[dish.dish_id]);
  const total = mine.reduce((sum, dish) => sum + dish.price * menu.mine[dish.dish_id], 0);
  return (
    <div className="mx-auto max-w-xl px-5 pt-8 pb-28">
      <h1 className="text-3xl font-extrabold">{menu.restaurant.name}</h1>
      <p>You are adding to {menu.host_name}&apos;s order. They see your choices at once.</p>
      {menu.warnings.map((warning) => (
        <p key={warning} className="mt-3 font-semibold">
          {warning}
        </p>
      ))}
      <ul className="mt-5 space-y-2">
        {menu.dishes.map((dish) => (
          <li key={dish.dish_id} className={`flex items-center gap-3 rounded-md px-3 py-2 ${dish.allowed ? "bg-white" : ""}`}>
            <VegMark type={dish.veg_type} />
            <span className="flex-1">
              <span className="font-semibold">{dish.name}</span>, {rupees(dish.price)}
              <span className="block text-soft">{dish.blocked_reason ?? `Spice ${dish.spice_level} of 5`}</span>
            </span>
            {dish.allowed && (
              <Amount
                name={dish.name}
                value={menu.mine[dish.dish_id] ?? 0}
                disabled={busy}
                onChange={(quantity) => choose(dish.dish_id, quantity)}
              />
            )}
          </li>
        ))}
      </ul>
      <div role="status" className="fixed inset-x-0 bottom-0 bg-slip-yellow px-5 py-3">
        <div className="mx-auto max-w-xl">
          {alert ??
            (mine.length > 0 ? (
              <p className="font-semibold">
                Your dishes: {mine.map((dish) => `${menu.mine[dish.dish_id]} x ${dish.name}`).join(", ")}. {rupees(total)}
              </p>
            ) : (
              <p>Nothing chosen yet.</p>
            ))}
        </div>
      </div>
    </div>
  );
}

function Amount(props: { name: string; value: number; disabled: boolean; onChange: (quantity: number) => void }) {
  if (props.value === 0) {
    return (
      <button className="button-quiet" aria-label={`Add ${props.name}`} disabled={props.disabled} onClick={() => props.onChange(1)}>
        Add
      </button>
    );
  }
  const step = "grid size-8 place-items-center rounded-md border-[1.5px] border-ink/60 text-lg leading-none disabled:opacity-40";
  return (
    <span className="flex items-center gap-2">
      <button className={step} aria-label={`One less ${props.name}`} disabled={props.disabled} onClick={() => props.onChange(props.value - 1)}>
        −
      </button>
      <span className="min-w-5 text-center tabular-nums">{props.value}</span>
      <button
        className={step}
        aria-label={`One more ${props.name}`}
        disabled={props.disabled || props.value >= 10}
        onClick={() => props.onChange(props.value + 1)}
      >
        +
      </button>
    </span>
  );
}

const friendKey = (code: string) => `twiggy-group-friend-${code}`;

/** What this friend entered last time on this link, if it is still readable. */
function rememberedFriend(code: string): Friend | null {
  try {
    const me = JSON.parse(localStorage.getItem(friendKey(code)) ?? "null");
    const valid = me && typeof me.name === "string" && typeof me.diet === "string" && Array.isArray(me.allergens);
    return valid ? { ...me, person_id: myId(code) } : null;
  } catch {
    return null;
  }
}

/** A random name tag for this browser and this order, so a reload keeps your dishes yours. */
function myId(code: string): string {
  const key = `twiggy-group-${code}`;
  const id = localStorage.getItem(key) ?? crypto.randomUUID();
  localStorage.setItem(key, id);
  return id;
}
