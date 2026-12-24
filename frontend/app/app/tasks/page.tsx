import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { TaskList } from "./task-list";

export default function Page() {
  return <Suspense fallback={<ListSkeleton />}><TaskList /></Suspense>;
}
