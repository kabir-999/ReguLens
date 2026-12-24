import type { Metadata } from "next";
import { Suspense } from "react";

import { Verify } from "./verify";

export const metadata: Metadata = { title: "Verify email" };

export default function Page() {
  return (
    <Suspense>
      <Verify />
    </Suspense>
  );
}
