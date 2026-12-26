"use client";
import { useState } from "react";
import { UserPlus } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth, type User } from "@/components/auth-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { errorText, type Task } from "./types";

export function PeoplePanel({ users, tasks, onChanged }: { users: User[]; tasks: Task[]; onChanged: () => Promise<unknown> }) {
  const me = useAuth().user;
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [resetting, setResetting] = useState<User | null>(null);

  const send = async (url: string, body: unknown, done: string) => {
    setBusy(true);
    try { await api(url, { method: "POST", body: JSON.stringify(body) }); setMessage({ ok: true, text: done }); await onChanged(); return true; }
    catch (e) { setMessage({ ok: false, text: errorText(e) }); return false; }
    finally { setBusy(false); }
  };
  const add = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const values = Object.fromEntries(new FormData(e.currentTarget));
    if (await send("/api/users", values, `${values.name} can sign in now, and will be asked to choose a new password.`)) setAdding(false);
  };
  const reset = async (e: React.FormEvent<HTMLFormElement>, user: User) => {
    e.preventDefault();
    if (await send(`/api/users/${user.id}`, { password: new FormData(e.currentTarget).get("password") }, `${user.name} has a new temporary password and was signed out.`)) setResetting(null);
  };
  const work = (id: string) => tasks.flatMap((t) => t.people).filter((p) => p.id === id).reduce((s, p) => ({ left: s.left + p.pending, done: s.done + p.accepted + p.rejected }), { left: 0, done: 0 });

  const open = (dialog: () => void) => { setMessage(null); dialog(); };
  const failed = message && !message.ok ? <Notice tone="error">{message.text}</Notice> : null;
  const address = typeof window !== "undefined" && !["localhost", "127.0.0.1"].includes(window.location.hostname) ? window.location.origin : "http://<this computer's IP address>:3000";
  const buttons = (submit: string, cancel: () => void) => <div className="flex justify-end gap-2 pt-1"><Button variant="outline" onClick={cancel}>Cancel</Button><Button type="submit" disabled={busy}>{submit}</Button></div>;

  return (
    <div className="space-y-4">
      {message && !adding && !resetting && <Notice tone={message.ok ? "success" : "error"}>{message.text}</Notice>}
      <Card>
        <CardHeader>
          <div className="min-w-0"><CardTitle>People</CardTitle><p className="text-ink-3">Reviewers see only the frames assigned to them. Admins can do everything. Others on your network open {address}.</p></div>
          <Button onClick={() => open(() => setAdding(true))}><UserPlus />Add person</Button>
        </CardHeader>
        <div className="overflow-x-auto border-t">
          <table className="data-table">
            <thead><tr><th>Name</th><th>Username</th><th>Role</th><th className="text-right">Reviewed</th><th className="text-right">Left</th><th /></tr></thead>
            <tbody>{users.map((u) => {
              const w = work(u.id), own = u.id === me.id;
              return (
                <tr key={u.id} className={u.active ? undefined : "text-ink-3"}>
                  <td><span className="font-medium">{u.name}</span> {own && <Badge>You</Badge>} {!u.active && <Badge tone="amber">Off</Badge>}</td>
                  <td>{u.username}</td>
                  <td><Select aria-label={`Role of ${u.name}`} className="w-32" value={u.role} disabled={busy || own} onChange={(e) => void send(`/api/users/${u.id}`, { role: e.target.value }, `${u.name} is now ${e.target.value === "admin" ? "an admin" : "a reviewer"}.`)}><option value="reviewer">Reviewer</option><option value="admin">Admin</option></Select></td>
                  <td className="text-right tabular-nums">{w.done}</td><td className="text-right tabular-nums">{w.left}</td>
                  <td>{!own && <div className="flex justify-end gap-2">
                    <Button variant="outline" size="sm" disabled={busy} onClick={() => open(() => setResetting(u))}>Reset password</Button>
                    <Button variant="outline" size="sm" disabled={busy} onClick={() => void send(`/api/users/${u.id}`, { active: !u.active }, u.active ? `${u.name} can no longer sign in.${w.left ? ` ${w.left} unfinished frames are waiting: give them to someone else in Tasks.` : ""}` : `${u.name} can sign in again.`)}>{u.active ? "Turn off" : "Turn on"}</Button>
                  </div>}</td>
                </tr>
              );
            })}</tbody>
          </table>
        </div>
      </Card>

      <Dialog open={adding} title="Add a person" onClose={() => setAdding(false)}>
        <form onSubmit={(e) => void add(e)} className="space-y-4" autoComplete="off">
          <Field label="Name"><Input name="name" required maxLength={80} autoFocus /></Field>
          <Field label="Username"><Input name="username" required autoComplete="off" /></Field>
          <Field label="Temporary password" hint="At least 8 characters. They replace it when they first sign in."><Input name="password" required minLength={8} autoComplete="off" /></Field>
          <Field label="Role"><Select name="role" defaultValue="reviewer"><option value="reviewer">Reviewer</option><option value="admin">Admin</option></Select></Field>
          {failed}
          {buttons("Add person", () => setAdding(false))}
        </form>
      </Dialog>
      <Dialog open={!!resetting} title={`New password for ${resetting?.name ?? ""}`} onClose={() => setResetting(null)}>
        <form onSubmit={(e) => void reset(e, resetting as User)} className="space-y-4" autoComplete="off">
          <Field label="Temporary password" hint="At least 8 characters. They are signed out, and replace it at the next sign-in."><Input name="password" required minLength={8} autoComplete="off" autoFocus /></Field>
          {failed}
          {buttons("Set password", () => setResetting(null))}
        </form>
      </Dialog>
    </div>
  );
}
