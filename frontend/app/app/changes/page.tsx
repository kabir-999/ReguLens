import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { ChangesList } from "./changes-list";

export default function Page() {
  return <Suspense fallback={<ListSkeleton />}><ChangesList /></Suspense>;
}
