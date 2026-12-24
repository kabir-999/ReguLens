"use client";

import { ErrorState } from "@/components/shared/states";

export default function AppError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  // Do not render stack traces or internal details.
  return <ErrorState error={new Error("An unexpected error occurred while rendering this page.")} onRetry={reset} />;
}
