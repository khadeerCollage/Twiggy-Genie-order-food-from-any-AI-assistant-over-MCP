"use client";

// Who is logged in. Every page reads it from here.
import { createContext, useContext, useEffect, useState } from "react";
import { api, ApiError, errorText } from "./api";
import type { Profile } from "./types";

type Session = {
  profile: Profile | null;
  loading: boolean;
  problem: string | null; // the backend could not be reached
  setProfile: (profile: Profile | null) => void;
};

const SessionContext = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(true);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    api<Profile>("/profile")
      .then(setProfile)
      .catch((error) => {
        // 401 only means "not logged in yet".
        if (!(error instanceof ApiError && error.status === 401)) setProblem(errorText(error));
      })
      .finally(() => setLoading(false));
  }, []);

  return (
    <SessionContext.Provider value={{ profile, loading, problem, setProfile }}>{children}</SessionContext.Provider>
  );
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession must be used inside SessionProvider");
  return session;
}
