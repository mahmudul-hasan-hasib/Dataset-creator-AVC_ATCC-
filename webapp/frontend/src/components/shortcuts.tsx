import { Fragment } from "react";
import { Keyboard } from "lucide-react";
import { buttonClass } from "@/components/ui/button";
import { Popover } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

/** The keyboard shortcuts of a page, behind one button. */
export function Shortcuts({ keys, className, panelClass }: { keys: [keys: string[], meaning: string][]; className?: string; panelClass: string }) {
  return (
    <Popover label="Keyboard shortcuts" className={className} trigger={<Keyboard />} triggerClass={buttonClass({ variant: "ghost", size: "icon-sm" })} panelClass={cn("w-64 p-4", panelClass)}>
      <h2 className="mb-3 font-semibold">Keyboard shortcuts</h2>
      <dl className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-2">
        {keys.map(([names, meaning]) => (
          <Fragment key={meaning}>
            <dt className="flex gap-1">{names.map((k) => <kbd key={k} className="min-w-6 rounded border border-b-2 bg-inset px-1.5 py-0.5 text-center font-sans text-xs text-ink-2">{k}</kbd>)}</dt>
            <dd className="text-ink-2">{meaning}</dd>
          </Fragment>
        ))}
      </dl>
    </Popover>
  );
}
