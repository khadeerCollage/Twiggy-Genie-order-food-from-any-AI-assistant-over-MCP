import type { Metadata } from "next";

// The page itself runs in the browser, so its title is set here, on the server.
export const metadata: Metadata = { title: "Your profile" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
