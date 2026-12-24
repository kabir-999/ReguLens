import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { GraphExplorer } from "./graph-explorer";

export default function Page() {
  return <Suspense fallback={<ListSkeleton />}><GraphExplorer /></Suspense>;
}
