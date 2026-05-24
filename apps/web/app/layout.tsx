import "./globals.css";
import type { ReactNode } from "react";

export const metadata = {
  title: "Streaming Privacy Stack",
  description: "Day 2 — chat with round-trip PII redaction",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-zinc-50 text-zinc-900 antialiased">{children}</body>
    </html>
  );
}
