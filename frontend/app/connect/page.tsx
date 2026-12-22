"use client";

import { useState, useSyncExternalStore } from "react";
import { api, errorText } from "@/lib/api";

// This site's own address. The server doesn't know it while building the page.
const useOrigin = () =>
  useSyncExternalStore(
    () => () => undefined,
    () => window.location.origin,
    () => "",
  );

export default function ConnectPage() {
  const address = `${useOrigin()}/mcp`;
  const [token, setToken] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  async function createToken() {
    setProblem(null);
    setCreating(true);
    try {
      setToken((await api<{ token: string }>("/mcp-token", "POST")).token);
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setCreating(false);
    }
  }

  const config = { mcpServers: { twiggy: { url: address, headers: { Authorization: `Bearer ${token ?? "YOUR_TOKEN"}` } } } };

  return (
    <div className="h-full max-w-2xl space-y-8 overflow-y-auto py-4 pr-2 pb-12">
      <div>
        <h1 className="text-3xl font-extrabold">Order from your own AI assistant</h1>
        <p className="mt-2">
          Any assistant that supports MCP with a bearer token, such as Cursor, can order for you. It gets your diet, allergies and address from your profile, and
          the same safety rules apply.
        </p>
      </div>
      <section>
        <h2 className="text-xl font-bold">MCP address</h2>
        <Copyable text={address} />
      </section>
      <section>
        <h2 className="text-xl font-bold">Your token</h2>
        <p>Anyone with this token can order as you, so keep it private. A new one replaces the old one.</p>
        {token ? (
          <Copyable text={token} />
        ) : (
          <button className="button mt-3" disabled={creating} onClick={createToken}>
            Create token
          </button>
        )}
        {token && <p className="mt-2 font-semibold">Copy it now. It won&apos;t be shown again.</p>}
        {problem && (
          <p role="alert" className="mt-2 font-semibold text-chilli">
            {problem}
          </p>
        )}
      </section>
      <section>
        <h2 className="text-xl font-bold">Settings for Cursor</h2>
        <p>Put this in .cursor/mcp.json. Other assistants ask for the same address and token.</p>
        <Copyable text={JSON.stringify(config, null, 2)} />
      </section>
    </div>
  );
}

function Copyable({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="mt-3 flex items-start gap-3 rounded-md bg-white p-3">
      <code className="min-w-0 flex-1 text-base break-all whitespace-pre-wrap">{text}</code>
      <button className="button-quiet" onClick={copy}>
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}
