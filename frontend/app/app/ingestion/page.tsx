import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { Ingestion } from "./ingestion";

export default function Page() {
  return <Suspense fallback={<ListSkeleton />}><Ingestion /></Suspense>;
}
