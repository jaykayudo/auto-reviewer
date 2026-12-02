import { Suspense } from "react";

import { CommentEditorRoute } from "@/components/contribute/comment-editor";
import { EditorSkeleton } from "@/components/review/editor-skeleton";

export default function IssueCommentPage({ params }: PageProps<"/contribute/[id]">) {
  return (
    <Suspense fallback={<EditorSkeleton />}>
      <CommentEditorRoute params={params} />
    </Suspense>
  );
}
