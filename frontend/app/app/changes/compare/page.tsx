import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { Compare } from "./compare";

export default function Page() {
  return <Suspense fallback={<ListSkeleton />}><Compare /></Suspense>;
}
