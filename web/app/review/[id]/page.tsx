import { Suspense } from "react";

import { ReviewEditorRoute } from "@/components/review/review-editor";
import { EditorSkeleton } from "@/components/review/editor-skeleton";

export default function ReviewDraftPage({ params }: PageProps<"/review/[id]">) {
  // The id is only known at request time; the client unwraps it inside Suspense.
  return (
    <Suspense fallback={<EditorSkeleton />}>
      <ReviewEditorRoute params={params} />
    </Suspense>
  );
}
