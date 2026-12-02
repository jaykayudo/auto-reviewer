import { Suspense } from "react";

import { ContributeHome } from "@/components/contribute/contribute-home";

export default function ContributePage() {
  // ContributeHome reads ?run= (useSearchParams), so it needs a Suspense boundary.
  return (
    <Suspense>
      <ContributeHome />
    </Suspense>
  );
}
