import { Suspense } from "react";

import { ListSkeleton } from "@/components/shared/states";

import { DocumentView } from "./document-view";

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <Suspense fallback={<ListSkeleton rows={6} />}>
      <DocumentView id={id} />
    </Suspense>
  );
}
