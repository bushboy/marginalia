import { NoteDesk } from "@/components/NoteDesk";

export const instant = false;

export default async function NotePage({
  params,
  searchParams,
}: {
  params: Promise<{ noteId: string }>;
  searchParams: Promise<{ saved?: string }>;
}) {
  const { noteId } = await params;
  const query = await searchParams;
  return (
    <main className="note-page">
      <NoteDesk noteId={noteId} savedExample={query.saved === "1"} />
    </main>
  );
}
