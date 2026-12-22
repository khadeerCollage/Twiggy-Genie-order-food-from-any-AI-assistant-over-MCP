"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { Cart, Suggestion, Suggestions as SuggestionsData } from "@/lib/types";
import { DishList } from "./dish-list";

const EXAMPLES = ["Something spicy under 300 that arrives in 30 minutes", "Masala dosa for two", "Bhai, kuch meetha khilao"];

const DIETS: Record<string, string> = { veg: "vegetarian", jain: "Jain", eggetarian: "vegetarian and egg", nonveg: "all" };

const HEADINGS: Record<string, string> = {
  breakfast: "What's for breakfast?",
  lunch: "What's for lunch?",
  "evening snacks": "Time for a snack?",
  dinner: "What's for dinner?",
  "late night": "Hungry this late?",
};

/** The first thing in an empty chat: their usual, then what suits the time of day. */
export function Suggestions({ onPick, onCart }: { onPick: (text: string) => void; onCart: (cart: Cart) => void }) {
  const [data, setData] = useState<SuggestionsData | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const { profile } = useSession();

  useEffect(() => {
    // Only a nicety, so if it fails the examples below are enough.
    api<SuggestionsData>("/suggestions").then(setData, () => undefined);
  }, []);

  // We know the exact dish, so this needs no AI. The same safety rules run on the server.
  async function add(dish: Suggestion) {
    setProblem(null);
    setAdding(true); // or a double click adds two
    try {
      onCart(await api<Cart>("/cart/items", "POST", { dish_id: dish.dish_id }));
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setAdding(false);
    }
  }

  return (
    <div className="max-w-lg space-y-6 pt-4">
      <div>
        <h1 className="text-4xl leading-tight font-extrabold text-balance [font-stretch:85%]">
          {(data && HEADINGS[data.meal]) ?? "What do you feel like eating?"}
        </h1>
        <p className="mt-2">Name a dish, a taste, a price or a time. English, Hinglish, Hindi and Telugu all work.</p>
        {profile && (
          <p className="mt-2 text-soft">
            Showing {DIETS[profile.diet]} dishes in {profile.city}
            {profile.allergens.length > 0 && ` without ${profile.allergens.join(", ").replaceAll("_", " ")}`}.{" "}
            <Link href="/profile" className="link">
              Change
            </Link>
          </p>
        )}
      </div>
      {data && data.usual.length > 0 && (
        <section>
          <h2 className="mb-2 text-xl font-bold">Your usual</h2>
          <DishList dishes={data.usual} button="Add again" disabled={adding} onChoose={add} />
        </section>
      )}
      {data && data.popular.length > 0 && (
        <section>
          <h2 className="mb-2 text-xl font-bold">Highly rated for {data.meal === "late night" ? "a late bite" : data.meal}</h2>
          <DishList dishes={data.popular} button="Add" disabled={adding} onChoose={add} />
        </section>
      )}
      {problem && (
        <p role="alert" className="font-semibold text-chilli">
          {problem}
        </p>
      )}
      <section>
        <h2 className="mb-2 text-xl font-bold">Or say something like</h2>
        <ul className="space-y-2">
          {EXAMPLES.map((example) => (
            <li key={example}>
              <button className="link text-left" onClick={() => onPick(example)}>
                {example}
              </button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
