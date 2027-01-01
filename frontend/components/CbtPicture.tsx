"use client";

import { useState } from "react";
import Panel from "@/components/Panel";

/** A question's picture. Pressing it shows it in full, for a small screen. */
export default function CbtPicture({ src, small = false }: { src?: string; small?: boolean }) {
  const [open, setOpen] = useState(false);
  if (!src) return null;
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} aria-label="Make the picture bigger" className="block w-fit max-w-full rounded-lg border border-line bg-white p-1">
        {/* eslint-disable-next-line @next/next/no-img-element -- the picture is already in the page's data */}
        <img src={src} alt="Picture for this question" draggable={false} className={`${small ? "max-h-24" : "max-h-72"} h-auto w-auto max-w-full`} />
      </button>
      {open && (
        <Panel wide title="Picture" onClose={() => setOpen(false)}>
          <div className="overflow-auto">
            {/* eslint-disable-next-line @next/next/no-img-element -- as above */}
            <img src={src} alt="Picture for this question" draggable={false} className="min-w-[36rem] max-w-none sm:w-full sm:min-w-0" />
          </div>
        </Panel>
      )}
    </>
  );
}
