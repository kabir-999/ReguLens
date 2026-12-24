import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { Settings } from "./settings";

export default function Page() {
  return <Suspense fallback={<ListSkeleton />}><Settings /></Suspense>;
}
