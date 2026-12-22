"use client";

import { useState } from "react";
import { ProfileForm } from "@/components/profile-form";
import { api, errorText } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { Profile } from "@/lib/types";

export default function ProfilePage() {
  const { profile, setProfile } = useSession();
  const [saved, setSaved] = useState(false);

  const [problem, setProblem] = useState<string | null>(null);

  async function logOut() {
    const warning = "This guest account has no login, so its orders can't be opened again. Leave it?";
    if (!profile?.email && !window.confirm(warning)) return;
    try {
      await api("/auth/logout", "POST");
      setProfile(null);
    } catch (error) {
      setProblem(errorText(error)); // still logged in, so don't pretend otherwise
    }
  }

  return (
    <div className="h-full max-w-2xl overflow-y-auto py-4 pr-2 pb-12">
      <div className="mb-6 flex items-baseline justify-between">
        <h1 className="text-3xl font-extrabold">Your profile</h1>
        <button className="link" onClick={logOut}>
          {profile?.email ? "Log out" : "Leave guest account"}
        </button>
      </div>
      {problem && (
        <p role="alert" className="mb-4 font-semibold text-chilli">
          {problem}
        </p>
      )}
      <ProfileForm
        key={JSON.stringify(profile)} // after saving, show what was really stored
        start={profile!}
        button="Save profile"
        onSave={async (fields) => {
          setSaved(false);
          setProfile(await api<Profile>("/profile", "PUT", fields));
          setSaved(true);
        }}
      />
      <p role="status" className="mt-3 font-semibold text-leaf">
        {saved && "Profile saved."}
      </p>
    </div>
  );
}
