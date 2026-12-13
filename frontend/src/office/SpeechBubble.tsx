import { useEffect, useState } from "react";
import type { Speech } from "../store";

/** Shows the agent's latest sentence for a few seconds after it was said. */
export function SpeechBubble({ speech }: { speech: Speech | undefined }) {
  const [hiddenId, setHiddenId] = useState<number | null>(null);

  useEffect(() => {
    if (!speech || speech.showForMs === 0) return;
    const timer = window.setTimeout(() => setHiddenId(speech.eventId), speech.showForMs);
    return () => window.clearTimeout(timer);
  }, [speech]);

  if (!speech || speech.showForMs === 0 || hiddenId === speech.eventId) return null;
  return (
    <div
      key={speech.eventId}
      data-testid="speech"
      title={speech.text}
      className="animate-pop absolute -top-3 left-1/2 z-10 w-max max-w-[min(17rem,100%)] -translate-x-1/2 -translate-y-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 shadow-md"
      role="status"
    >
      <span className="block truncate">{speech.text}</span>
      <span className="absolute -bottom-1.5 left-1/2 h-3 w-3 -translate-x-1/2 rotate-45 border-r border-b border-slate-200 bg-white" />
    </div>
  );
}
