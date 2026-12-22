"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { api, errorText } from "@/lib/api";

const LOOK_EVERY = 5000; // while friends are choosing, the slip follows along

/** Share a link, so friends can add their own dishes to this slip. */
export function GroupLink({ canStart, onChange }: { canStart: boolean; onChange: () => void }) {
  const [code, setCode] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const look = useEffectEvent(onChange);

  useEffect(() => {
    api<{ code: string | null }>("/group").then((group) => setCode(group.code), () => undefined);
  }, []);

  useEffect(() => {
    if (!code) return;
    const timer = setInterval(() => {
      if (document.visibilityState !== "visible") return;
      look();
      // Placing the order closes the link on the server.
      api<{ code: string | null }>("/group").then((group) => setCode(group.code), () => undefined);
    }, LOOK_EVERY);
    return () => clearInterval(timer);
  }, [code]);

  async function run(action: () => Promise<void>) {
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  const start = () => run(async () => setCode((await api<{ code: string }>("/group", "POST")).code));
  const stop = () =>
    run(async () => {
      await api("/group", "DELETE");
      setCode(null);
    });

  async function share(link: string) {
    // Phones open their share menu. Elsewhere we copy the link.
    if (navigator.share) {
      await navigator.share({ title: "Add your dishes to our order", url: link }).catch(() => undefined);
      return;
    }
    await navigator.clipboard.writeText(link);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  if (!code && !canStart) return null;
  const link = code ? `${window.location.origin}/group/${code}` : "";
  return (
    <div className="mt-4">
      {code ? (
        <>
          <p className="font-semibold">Friends can add their own dishes with this link:</p>
          <p className="break-all">{link}</p>
          <div className="mt-2 flex flex-wrap items-center gap-4">
            <button className="button-quiet" onClick={() => share(link)}>
              {copied ? "Copied" : "Share link"}
            </button>
            <button className="link" onClick={stop}>
              Close the link
            </button>
          </div>
        </>
      ) : (
        <button className="link" onClick={start}>
          Order together with friends
        </button>
      )}
      {problem && (
        <p role="alert" className="mt-2 font-semibold text-chilli">
          {problem}
        </p>
      )}
    </div>
  );
}
