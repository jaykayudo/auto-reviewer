import { MessageSquareTextIcon } from "lucide-react";

import { EmptyTab } from "@/components/empty-tab";

export default function ContributePage() {
  return (
    <EmptyTab
      icon={MessageSquareTextIcon}
      title="Ask to work on an issue"
      text="Paste an issue link to draft a comment, with a proposed approach, that asks to be assigned. The link box arrives in a later phase."
    />
  );
}
