"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { CircleAlert, CircleCheck, Images, KeyRound, ListVideo, LoaderCircle, LogOut, MonitorPlay, Package, PanelLeftClose, PanelLeftOpen, Settings, TriangleAlert, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { useMedia } from "@/lib/use-media";
import { useStored } from "@/lib/use-stored";
import { AppProvider, useApp } from "@/components/app-context";
import { AuthProvider, useAuth } from "@/components/auth-context";
import { Brand, BrandMark } from "@/components/ui/brand";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { Popover } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/tabs";
import { ThemeToggle } from "@/components/ui/theme-toggle";

const NAV = [
  { href: "/workspace", label: "Workspace", icon: MonitorPlay },
  { href: "/batch-queue", label: "Batch queue", icon: ListVideo },
  { href: "/review", label: "Review", icon: Images },
  { href: "/dashboard", label: "Dataset & export", icon: Package },
  { href: "/settings", label: "Settings", icon: Settings },
];
const PROJECTS = [{ value: "AVC", label: "AVC" }, { value: "ATCC", label: "ATCC" }] as const;

function ShellInner({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { project, setProject, hardware, health, refreshHealth } = useApp();
  const phone = useMedia("(max-width: 767px)");
  const [docked, setDocked] = useStored("sidebar", useMedia("(min-width: 1280px)"));
  const [over, setOver] = useState(false); // on a phone the open menu lies over the page
  const wide = phone ? over : docked;
  const setWide = phone ? setOver : setDocked;
  useEffect(() => setOver(false), [pathname, phone]);
  useEffect(() => {
    if (!over) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOver(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [over]);
  const itemClass = cn("flex h-9 items-center rounded-md font-medium transition-colors", wide ? "gap-2.5 px-2.5" : "w-10 justify-center");
  return (
    <div className="flex min-h-dvh">
      {phone && over && <><div className="w-16 shrink-0" /><div className="fixed inset-0 z-30 bg-black/50" onClick={() => setOver(false)} /></>}
      <aside className={cn("top-0 flex h-dvh shrink-0 flex-col gap-4 border-r bg-panel py-4", wide ? "w-56 px-3" : "w-16 items-center", phone && over ? "fixed left-0 z-40 shadow-pop" : "sticky z-20")}>
        <div className={cn("flex items-center", wide ? "justify-between pl-1" : "flex-col gap-2")}>
          {wide ? <Brand /> : <BrandMark />}
          <Button variant="ghost" size="icon-sm" aria-label={wide ? "Collapse the menu" : "Expand the menu"} title={wide ? "Collapse the menu" : "Expand the menu"} onClick={() => setWide(!wide)}>{wide ? <PanelLeftClose /> : <PanelLeftOpen />}</Button>
        </div>
        <Segmented label="Project" value={project} options={PROJECTS} onChange={setProject} stacked={!wide} small className={wide ? undefined : "w-12"} />
        <nav className="space-y-1" onClick={() => setOver(false)}>
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link key={href} href={href} title={wide ? undefined : label} aria-label={label} aria-current={active ? "page" : undefined} className={cn(itemClass, active ? "bg-accent-soft text-accent-text" : "text-ink-2 hover:bg-hover hover:text-ink")}>
                <Icon className="h-[18px] w-[18px] shrink-0" />{wide && label}
              </Link>
            );
          })}
        </nav>
        <div className={cn("mt-auto space-y-2", !wide && "flex flex-col items-center")}>
          <ModelState wide={wide} />
          <div className={cn("flex items-center gap-1 border-t pt-3", !wide && "flex-col")}>
            <AccountMenu wide={wide} panelClass="bottom-full left-0 mb-2" />
            <ThemeToggle />
          </div>
        </div>
      </aside>
      <div className="min-w-0 flex-1">
        {health && !health.ok && (
          <Notice tone="error" className="items-center rounded-none px-4 sm:px-6" action={<Button variant="outline" size="sm" onClick={() => void refreshHealth()}>Retry now</Button>}>
            <span className="font-semibold">Backend not reachable</span> at {health.base}. Retrying automatically.
          </Notice>
        )}
        {hardware?.cuda_available === false && (
          <Notice tone="warn" className="rounded-none px-4 sm:px-6">
            <span className="font-semibold">No CUDA GPU found</span>{hardware.diagnostics?.[0] ? ` (${hardware.diagnostics[0]})` : ""}. Extraction needs one, unless the CPU is allowed in <Link href="/settings" className="underline">Settings</Link>.
          </Notice>
        )}
        <main className="mx-auto max-w-[1800px] px-4 py-5 sm:px-6">{children}</main>
      </div>
    </div>
  );
}

