import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { Assistant } from "./assistant";

export default function Page() {
  return (
    <Suspense fallback={<ListSkeleton />}>
      <Assistant />
    </Suspense>
  );
}
