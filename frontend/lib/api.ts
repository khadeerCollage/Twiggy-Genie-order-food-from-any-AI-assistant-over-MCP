import type { GenieEvent } from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code: string | null = null,
  ) {
    super(message);
  }
}

async function send(path: string, method: string, body?: unknown): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach Twiggy. Check your internet connection and try again.");
  }
  // The login ended while the page was open. Reloading shows the welcome screen.
  if (response.status === 401 && path !== "/profile" && path !== "/auth/login") window.location.reload();
  if (!response.ok) {
    // Our backend always explains itself in `detail`. A proxy error page doesn't.
    const { detail = null, code = null } = await response.json().catch(() => ({}));
    throw new ApiError(response.status, detail ?? "Twiggy isn't answering. Try again in a minute.", code);
  }
  return response;
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await send(path, method, body);
  return response.status === 204 ? (undefined as T) : response.json();
}

/** Send a message to Genie and get each event as it arrives. */
export async function* askGenie(message: string): AsyncGenerator<GenieEvent> {
  const response = await send("/chat", "POST", { message });
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let waiting = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    waiting += value;
    // Events end with an empty line. The last piece may be half an event, so it waits.
    const events = waiting.split("\n\n");
    waiting = events.pop()!;
    for (const event of events) {
      if (event.startsWith("data: ")) yield JSON.parse(event.slice(6));
    }
  }
}

// Some refusals are worded for AI assistants, so people get their own version.
const FOR_PEOPLE: Record<string, string> = {
  OTHER_RESTAURANT: "One order can come from only one restaurant. Finish or empty your slip first.",
  CART_CHANGED: "Your order changed since you reviewed it. Review it again.",
  CONFIRMATION_EXPIRED: "That took more than 10 minutes. Review your order again.",
};

export function errorText(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong. Reload the page and try again.";
  return FOR_PEOPLE[error.code ?? ""] ?? error.message.replace(" Offer something else.", "");
}

export const rupees = (amount: number) => `₹${amount.toLocaleString("en-IN")}`;
