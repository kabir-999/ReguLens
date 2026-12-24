import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { ReportList } from "./report-list";

export default function Page() {
  return <Suspense fallback={<ListSkeleton />}><ReportList /></Suspense>;
}
