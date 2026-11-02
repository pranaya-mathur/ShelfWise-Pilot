import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ShelfWise — AI Catalog Intelligence & Optimization",
  description: "Enterprise catalog diagnostics, AI-assisted optimization, human review and controlled publishing.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100 flex flex-col antialiased selection:bg-emerald-500/30 selection:text-emerald-500 transition-colors duration-200">
        {children}
      </body>
    </html>
  );
}
