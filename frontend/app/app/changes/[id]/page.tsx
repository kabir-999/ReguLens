import { ChangeDetailView } from "./change-detail";

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ChangeDetailView id={id} />;
}
