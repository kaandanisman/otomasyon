import { useEffect } from "react";
import { api } from "./api/client";
import { KanbanBoard } from "./board/KanbanBoard";
import { Header } from "./Header";
import { AgentPanel } from "./office/AgentPanel";
import { OfficeScene } from "./office/OfficeScene";
import { ProjectPanel } from "./project/ProjectPanel";
import { PromptBar } from "./prompt/PromptBar";
import { useOffice } from "./store";
import { useProjectSocket } from "./useProjectSocket";

export default function App() {
  const projectId = useOffice((s) => s.projectId);
  useProjectSocket(projectId);

  // Keep the selected project in the address bar so a reload reopens it.
  useEffect(() => {
    const url = new URL(window.location.href);
    if (projectId) url.searchParams.set("proje", projectId);
    else url.searchParams.delete("proje");
    window.history.replaceState(null, "", url);
  }, [projectId]);

  useEffect(() => {
    const { setAgents, setProjects, selectProject } = useOffice.getState();
    api.listAgents().then(setAgents).catch(() => setAgents([]));
    api
      .listProjects()
      .then((projects) => {
        setProjects(projects);
        // Keep the project across reloads (?proje=<id>), else open the newest one.
        const wanted = new URLSearchParams(window.location.search).get("proje");
        const initial = projects.find((p) => p.id === wanted) ?? projects[0];
        if (initial) selectProject(initial.id);
      })
      .catch(() => setProjects([]));
  }, []);

  return (
    <div className="min-h-screen bg-white pb-28">
      <Header />
      <main className="mx-auto flex max-w-7xl flex-col gap-8 px-4 py-6">
        <OfficeScene />
        <ProjectPanel />
        <KanbanBoard />
      </main>
      <AgentPanel />
      <PromptBar />
    </div>
  );
}
