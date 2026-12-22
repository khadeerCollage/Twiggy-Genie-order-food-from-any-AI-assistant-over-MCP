import type { Metadata, Viewport } from "next";
import { AppFrame } from "@/components/app-frame";
import { SessionProvider } from "@/lib/session";
import "./globals.css";

export const metadata: Metadata = {
  title: "Twiggy Genie",
  description: "Order food by chatting with Genie, or from any AI assistant.",
};

export const viewport: Viewport = { themeColor: "#e4eaed" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <SessionProvider>
          <AppFrame>{children}</AppFrame>
        </SessionProvider>
      </body>
    </html>
  );
}
