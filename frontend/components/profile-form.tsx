"use client";

import { useState } from "react";
import { errorText } from "@/lib/api";
import type { Profile } from "@/lib/types";
import { VegMark } from "./veg-mark";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS = [
  { value: "veg", label: "Vegetarian" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Vegetarian + egg" },
  { value: "nonveg", label: "Everything" },
];
// The allergens our menus label. Anything else goes in the free text box.
const ALLERGENS = [
  { value: "peanut", label: "Peanuts" },
  { value: "tree_nut", label: "Tree nuts" },
  { value: "dairy", label: "Dairy" },
  { value: "gluten", label: "Gluten" },
  { value: "egg", label: "Egg" },
  { value: "soy", label: "Soy" },
  { value: "shellfish", label: "Shellfish" },
];
const LABELLED = ALLERGENS.map((allergen) => allergen.value);

export type ProfileFields = Omit<Profile, "email">;

/** Used for signing up (with email and password on top) and for editing. */
export function ProfileForm({
  start,
  button,
  onSave,
  children,
}: {
  start?: Profile;
  button: string;
  onSave: (fields: ProfileFields, form: FormData) => Promise<void>;
  children?: React.ReactNode;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    setSaving(true);
    setProblem(null);
    try {
      const fields = {
        name: text("name"),
        address: text("address"),
        city: text("city"),
        ...readFood(form),
        budget: text("budget") ? Number(text("budget")) : null,
      };
      await onSave(fields, form);
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      {children}
      <label className="block">
        <span className="font-semibold">Name</span>
        <input name="name" required maxLength={80} defaultValue={start?.name} autoComplete="name" className="field mt-1" />
      </label>
      <div className="grid gap-5 sm:grid-cols-[2fr_1fr]">
        <label className="block">
          <span className="font-semibold">Delivery address</span>
          <input
            name="address"
            required
            maxLength={300}
            defaultValue={start?.address}
            autoComplete="street-address"
            className="field mt-1"
          />
        </label>
        <label className="block">
          <span className="font-semibold">City</span>
          <select name="city" defaultValue={start?.city} className="field mt-1">
            {CITIES.map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
      </div>
      <FoodFields start={start} />
      <label className="block max-w-xs">
        <span className="font-semibold">Usual budget for one order, in ₹</span>
        <input name="budget" type="number" min={1} max={100000} defaultValue={start?.budget ?? ""} className="field mt-1" />
        <span className="text-soft">Optional. Genie asks twice before going over it.</span>
      </label>
      {problem && (
        <p role="alert" className="font-semibold text-chilli">
          {problem}
        </p>
      )}
      <button className="button" disabled={saving}>
        {saving ? "Saving…" : button}
      </button>
    </form>
  );
}

/** Diet and allergies. Friends in a group order fill in the same fields. */
export function FoodFields({ start }: { start?: { diet: string; allergens: string[] } }) {
  return (
    <>
      <fieldset>
        <legend className="font-semibold">What do you eat?</legend>
        <div className="mt-1 flex flex-wrap gap-x-5 gap-y-2">
          {DIETS.map((diet) => (
            <label key={diet.value} className="flex items-center gap-2">
              <input type="radio" name="diet" value={diet.value} defaultChecked={(start?.diet ?? "veg") === diet.value} />
              <VegMark type={diet.value} silent />
              {diet.label}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="font-semibold">Allergies</legend>
        <p className="text-soft">Genie will never add a dish that contains these.</p>
        <div className="mt-1 flex flex-wrap gap-x-5 gap-y-2">
          {ALLERGENS.map((allergen) => (
            <label key={allergen.value} className="flex items-center gap-2">
              <input
                type="checkbox"
                name="allergens"
                value={allergen.value}
                defaultChecked={start?.allergens.includes(allergen.value)}
              />
              {allergen.label}
            </label>
          ))}
        </div>
        <label className="mt-3 block">
          Other allergies, with commas between them. Menus don&apos;t label these, so also check with the restaurant.
          <input
            name="other_allergens"
            placeholder="fish, sesame"
            defaultValue={start?.allergens.filter((allergen) => !LABELLED.includes(allergen)).join(", ")}
            className="field mt-1"
          />
        </label>
      </fieldset>
    </>
  );
}

export function readFood(form: FormData): { diet: string; allergens: string[] } {
  const others = String(form.get("other_allergens") ?? "").split(",");
  const allergens = [...form.getAll("allergens").map(String), ...others].map((word) => word.trim()).filter(Boolean);
  return { diet: String(form.get("diet")), allergens };
}
