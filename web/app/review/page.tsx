import { GitPullRequestIcon } from "lucide-react";

import { EmptyTab } from "@/components/empty-tab";

export default function ReviewPage() {
  return (
    <EmptyTab
      icon={GitPullRequestIcon}
      title="Review a pull request"
      text="Paste a pull request link to get a general review and inline comments you can edit and send to GitHub. The link box arrives in the next phase."
    />
  );
}
