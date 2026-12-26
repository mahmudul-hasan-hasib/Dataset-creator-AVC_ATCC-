import { useSearchParams } from "next/navigation";

/** The open tab, kept in the address (?tab=...) so that links can point at it. */
export function useTab<T extends string>(tabs: readonly T[]) {
  const wanted = useSearchParams().get("tab") as T | null;
  const tab = wanted && tabs.includes(wanted) ? wanted : tabs[0];
  const open = (next: T) => window.history.replaceState(null, "", next === tabs[0] ? window.location.pathname : `?tab=${next}`);
  return [tab, open] as const;
}
