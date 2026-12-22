"use client";

// Phase 0 only: runs the live-link checks from a real browser.
// Delete together with backend/app/routers/probe.py.
import { useState } from "react";

type Result = { name: string; ok: boolean; detail: string };

async function checkCookie(): Promise<Result> {
  await fetch("/api/probe/cookie", { method: "POST" });
  const echo = await (await fetch("/api/probe/echo")).json();
  return { name: "Login cookie", ok: echo.cookie_arrived, detail: echo.cookie_arrived ? "arrived" : "lost" };
}

async function checkMcp(): Promise<Result> {
  const response = await fetch("/mcp", { method: "POST", body: "{}" });
  return { name: "/mcp without a token", ok: response.status === 401, detail: `status ${response.status}` };
}

// If something on the way holds the stream back, every event arrives at the end together.
async function checkStream(): Promise<Result> {
  const start = performance.now();
  const response = await fetch("/api/probe/stream?seconds=5");
  const reader = response.body!.getReader();
  const arrivals: number[] = [];
  while (!(await reader.read()).done) arrivals.push(performance.now() - start);
  const spread = arrivals.length ? arrivals[arrivals.length - 1] - arrivals[0] : 0;
  return {
    name: "Streaming",
    ok: arrivals.length >= 4 && spread > 3000,
    detail: `${arrivals.length} pieces over ${(spread / 1000).toFixed(1)} s`,
  };
}

export function ConnectionCheck() {
  const [results, setResults] = useState<Result[]>([]);
  const [running, setRunning] = useState(false);

  async function run() {
    setRunning(true);
    setResults([]);
    for (const [name, check] of [
      ["Login cookie", checkCookie],
      ["/mcp without a token", checkMcp],
      ["Streaming", checkStream],
    ] as const) {
      const result = await check().catch((error) => ({ name, ok: false, detail: String(error) }));
      setResults((previous) => [...previous, result]);
    }
    setRunning(false);
  }

  return (
    <section className="mt-6">
      <button onClick={run} disabled={running} className="rounded bg-orange-700 px-4 py-2 text-white disabled:opacity-50">
        {running ? "Checking…" : "Run checks"}
      </button>
      <ul className="mt-4 space-y-1">
        {results.map((result) => (
          <li key={result.name}>
            {result.ok ? "Pass" : "Fail"}: {result.name} ({result.detail})
          </li>
        ))}
      </ul>
    </section>
  );
}
