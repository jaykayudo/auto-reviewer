import { Suspense } from "react";

import { ReviewHome } from "@/components/review/review-home";

export default function ReviewPage() {
  // ReviewHome reads ?run= (useSearchParams), so it needs a Suspense boundary.
  return (
    <Suspense>
      <ReviewHome />
    </Suspense>
  );
}
