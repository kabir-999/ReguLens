import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { Explorer } from "./explorer";

export default function Page() {
  return (
    <Suspense fallback={<ListSkeleton rows={8} />}>
      <Explorer />
    </Suspense>
  );
}
