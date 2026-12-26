export type Person = { id: string; name: string; active: boolean; total: number; accepted: number; rejected: number; pending: number };
export type Task = { id: string; project: string; title: string; note: string; created_at: number; people: Person[] };
export const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));
export const sum = (people: Person[], key: "total" | "accepted" | "rejected" | "pending") => people.reduce((n, p) => n + p[key], 0);
