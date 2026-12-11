import { NoteDesk } from "@/components/NoteDesk";

export const instant = false;

export default async function NotePage({
  params,
}: {
  params: Promise<{ noteId: string }>;
}) {
  const { noteId } = await params;
  return (
    <main className="note-page">
      <NoteDesk noteId={noteId} />
    </main>
  );
}
