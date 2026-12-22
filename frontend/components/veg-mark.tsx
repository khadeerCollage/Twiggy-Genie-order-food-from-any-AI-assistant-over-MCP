// The marks printed on every food packet in India: a green dot for vegetarian,
// a red triangle for non-vegetarian. Egg has a yellow one here.
const MARKS = {
  veg: { color: "#0b7a3b", label: "Vegetarian" },
  jain: { color: "#0b7a3b", label: "Jain" },
  egg: { color: "#b87800", label: "Contains egg" },
  eggetarian: { color: "#b87800", label: "Eats egg" },
  nonveg: { color: "#a3231b", label: "Non-vegetarian" },
};

/** `silent`: the words are already next to it, so a screen reader shouldn't say them twice. */
export function VegMark({ type, silent = false }: { type: string; silent?: boolean }) {
  const { color, label } = MARKS[type as keyof typeof MARKS] ?? MARKS.nonveg;
  return (
    <svg
      viewBox="0 0 16 16"
      {...(silent ? { "aria-hidden": true } : { role: "img", "aria-label": label })}
      className="inline-block size-4 shrink-0"
    >
      <rect x="1" y="1" width="14" height="14" fill="white" stroke={color} strokeWidth="1.75" />
      {type === "nonveg" ? <path d="M8 4 L12 11.5 H4 Z" fill={color} /> : <circle cx="8" cy="8" r="3.5" fill={color} />}
    </svg>
  );
}
