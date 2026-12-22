"use client";

import { useState } from "react";
import { ProfileForm } from "@/components/profile-form";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { Profile } from "@/lib/types";

export default function ProfilePage() {
  const { profile, setProfile } = useSession();
  const [saved, setSaved] = useState(false);

  async function logOut() {
    await api("/auth/logout", "POST").catch(() => undefined);
    setProfile(null);
  }

  return (
    <div className="h-full max-w-2xl overflow-y-auto py-4 pr-2 pb-12">
      <div className="mb-6 flex items-baseline justify-between">
        <h1 className="text-3xl font-extrabold">Your profile</h1>
        <button className="link" onClick={logOut}>
          {profile?.email ? "Log out" : "Leave guest account"}
        </button>
      </div>
      <ProfileForm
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