/** One line for what used to be a panel; the details are in Settings, where it leads. */
function ModelState({ wide }: { wide: boolean }) {
  const { project, modelStatus, hardware, health } = useApp();
  const model = modelStatus?.project === project ? modelStatus : null;
  const noGpu = hardware?.cuda_available === false;
  const [Icon, color, text]: [LucideIcon, string, string] =
    health && !health.ok ? [CircleAlert, "text-bad-text", "Backend offline"]
    : !model ? [LoaderCircle, "animate-spin text-ink-3", "Checking the model"]
    : model.loaded ? (noGpu ? [TriangleAlert, "text-warn-text", "Model on CPU"] : [CircleCheck, "text-good-text", "Model ready"])
    : model.loading ? [LoaderCircle, "animate-spin text-accent-text", "Loading the model"]
    : [CircleAlert, "text-bad-text", "Model not loaded"];
  const name = model?.model_name || (model ? "No model file" : "");
  const gpu = hardware?.gpu_name || hardware?.gpus?.[0]?.name || hardware?.selected_device_label;
  return (
    <Link href="/settings" aria-label={text} title={[text, name, gpu, model?.loaded ? "" : model?.error].filter(Boolean).join("\n")} className={cn("flex items-center rounded-md hover:bg-hover", wide ? "gap-2.5 px-2.5 py-2" : "h-9 w-10 justify-center")}>
      <Icon className={cn("h-[18px] w-[18px] shrink-0", color)} />
      {wide && <span className="min-w-0 leading-tight"><span className="block text-[13px] font-medium">{text}</span><span className="block truncate text-xs text-ink-3">{name}</span></span>}
    </Link>
  );
}

function AccountMenu({ wide = true, panelClass }: { wide?: boolean; panelClass: string }) {
  const { user, signOut, changePassword } = useAuth();
  const item = "flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left hover:bg-hover [&>svg]:h-4 [&>svg]:w-4 [&>svg]:text-ink-3";
  return (
    <Popover label={`Account of ${user.name}`} className={wide ? "min-w-0 flex-1" : undefined} panelClass={cn("w-52 p-1", panelClass)} triggerClass="flex w-full items-center gap-2.5 rounded-md p-1.5 text-left hover:bg-hover"
      trigger={<>
        <span aria-hidden className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent text-xs font-semibold uppercase text-white">{user.name.trim().charAt(0)}</span>
        {wide && <span className="min-w-0 leading-tight"><span className="block truncate text-[13px] font-medium">{user.name}</span><span className="block text-xs capitalize text-ink-3">{user.role}</span></span>}
      </>}>
      <button type="button" className={item} onClick={changePassword}><KeyRound />Change password</button>
      <button type="button" className={item} onClick={() => void signOut()}><LogOut />Sign out</button>
    </Popover>
  );
}

/** Reviewers get their tasks and nothing else. */
function ReviewerShell({ children }: { children: React.ReactNode }) {
  const allowed = usePathname() === "/review";
  const router = useRouter();
  useEffect(() => { if (!allowed) router.replace("/review"); }, [allowed, router]);
  return (
    <div className="min-h-dvh">
      <header className="sticky top-0 z-20 border-b bg-panel">
        <div className="mx-auto flex h-14 max-w-[1800px] items-center justify-between gap-3 px-4 sm:px-6">
          <Brand />
          <div className="flex min-w-0 items-center gap-1"><ThemeToggle /><AccountMenu panelClass="right-0 top-full mt-2" /></div>
        </div>
      </header>
      <main className="mx-auto max-w-[1800px] px-4 py-5 sm:px-6">{allowed && children}</main>
    </div>
  );
}

function RoleShell({ children }: { children: React.ReactNode }) {
  return useAuth().user.role === "admin" ? <AppProvider><ShellInner>{children}</ShellInner></AppProvider> : <ReviewerShell>{children}</ReviewerShell>;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return <AuthProvider><RoleShell>{children}</RoleShell></AuthProvider>;
}
