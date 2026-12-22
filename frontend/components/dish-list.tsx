import { rupees } from "@/lib/api";
import type { Dish } from "@/lib/types";
import { VegMark } from "./veg-mark";

export function DishList<T extends Dish>({
  dishes,
  button,
  disabled = false,
  onChoose,
}: {
  dishes: T[];
  button: string;
  disabled?: boolean;
  onChoose: (dish: T) => void;
}) {
  return (
    <ul className="space-y-2">
      {dishes.map((dish) => (
        <li key={dish.dish_id} className="flex items-center gap-3 rounded-md bg-white px-3 py-2">
          <VegMark type={dish.veg_type} />
          <span className="flex-1">
            <span className="font-semibold">{dish.name}</span>, {rupees(dish.price)}
            <span className="block text-soft">
              {dish.restaurant_name}, {dish.eta_minutes} min
            </span>
          </span>
          <button className="button-quiet" disabled={disabled} aria-label={`${button}: ${dish.name}`} onClick={() => onChoose(dish)}>
            {button}
          </button>
        </li>
      ))}
    </ul>
  );
}
