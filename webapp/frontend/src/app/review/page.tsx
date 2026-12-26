"use client";
import { Suspense, useCallback, useEffect, useState } from "react";
import { Info } from "lucide-react";
import { api } from "@/lib/api";
import { usePoll } from "@/lib/use-poll";
import { useTab } from "@/lib/use-tab";
import { cn } from "@/lib/utils";
import { useApp } from "@/components/app-context";
import { useAuth, type User } from "@/components/auth-context";
import { FrameReview } from "@/components/review/frame-review";
import { PeoplePanel } from "@/components/review/people-panel";
import { TasksPanel } from "@/components/review/tasks-panel";
import { errorText, sum, type Task } from "@/components/review/types";
import { Notice } from "@/components/ui/notice";
import { PageHeader } from "@/components/ui/page-header";
import { Progress } from "@/components/ui/progress";
import { Tabs } from "@/components/ui/tabs";

export default function ReviewPage() {
  return useAuth().user.role === "admin" ? <Suspense><AdminReview /></Suspense> : <MyReview />;
}

function useTasks() {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [error, setError] = useState("");
  const refresh = useCallback(async (signal?: AbortSignal) => {
    try { setTasks((await api<{ tasks: Task[] }>("/api/tasks", { signal })).tasks); setError(""); }
    catch (e) { if (!signal?.aborted) setError(errorText(e)); return false; }
  }, []);
  usePoll(refresh, { enabled: true, interval: 15000 }); // others are working on them too
  return { tasks, error, refresh };
}

const TABS = [{ value: "frames", label: "Frames" }, { value: "tasks", label: "Tasks" }, { value: "people", label: "People" }] as const;
const TAB_NAMES = TABS.map((t) => t.value);

function AdminReview() {
  const { project } = useApp();
  const { tasks, error, refresh } = useTasks();
  const [tab, setTab] = useTab(TAB_NAMES);
  const [users, setUsers] = useState<User[]>([]);
  const [usersError, setUsersError] = useState("");
  const refreshUsers = useCallback(async () => {
    try { setUsers((await api<{ users: User[] }>("/api/users")).users); setUsersError(""); }
    catch (e) { setUsersError(errorText(e)); }
  }, []);
  useEffect(() => { void refreshUsers(); }, [refreshUsers]);
  const projectTasks = (tasks ?? []).filter((t) => t.project === project);

  return (
    <div className="space-y-4">
      <PageHeader title="Review" tabs={<Tabs label="Review" value={tab} options={TABS} onChange={setTab} />} />
      {(error || usersError) && <Notice tone="error">{error || usersError}</Notice>}
      {tab === "frames" && <FrameReview key={project} project={project} tasks={projectTasks} users={users} above="5.1rem" onReviewed={() => void refresh()} />}
      {tab === "tasks" && <TasksPanel key={project} project={project} tasks={projectTasks} users={users} onChanged={refresh} />}
      {tab === "people" && <PeoplePanel users={users} tasks={tasks ?? []} onChanged={refreshUsers} />}
    </div>
  );
}

function MyReview() {
  const { tasks, error, refresh } = useTasks();
  const [chosen, setChosen] = useState("");
  // Open work first; a chosen task stays open until it is taken away.
  const task = tasks?.find((t) => t.id === chosen) ?? tasks?.find((t) => sum(t.people, "pending") > 0) ?? tasks?.[0];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <h1 className="font-display text-[22px] font-semibold leading-none">My review tasks</h1>
        {tasks?.map((t) => {
          const total = sum(t.people, "total"), pending = sum(t.people, "pending");
          return (
            <button key={t.id} type="button" onClick={() => setChosen(t.id)} aria-pressed={t.id === task?.id} title={`${t.title} (${t.project})`} className={cn("-mr-3 flex h-11 max-w-full items-center gap-3 rounded-lg border bg-panel px-3.5 transition-colors", t.id === task?.id ? "border-accent ring-1 ring-accent" : "hover:border-line-strong")}>
              <span className="max-w-60 truncate font-medium">{t.title}</span>
              <Progress label={`Progress of ${t.title}`} tone="good" value={(100 * (total - pending)) / total} className="w-16 shrink-0 sm:w-24" />
              <span className="shrink-0 text-xs tabular-nums text-ink-3">{pending ? `${pending} of ${total} left` : `All ${total} done`}</span>
            </button>
          );
        })}
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {tasks && !tasks.length && <Notice>Nothing is assigned to you right now. New tasks appear here by themselves.</Notice>}
      {task?.note && <div className="flex max-h-24 gap-2 overflow-auto text-ink-2"><Info aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-accent-text" /><p className="whitespace-pre-wrap">{task.note}</p></div>}
      {task && <FrameReview key={task.id} project={task.project} taskId={task.id} above={task.note ? "10.75rem" : "8.5rem"} onReviewed={() => void refresh()} />}
    </div>
  );
}
