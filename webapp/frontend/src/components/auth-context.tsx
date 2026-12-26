"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, createFirstAdmin, setMediaToken, SIGNED_OUT_EVENT } from "@/lib/api";
import { usePoll } from "@/lib/use-poll";
import { Brand } from "@/components/ui/brand";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { ThemeToggle } from "@/components/ui/theme-toggle";

export type User = { id: string; username: string; name: string; role: "admin" | "reviewer"; active: boolean; must_change_password: boolean };
type Status = { setup_needed: boolean; user: User | null; media_token: string | null };
type Auth = { user: User; signOut: () => Promise<void>; changePassword: () => void };

const AuthContext = createContext<Auth | null>(null);
export function useAuth() {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("useAuth must be used within AuthProvider");
  return auth;
}

/** Shows the app only to someone who is signed in. The backend enforces the same rules. */
export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [offline, setOffline] = useState(false);
  const [changing, setChanging] = useState(false);

  const apply = useCallback((next: Status) => { setMediaToken(next.media_token); setStatus(next); setOffline(false); }, []);
  usePoll(async (signal) => {
    try { apply(await api<Status>("/api/auth/status", { signal })); }
    catch (e) { if (!signal.aborted) setOffline(true); throw e; }
  }, { enabled: !status, interval: 2000 });

  useEffect(() => {
    const onSignedOut = () => setStatus(null); // asks the backend again
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut);
  }, []);

  const signOut = useCallback(async () => {
    try { await api("/api/auth/logout", { method: "POST" }); } finally { setMediaToken(null); setStatus(null); }
  }, []);

  if (!status) return <Centered>{offline ? <Notice tone="error">Backend not reachable. Retrying automatically.</Notice> : <p className="text-ink-3">Loading...</p>}</Centered>;
  const { user } = status;
  if (!user) {
    if (status.setup_needed && !["localhost", "127.0.0.1"].includes(window.location.hostname)) return <Centered><Notice className="max-w-sm">No admin account exists yet. Create it on the computer that runs the app, at http://localhost:3000.</Notice></Centered>;
    return status.setup_needed
      ? <Form key="setup" title="Create the admin account" hint="The admin runs extraction, adds people and shares the review work." submit="Create account" url="/api/auth/login" before={createFirstAdmin} onDone={apply}
          fields={[{ name: "name", label: "Your name" }, { name: "username", label: "Username", autoComplete: "username" }, newPassword("password", "Password")]} />
      : <Form key="login" title="Sign in" submit="Sign in" url="/api/auth/login" onDone={apply}
          fields={[{ name: "username", label: "Username", autoComplete: "username" }, { name: "password", label: "Password", type: "password", autoComplete: "current-password" }]} />;
  }
  const mustChange = user.must_change_password;
  if (mustChange || changing) return (
    <Form key="password" title="Choose your own password" hint={mustChange ? "Your current password was set by an admin." : "This signs you out on other devices."} submit="Save password" url="/api/auth/password"
      onDone={(next) => { apply(next); setChanging(false); }} onCancel={mustChange ? () => void signOut() : () => setChanging(false)}
      fields={[{ name: "current", label: "Current password", type: "password", autoComplete: "current-password" }, newPassword("new", "New password")]} />
  );
  return <AuthContext.Provider value={{ user, signOut, changePassword: () => setChanging(true) }}>{children}</AuthContext.Provider>;
}

type FormField = { name: string; label: string; type?: string; autoComplete?: string; repeat?: boolean };
const newPassword = (name: string, label: string): FormField => ({ name, label: `${label} (at least 8 characters)`, type: "password", autoComplete: "new-password", repeat: true });

function Form({ title, hint, submit, url, before, fields, onDone, onCancel }: { title: string; hint?: string; submit: string; url: string; before?: (body: string) => Promise<void>; fields: FormField[]; onDone: (status: Status) => void; onCancel?: () => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const onSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const values = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    const repeated = fields.find((f) => f.repeat);
    if (repeated && values[repeated.name] !== values.repeat) { setError("The two passwords are different"); return; }
    delete values.repeat;
    setBusy(true); setError("");
    const body = JSON.stringify(values);
    try { await before?.(body); onDone(await api<Status>(url, { method: "POST", body })); }
    catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setBusy(false); }
  };
  const inputs = fields.flatMap((f) => (f.repeat ? [f, { ...f, name: "repeat", label: "Repeat the password", repeat: false }] : [f]));
  return (
    <Centered>
      <Card className="w-full max-w-sm p-6">
        <form onSubmit={(e) => void onSubmit(e)} className="space-y-4">
          <div><h1 className="font-display text-xl font-semibold">{title}</h1>{hint && <p className="mt-1 text-ink-3">{hint}</p>}</div>
          {inputs.map((f, i) => <Field key={f.name} label={f.label}><Input name={f.name} type={f.type ?? "text"} autoComplete={f.autoComplete} required autoFocus={i === 0} /></Field>)}
          {error && <Notice tone="error">{error}</Notice>}
          <div className="flex gap-2 pt-1"><Button type="submit" disabled={busy} className="flex-1">{busy ? "Please wait..." : submit}</Button>{onCancel && <Button variant="outline" onClick={onCancel}>Cancel</Button>}</div>
        </form>
      </Card>
    </Centered>
  );
}

function Centered({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-6 p-6">
      <div className="absolute right-4 top-4"><ThemeToggle /></div>
      <Brand />
      {children}
    </main>
  );
}
