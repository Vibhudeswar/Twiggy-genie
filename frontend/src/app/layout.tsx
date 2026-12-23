import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Twiggy Genie — Order Food from Any AI Assistant, Over MCP",
  description:
    "Premium AI food-ordering platform with deterministic dietary/allergen guardrails, Genie Trust Layer, and remote Streamable HTTP MCP server.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="font-sans antialiased bg-[#FAF8F5] text-stone-900 selection:bg-orange-200 selection:text-orange-950">
        {children}
      </body>
    </html>
  );
}
