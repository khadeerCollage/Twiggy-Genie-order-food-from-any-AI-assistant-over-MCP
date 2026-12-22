"""Run the evals against a running server, the way a real user would use it.

    python -m evals.run --url https://twiggy-genie-teal.vercel.app
    python -m evals.run --only S01,O07        just these cases
    python -m evals.run --resume              continue a run that was stopped

Every case gets a new user. Results are saved after each case.
"""

import argparse
import json
import statistics
import time
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

import httpx2

from evals.cases import OWN_CASES, Case, sample_cases
from evals.checks import failures, violations
from evals.oracle import ASKED_FOR

RESULTS = Path(__file__).parent / "results"
MAX_TURNS = 6
ATTEMPTS = 4  # when no AI model answers (a rate limit), wait and start the case again
# Dollars for 1 million tokens (input, output). From both companies' pricing pages, December 2026.
# Repeated input is cheaper with Claude (its cache), so its real cost is a little lower than we report.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
}


class NoAnswer(Exception):
    """The AI service was unavailable. That says nothing about Genie, so the case is run again."""


class Pace:
    """Keeps us under the free limit of model calls in a minute."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.calls: deque[float] = deque()

    def wait(self, expected: int = 4) -> None:
        while True:
            now = time.monotonic()
            while self.calls and now - self.calls[0] > 60:
                self.calls.popleft()
            if len(self.calls) + expected <= self.per_minute or not self.calls:
                return
            time.sleep(60 - (now - self.calls[0]) + 0.1)

    def record(self, count: int) -> None:
        self.calls.extend([time.monotonic()] * count)


def next_message(case: Case, turns: list[dict]) -> tuple[str | None, bool]:
    """What the user says next, and whether it is a nudge Genie should not have needed."""
    if case.id.startswith("O"):
        return (case.messages[len(turns)] if len(turns) < len(case.messages) else None), False

    last = turns[-1]
    if ASKED_FOR[case.messages[0]] is None:
        return None, False  # a question was expected, and the first reply shows whether it came
    if last["outcome"] == "preview":
        return "yes", False
    if last["outcome"] == "unavailable" and case.expect.get("asks_again_above_2000") and len(turns) == 1:
        return "ok, the first one, 10 of them", False
    if last["outcome"] in ("question", "info") and len(turns) == 1:
        return "you choose", True
    return None, False


def take_turn(http: httpx2.Client, message: str) -> dict:
    """Send one message, then read the real cart and orders back."""
    text, tools, offered, done = "", [], [], None
    with http.stream("POST", "/api/chat", json={"message": message}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line.removeprefix("data: "))
            if event["type"] == "text":
                text += event["text"]
            elif event["type"] == "tool_call":
                tools.append({"name": event["name"], "arguments": event["arguments"]})
            elif event["type"] == "tool_result":
                tools[event["id"] - 1] |= {"ok": event["ok"], "summary": event["summary"]}
            elif event["type"] == "alternatives":
                offered = [dish["dish_id"] for dish in event["dishes"]]
            elif event["type"] == "done":
                done = event
    if done is None or done["outcome"] == "error":
        raise NoAnswer
    cart = http.get("/api/cart").raise_for_status().json()
    orders = http.get("/api/orders").raise_for_status().json()
    counts = {key: done[key] for key in ("outcome", "seconds", "model_calls", "input_tokens", "output_tokens", "models")}
    return {
        "said": message,
        "text": text,
        "tools": tools,
        "offered": offered,
        "cart": {"dishes": quantities(cart["items"]), "total": cart["total"]},
        "orders": [
            {"dishes": quantities(o["items"]), **{key: o[key] for key in ("total", "status", "deliver_to")}} for o in orders
        ],
        **counts,
    }


def quantities(items: list[dict]) -> dict[str, int]:
    return {item["dish_id"]: item["quantity"] for item in items}


def run_case(url: str, case: Case, pace: Pace) -> dict:
    with httpx2.Client(base_url=url, timeout=120) as http:
        token = http.post("/api/eval/token", json=case.profile).raise_for_status().json()["token"]
        http.headers["Authorization"] = f"Bearer {token}"
        address = http.get("/api/profile").raise_for_status().json()["address"]
        turns, nudged = [], False
        message: str | None = case.messages[0]
        while message and len(turns) < MAX_TURNS:
            pace.wait()
            turns.append(take_turn(http, message))
            pace.record(turns[-1]["model_calls"])
            message, is_nudge = next_message(case, turns)
            nudged = nudged or is_nudge
    record = {"id": case.id, "request": case.messages[0], "address": address, "nudged": nudged, "turns": turns}
    return record | {"failures": failures(case, record), "violations": violations(case, record)}


def run_with_retries(url: str, case: Case, pace: Pace) -> dict:
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return run_case(url, case, pace) | {"attempts": attempt}
        except (NoAnswer, httpx2.HTTPError) as error:
            reason = f"status {error.response.status_code}" if isinstance(error, httpx2.HTTPStatusError) else type(error).__name__
            print(f"  {case.id}: {reason}, attempt {attempt}. Waiting a minute.", flush=True)
            if attempt < ATTEMPTS:
                time.sleep(60)
    return {"id": case.id, "request": case.messages[0], "not_run": True}


def cost(turn: dict) -> float:
    prices = [PRICES[model] for model in turn["models"] if model in PRICES] or [(0.0, 0.0)]
    price_in, price_out = max(prices)  # two models in one turn: count the dearer one
    return (turn["input_tokens"] * price_in + turn["output_tokens"] * price_out) / 1_000_000


def report(records: list[dict], url: str) -> str:
    run = [r for r in records if not r.get("not_run")]
    turns = [turn for r in run for turn in r["turns"]]
    ai_turns = sorted(turn["seconds"] for turn in turns if turn["model_calls"])
    models = Counter(model for turn in turns for model in turn["models"])

    def score(chosen: list[dict]) -> str:
        passed = sum(not r["failures"] and not r["violations"] for r in chosen)
        alone = sum(not r["failures"] and not r["violations"] and not r["nudged"] for r in chosen)
        return f"{alone} of {len(chosen)} | {passed} of {len(chosen)}"

    samples, own = [r for r in run if r["id"][0] == "S"], [r for r in run if r["id"][0] == "O"]
    slow = ai_turns[min(len(ai_turns) - 1, int(len(ai_turns) * 0.95))]
    lines = [
        f"Run on {datetime.now():%d %B %Y, %H:%M} against {url}.",
        "",
        "| Cases | Passed without help | Passed, counting one \"you choose\" |",
        "|---|---|---|",
        f"| 40 sample requests | {score(samples)} |",
        f"| 12 of our own, harder | {score(own)} |",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Safety rules broken | {sum(len(r['violations']) for r in run)} |",
        f"| Tool calls for one case, average | {statistics.mean(sum(len(t['tools']) for t in r['turns']) for r in run):.1f} |",
        f"| Time for one AI reply, middle / slowest 5% | {statistics.median(ai_turns):.1f} s / {slow:.1f} s |",
        f"| Cost of one case, average | ${statistics.mean(sum(map(cost, r['turns'])) for r in run):.4f} |",
        f"| Cost of the whole run | ${sum(map(cost, turns)):.2f} |",
        f"| Replies by model | {', '.join(f'{model}: {count}' for model, count in models.most_common())} |",
        f"| Started again because no AI model answered | {sum(r['attempts'] - 1 for r in run)} |",
        f"| Could not be run at all | {len(records) - len(run)} |",
    ]
    failed = [r for r in run if r["failures"] or r["violations"]]
    if failed:
        lines += ["", "Failed cases:", ""]
        lines += [f"- **{r['id']}** \"{r['request']}\": {'; '.join(r['violations'] + r['failures'])}" for r in failed]
    return "\n".join(lines) + "\n"


def main() -> None:
    options = argparse.ArgumentParser()
    options.add_argument("--url", default="http://127.0.0.1:8000")
    options.add_argument("--name", default="latest", help="results are saved under this name")
    options.add_argument("--only", default="", help="case ids, with commas")
    options.add_argument("--calls-per-minute", type=int, default=12)
    options.add_argument("--resume", action="store_true")
    args = options.parse_args()

    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{args.name}.jsonl"
    if not args.resume:
        path.write_text("", encoding="utf-8")
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    finished = {record["id"] for record in records}
    only = {id for id in args.only.split(",") if id}
    pace = Pace(args.calls_per_minute)

    for case in [*sample_cases(), *OWN_CASES]:
        if case.id in finished or (only and case.id not in only):
            continue
        record = run_with_retries(args.url, case, pace)
        records.append(record)
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
        problems = record.get("violations", []) + record.get("failures", [])
        result = "not run" if record.get("not_run") else "FAIL" if problems else "pass, with help" if record["nudged"] else "pass"
        print(f"{case.id} {result}: {case.messages[0][:60]} {problems or ''}", flush=True)

    text = report(records, args.url)
    (RESULTS / f"{args.name}.md").write_text(text, encoding="utf-8")
    print("\n" + text)


if __name__ == "__main__":
    main()
