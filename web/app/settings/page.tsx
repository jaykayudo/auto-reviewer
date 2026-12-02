import { AccountsCard } from "@/components/settings/accounts-card";
import { AgentCard } from "@/components/settings/agent-card";
import { HealthCard } from "@/components/settings/health-card";
import { ProjectsCard } from "@/components/settings/projects-card";
import { ReviewOptionsCard } from "@/components/settings/review-options-card";

export default function SettingsPage() {
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto grid max-w-5xl gap-6 px-4 py-8 lg:grid-cols-[1fr_320px]">
        <div className="space-y-6">
          <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
          <AccountsCard />
          <AgentCard />
          <ReviewOptionsCard />
          <ProjectsCard />
        </div>
        <div className="lg:pt-14">
          <div className="lg:sticky lg:top-6">
            <HealthCard />
          </div>
        </div>
      </div>
    </div>
  );
}
