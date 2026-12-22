"use client";

import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { Profile } from "@/lib/types";
import { ProfileForm } from "./profile-form";

type Screen = "start" | "login" | "signup";

/** What a visitor sees first: one real order, told by its three slips. */
export function Welcome({ problem }: { problem: string | null }) {
  const [screen, setScreen] = useState<Screen>("start");
  return (
    <main className="mx-auto grid min-h-dvh max-w-5xl content-center gap-10 px-5 py-10 md:grid-cols-[1.1fr_1fr] md:gap-16">
      <section>
        <p className="text-xl font-extrabold [font-stretch:115%]">Twiggy Genie</p>
        {screen === "start" && <Start problem={problem} go={setScreen} />}
        {screen === "login" && <LogIn go={setScreen} />}
        {screen === "signup" && <SignUp go={setScreen} />}
      </section>
      <SampleOrder />
    </main>
  );
}

function Start({ problem, go }: { problem: string | null; go: (screen: Screen) => void }) {
  const { setProfile } = useSession();
  const [failed, setFailed] = useState<string | null>(problem);
  const [opening, setOpening] = useState(false);

  async function openAsGuest() {
    setOpening(true);
    try {
      setProfile(await api<Profile>("/auth/guest", "POST"));
    } catch (error) {
      setFailed(errorText(error));
      setOpening(false);
    }
  }

  return (
    <>
      <h1 className="mt-6 text-5xl leading-[1.02] font-extrabold text-balance [font-stretch:85%] md:text-6xl">
        Tell Genie what you feel like eating. It fills the order, you say yes.
      </h1>
      <p className="mt-5 max-w-prose text-lg">
        Genie knows your diet and allergies, finds a dish that fits, and never orders until you confirm.
      </p>
      <div className="mt-7 flex flex-wrap gap-3">
        <button className="button text-lg" onClick={openAsGuest} disabled={opening}>
          {opening ? "Opening…" : "Try it as a guest"}
        </button>
        <button className="button-quiet" onClick={() => go("signup")}>
          Create an account
        </button>
        <button className="link px-2" onClick={() => go("login")}>
          Log in
        </button>
      </div>
      {failed && (
        <p role="alert" className="mt-4 font-semibold text-chilli">
          {failed}
        </p>
      )}
    </>
  );
}

function LogIn({ go }: { go: (screen: Screen) => void }) {
  const { setProfile } = useSession();
  const [failed, setFailed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setFailed(null);
    try {
      const body = { email: form.get("email"), password: form.get("password") };
      setProfile(await api<Profile>("/auth/login", "POST", body));
    } catch (error) {
      setFailed(errorText(error));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="mt-6 max-w-sm space-y-4">
      <h1 className="text-3xl font-extrabold">Log in</h1>
      <EmailAndPassword passwordHint="current-password" />
      {failed && (
        <p role="alert" className="font-semibold text-chilli">
          {failed}
        </p>
      )}
      <div className="flex items-center gap-4">
        <button className="button" disabled={busy}>
          {busy ? "Logging in…" : "Log in"}
        </button>
        <button type="button" className="link" onClick={() => go("start")}>
          Back
        </button>
      </div>
    </form>
  );
}

function SignUp({ go }: { go: (screen: Screen) => void }) {
  const { setProfile } = useSession();
  return (
    <div className="mt-6">
      <div className="mb-5 flex items-baseline justify-between">
        <h1 className="text-3xl font-extrabold">Create an account</h1>
        <button className="link" onClick={() => go("start")}>
          Back
        </button>
      </div>
      <ProfileForm
        button="Create account"
        onSave={async (fields, form) => {
          const body = { ...fields, email: form.get("email"), password: form.get("password") };
          setProfile(await api<Profile>("/auth/signup", "POST", body));
        }}
      >
        <EmailAndPassword passwordHint="new-password" />
      </ProfileForm>
    </div>
  );
}

function EmailAndPassword({ passwordHint }: { passwordHint: "current-password" | "new-password" }) {
  const isNew = passwordHint === "new-password";
  return (
    <>
      <label className="block">
        <span className="font-semibold">Email</span>
        <input name="email" type="email" required autoComplete="email" className="field mt-1" />
      </label>
      <label className="block">
        <span className="font-semibold">Password</span>
        <input
          name="password"
          type="password"
          required
          minLength={isNew ? 8 : undefined}
          maxLength={128}
          autoComplete={passwordHint}
          className="field mt-1"
        />
        {isNew && <span className="text-soft">At least 8 characters.</span>}
      </label>
    </>
  );
}

function SampleOrder() {
  return (
    <aside aria-label="How an order works" className="hidden self-center md:block">
      <p className="ml-auto w-fit max-w-[85%] rounded-lg bg-turmeric px-4 py-2">Masala dosa for two, no peanuts</p>
      <div className="mt-5 space-y-[-0.5rem]">
        <div className="slip w-[88%] bg-slip-white">
          <p className="font-bold">Genie fills the slip</p>
          <p>2 x Masala Dosa, ₹544</p>
        </div>
        <div className="slip relative ml-[6%] w-[88%] bg-slip-yellow">
          <p className="font-bold">Yellow: it needs your yes</p>
          <p>Nothing is ordered until you confirm.</p>
        </div>
        <div className="slip relative ml-[12%] w-[88%] bg-slip-pink">
          <p className="font-bold">Pink: the kitchen has it</p>
          <p>Follow it to your door.</p>
        </div>
      </div>
    </aside>
  );
}
