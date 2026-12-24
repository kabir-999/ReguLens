"use client";

import { ThemeProvider } from "next-themes";
import { Toaster } from "sonner";
import { SWRConfig } from "swr";

import { fetcher } from "@/lib/api";

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <SWRConfig
        value={{
          fetcher,
          revalidateOnFocus: false,
          shouldRetryOnError: (err: { status?: number }) => !err?.status || err.status >= 500,
          errorRetryCount: 2,
        }}
      >
        {children}
        <Toaster richColors closeButton position="bottom-right" />
      </SWRConfig>
    </ThemeProvider>
  );
}
