"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { User } from "@/components/auth-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Disclosure } from "@/components/ui/disclosure";
import { Checkbox, Field, Input, Select, Textarea } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { Progress } from "@/components/ui/progress";
import { errorText, sum, type Person, type Task } from "./types";

type Video = { source_video: string; frames: number };
const toggle = (list: string[], item: string) => (list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);

export function TasksPanel({ project, tasks, users, onChanged }: { project: string; tasks: Task[]; users: User[]; onChanged: () => Promise<unknown> }) {
  const [videos, setVideos] = useState<Video[] | null>(null); // null = not known yet
  const [chosenVideos, setChosenVideos] = useState<string[]>([]); // none = all
  const [people, setPeople] = useState<string[]>([]);
  const [title, setTitle] = useState("");
  const [note, setNote] = useState("");
  const [limit, setLimit] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const loadVideos = useCallback(async () => {
    try { setVideos((await api<{ videos: Video[] }>(`/api/tasks/unassigned?project=${project}`)).videos); }
    catch (e) { setMessage({ ok: false, text: errorText(e) }); }
  }, [project]);
  useEffect(() => { void loadVideos(); }, [loadVideos]);

  const run = async (work: () => Promise<string>) => {
    setBusy(true);
    try { setMessage({ ok: true, text: await work() }); await Promise.all([loadVideos(), onChanged()]); return true; }
    catch (e) { setMessage({ ok: false, text: errorText(e) }); return false; }
    finally { setBusy(false); }
  };

  const active = users.filter((u) => u.active);
  const available = (videos ?? []).filter((v) => !chosenVideos.length || chosenVideos.includes(v.source_video)).reduce((n, v) => n + v.frames, 0);
  const frames = Number(limit) > 0 ? Math.min(available, Math.floor(Number(limit))) : available;
  const create = async () => {
    const done = await run(async () => {
      await api("/api/tasks", { method: "POST", body: JSON.stringify({ project, title, note, videos: chosenVideos, limit: Math.max(0, Math.floor(Number(limit) || 0)), assignees: people }) });
      return `Shared ${frames} frames between ${people.length} ${people.length === 1 ? "person" : "people"}.`;
    });
    if (done) { setTitle(""); setNote(""); setLimit(""); setChosenVideos([]); }
  };
  const move = (task: Task, from: Person | null, to: User | null) => run(async () => {
    const r = await api<{ moved: number }>(`/api/tasks/${task.id}/move`, { method: "POST", body: JSON.stringify({ from: from?.id, to: to?.id }) });
    return to ? `Moved ${r.moved} frames to ${to.name}.` : `${r.moved} unfinished frames are unassigned again.`;
  });

  const list = "max-h-52 space-y-2 overflow-auto rounded-md border border-line-strong px-3 py-2.5";
  return (
    <div className="space-y-4">
      {message && <Notice tone={message.ok ? "success" : "error"}>{message.text}</Notice>}
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
        <Card>
          <CardHeader><CardTitle>Share {project} frames</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <fieldset className="min-w-0"><legend className="mb-1.5 text-[13px] font-medium text-ink-2">Videos (none ticked = all)</legend>
              <div className={list}>
                {videos?.map((v) => <Checkbox key={v.source_video} checked={chosenVideos.includes(v.source_video)} onChange={() => setChosenVideos((l) => toggle(l, v.source_video))} label={<span className="flex gap-2"><span className="min-w-0 flex-1 truncate" title={v.source_video}>{v.source_video}</span><span className="tabular-nums text-ink-3">{v.frames}</span></span>} className="[&>span]:flex-1" />)}
                {!videos?.length && <p className="text-ink-3">{videos ? "All pending frames are assigned, or there are none yet." : "Loading..."}</p>}
              </div>
            </fieldset>
            <fieldset className="min-w-0"><legend className="mb-1.5 text-[13px] font-medium text-ink-2">People</legend>
              <div className={list}>
                {active.map((u) => <Checkbox key={u.id} checked={people.includes(u.id)} onChange={() => setPeople((l) => toggle(l, u.id))} label={<span className="flex gap-2"><span className="min-w-0 truncate">{u.name}</span>{u.role === "admin" && <Badge>Admin</Badge>}</span>} className="[&>span]:flex-1" />)}
              </div>
              {active.length < 2 && <p className="mt-1.5 text-xs text-ink-3">Add people in the People tab.</p>}
            </fieldset>
            <Disclosure id="task-options" title="Title, instructions, limit">
              <div className="space-y-3">
                <Field label="Title"><Input value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} placeholder={`${project} review`} /></Field>
                <Field label="Instructions"><Textarea value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} rows={3} placeholder="Shown to the reviewers" /></Field>
                <Field label="At most this many frames"><Input type="number" min={1} value={limit} onChange={(e) => setLimit(e.target.value)} placeholder="All" /></Field>
              </div>
            </Disclosure>
            <Button className="w-full" onClick={() => void create()} disabled={busy || !people.length || !frames}>Share frames</Button>
            {frames > 0 && <p className="text-[13px] text-ink-3">{people.length ? `${frames} frames, about ${Math.ceil(frames / people.length)} each. Nobody gets the same frame twice.` : "Choose who should review."}</p>}
          </CardContent>
        </Card>

        <div className="space-y-4">
          {tasks.map((t) => {
            const total = sum(t.people, "total"), pending = sum(t.people, "pending");
            return (
              <Card key={t.id}>
                <CardHeader>
                  <div className="min-w-0"><CardTitle className="truncate">{t.title}</CardTitle><p className="text-xs tabular-nums text-ink-3">{new Date(t.created_at * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" })}</p></div>
                  <div className="flex flex-wrap items-center gap-3">
                    <div className="w-40"><div className="mb-1 text-right text-xs tabular-nums text-ink-2">{pending ? `${total - pending} of ${total} reviewed` : "Finished"}</div><Progress label={`Progress of ${t.title}`} tone="good" value={(100 * (total - pending)) / total} /></div>
                    {pending > 0 && <Button variant="outline" size="sm" disabled={busy} onClick={() => void move(t, null, null)} title="Unfinished frames become unassigned. Reviewed frames keep their result.">Stop task</Button>}
                  </div>
                </CardHeader>
                {t.note && <p className="whitespace-pre-wrap px-4 pb-3 text-ink-2">{t.note}</p>}
                <div className="overflow-x-auto border-t">
                  <table className="data-table">
                    <thead><tr><th>Person</th><th className="text-right">Frames</th><th className="text-right">Accepted</th><th className="text-right">Rejected</th><th className="text-right">Left</th><th>Give the rest to</th></tr></thead>
                    <tbody>{t.people.map((p) => (
                      <tr key={p.id} className="tabular-nums">
                        <td><span className="font-medium">{p.name}</span> {!p.active && <Badge tone="amber">Account off</Badge>}</td><td className="text-right">{p.total}</td><td className="text-right">{p.accepted}</td><td className="text-right">{p.rejected}</td><td className="text-right">{p.pending}</td>
                        <td>{p.pending > 0 ? <Select aria-label={`Give the unfinished frames of ${p.name} to`} className="w-44" value="" disabled={busy} onChange={(e) => void move(t, p, active.find((u) => u.id === e.target.value) ?? null)}>
                          <option value="" disabled>Choose...</option>{active.filter((u) => u.id !== p.id).map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}<option value="nobody">Nobody (unassign)</option>
                        </Select> : <span className="text-ink-3">Done</span>}</td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              </Card>
            );
          })}
          {!tasks.length && <Card className="p-8 text-center text-ink-3">No tasks in {project} yet. Choose people on the left and share the first frames.</Card>}
        </div>
      </div>
    </div>
  );
}
