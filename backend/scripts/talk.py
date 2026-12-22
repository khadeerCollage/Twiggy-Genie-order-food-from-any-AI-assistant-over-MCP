"""Talk to Genie in the terminal.

    python -m scripts.talk                          a running server on this PC
    python -m scripts.talk --url https://...        the live site
    python -m scripts.talk --say "dosa" --say yes   send these and stop
"""

import argparse
import json

import httpx2


def show(event: dict) -> None:
    kind = event["type"]
    if kind == "text":
        print(event["text"], end="", flush=True)
    elif kind == "tool_call":
        print(f"\n  [{event['name']} {json.dumps(event['arguments'], ensure_ascii=False)}]")
    elif kind == "tool_result":
        print(f"  [{'ok' if event['ok'] else 'refused'}: {event['summary']}]")
    elif kind == "alternatives":
        for dish in event["dishes"]:
            print(f"\n  - {dish['name']}, ₹{dish['price']}, {dish['restaurant_name']}", end="")
    elif kind == "error":
        print("\nERROR:", event["message"])
    elif kind == "done":
        tokens = f"{event['input_tokens']} in, {event['output_tokens']} out"
        print(f"\n  ({event['outcome']}, {event['seconds']} s, {event['model_calls']} model calls, {tokens}, {event['models']})")


def main() -> None:
    options = argparse.ArgumentParser()
    options.add_argument("--url", default="http://127.0.0.1:8000")
    options.add_argument("--diet", default="veg")
    options.add_argument("--allergens", default="")
    options.add_argument("--city", default="Bengaluru")
    options.add_argument("--budget", type=int)
    options.add_argument("--say", action="append")
    args = options.parse_args()

    with httpx2.Client(base_url=args.url, timeout=120) as http:
        profile = {"diet": args.diet, "allergens": args.allergens, "city": args.city, "budget": args.budget}
        reply = http.post("/api/eval/token", json=profile)
        reply.raise_for_status()
        http.headers["Authorization"] = f"Bearer {reply.json()['token']}"

        messages = iter(args.say) if args.say else iter(lambda: input("\nYou: "), "")
        for message in messages:
            if args.say:
                print(f"\nYou: {message}")
            print("Genie: ", end="")
            with http.stream("POST", "/api/chat", json={"message": message}) as response:
                if response.status_code != 200:
                    print("ERROR", response.status_code, response.read().decode())
                    continue
                for line in response.iter_lines():
                    if line.startswith("data: "):
                        show(json.loads(line.removeprefix("data: ")))


if __name__ == "__main__":
    main()
