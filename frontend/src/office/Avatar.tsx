import { avatarColor, initials, splitName } from "../labels";
import type { Agent, AgentStatus } from "../types";

export function Avatar({
  agent,
  status,
  size = "md",
}: {
  agent: Agent;
  status?: AgentStatus;
  size?: "md" | "lg";
}) {
  const [person] = splitName(agent);
  const dim = size === "lg" ? "h-14 w-14 text-lg" : "h-11 w-11 text-sm";
  return (
    <span className="relative inline-flex shrink-0">
      {status === "working" && (
        <span className={`absolute inset-0 animate-ping rounded-full opacity-30 ${avatarColor(agent.id)}`} />
      )}
      <span
        className={`relative flex items-center justify-center rounded-full font-semibold text-white ${dim} ${avatarColor(agent.id)}`}
        aria-hidden
      >
        {initials(person)}
      </span>
    </span>
  );
}
