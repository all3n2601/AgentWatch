import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { ThemeScript } from "@/components/theme-script";
import { TooltipProvider } from "@/components/ui/tooltip";

export const metadata: Metadata = {
  // Each route sets its own title; the template names the product after it.
  title: { default: "AgentWatch", template: "%s · AgentWatch" },
  description: "Resource bottleneck profiling for agentic systems",
};

export default function RootLayout({
  children,
}: Readonly<{ children: ReactNode }>) {
  return (
    // The theme script and ThemeToggle change the class before hydration.
    <html lang="en" className="dark" suppressHydrationWarning>
      <head>
        <ThemeScript />
      </head>
      <body>
        <TooltipProvider>{children}</TooltipProvider>
      </body>
    </html>
  );
}
