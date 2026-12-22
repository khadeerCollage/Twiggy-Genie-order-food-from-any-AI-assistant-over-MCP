"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useSession } from "@/lib/session";
import { Welcome } from "./welcome";

const PAGES = [
  { href: "/", label: "Chat" },
  { href: "/orders", label: "Orders" },
  { href: "/profile", label: "Profile" },
  { href: "/connect", label: "Connect" },
];

/** The header, and the welcome screen for anyone who isn't logged in. */
export function AppFrame({ children }: { children: React.ReactNode }) {
  const { profile, loading, problem } = useSession();
  const path = usePathname();

  if (path.startsWith("/group/")) return <main>{children}</main>; // friends need no account
  if (loading) {
    return <p className="p-8 text-soft">Opening Twiggy. The first visit in a while can take up to a minute.</p>;
  }
  if (problem) {
    // Not the welcome page: they may be logged in, and a guest account would replace that.
    return (
      <div className="p-8">
        <p role="alert" className="font-semibold">
          {problem}
        </p>
        <button className="button mt-4" onClick={() => window.location.reload()}>
          Try again
        </button>
      </div>
    );
  }
  if (!profile) return <Welcome />;

  return (
    <div className="mx-auto flex h-dvh max-w-6xl flex-col px-4 md:px-6">
      <header className="flex flex-wrap items-baseline justify-between gap-x-6 py-3">
        <Link href="/" className="text-xl font-extrabold [font-stretch:115%]">
          Twiggy Genie
        </Link>
        <nav aria-label="Pages" className="flex gap-4">
          {PAGES.map((page) => (
            <Link
              key={page.href}
              href={page.href}
              aria-current={path === page.href ? "page" : undefined}
              className="py-1 aria-[current=page]:font-bold aria-[current=page]:underline aria-[current=page]:decoration-turmeric aria-[current=page]:decoration-4 aria-[current=page]:underline-offset-4"
            >
              {page.label}
            </Link>
          ))}
        </nav>
      </header>
      <main className="min-h-0 flex-1">{children}</main>
    </div>
  );
}
