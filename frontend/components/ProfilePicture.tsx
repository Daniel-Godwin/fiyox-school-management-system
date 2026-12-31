"use client";

import { useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { removePhoto, savePhoto, usePhoto } from "@/lib/photo";
import { ask } from "@/components/Ask";
import Panel from "@/components/Panel";
import { useToast } from "@/components/Toast";

const BOX = 256;      // the round window the picture is placed in, in CSS pixels
const OUT = 512;      // what is sent; the server keeps a smaller one

const failure = (e: unknown, words: string) => (e instanceof ApiError ? e.message : words);

/** Add, change or remove one's own picture. */
export default function ProfilePicture() {
  const photo = usePhoto();
  const toast = useToast();
  const input = useRef<HTMLInputElement>(null);
  const [chosen, setChosen] = useState<HTMLImageElement | null>(null);
  const [busy, setBusy] = useState(false);

  function choose(file: File) {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => setChosen(img);
    img.onerror = () => { URL.revokeObjectURL(url); toast.err("Your phone or computer could not open that picture. Please choose a JPEG or PNG."); };
    img.src = url;
  }
  function close() {
    if (chosen) URL.revokeObjectURL(chosen.src);
    setChosen(null);
  }
  async function save(picture: Blob) {
    setBusy(true);
    try { await savePhoto(picture); toast.ok("Your picture is saved."); close(); }
    catch (e) { toast.err(failure(e, "The picture was not saved. Check your internet connection and try again.")); }
    finally { setBusy(false); }
  }
  async function remove() {
    if (!await ask("Remove your picture?\n\nYour initials will show instead.", { yes: "Remove", danger: true })) return;
    setBusy(true);
    try { await removePhoto(); toast.ok("Your picture was removed."); }
    catch (e) { toast.err(failure(e, "The picture was not removed. Check your internet connection and try again.")); }
    finally { setBusy(false); }
  }

  return (
    <>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" onClick={() => input.current?.click()} disabled={busy}
                className="btn-on-dark btn-sm rounded-lg border">{photo ? "Change picture" : "Add a picture"}</button>
        {photo && <button type="button" onClick={remove} disabled={busy} className="px-2 text-sm text-white/75 underline underline-offset-2 hover:text-white">Remove</button>}
      </div>
      <input ref={input} type="file" accept="image/*" aria-label="Choose a picture of yourself" className="hidden"
             onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) choose(f); }} />
      {chosen && (
        <Panel title="Place your picture" sub="Drag it, and slide to make it larger." onClose={close}>
          <Placer picture={chosen} busy={busy} onSave={save} />
        </Panel>
      )}
    </>
  );
}

function Placer({ picture, busy, onSave }: { picture: HTMLImageElement; busy: boolean; onSave: (b: Blob) => void }) {
  const [zoom, setZoom] = useState(1);
  const [at, setAt] = useState({ x: 0, y: 0 });      // how far the middle has been moved
  const from = useRef<{ px: number; py: number; x: number; y: number } | null>(null);
  const fill = BOX / Math.min(picture.naturalWidth, picture.naturalHeight);
  const w = picture.naturalWidth * fill * zoom, h = picture.naturalHeight * fill * zoom;
  // the window is always covered: no empty corner can be saved
  const held = (x: number, y: number, W = w, H = h) => ({ x: Math.max(-(W - BOX) / 2, Math.min((W - BOX) / 2, x)), y: Math.max(-(H - BOX) / 2, Math.min((H - BOX) / 2, y)) });
  const left = (BOX - w) / 2 + at.x, top = (BOX - h) / 2 + at.y;

  function resize(z: number) {
    const k = z / zoom;
    setZoom(z);
    setAt(held(at.x * k, at.y * k, w * k, h * k));
  }
  function keys(e: React.KeyboardEvent) {
    const d = ({ ArrowLeft: [-8, 0], ArrowRight: [8, 0], ArrowUp: [0, -8], ArrowDown: [0, 8] } as Record<string, number[]>)[e.key];
    if (d) { e.preventDefault(); setAt(held(at.x + d[0], at.y + d[1])); }
  }
  function save() {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = OUT;
    const c = canvas.getContext("2d")!;
    const k = OUT / BOX;
    c.fillStyle = "#fff"; c.fillRect(0, 0, OUT, OUT);
    c.imageSmoothingQuality = "high";
    c.drawImage(picture, left * k, top * k, w * k, h * k);
    canvas.toBlob((b) => { if (b) onSave(b); }, "image/jpeg", 0.88);
  }

  return (
    <div className="flex flex-col items-center gap-4">
      <div tabIndex={0} role="img" aria-label="Your picture. Use the arrow keys to move it." onKeyDown={keys}
           onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); from.current = { px: e.clientX, py: e.clientY, ...at }; }}
           onPointerMove={(e) => { const f = from.current; if (f) setAt(held(f.x + e.clientX - f.px, f.y + e.clientY - f.py)); }}
           onPointerUp={() => { from.current = null; }} onPointerCancel={() => { from.current = null; }}
           className="relative cursor-grab touch-none select-none overflow-hidden rounded-full bg-paper ring-1 ring-line active:cursor-grabbing" style={{ width: BOX, height: BOX }}>
        <img src={picture.src} alt="" draggable={false} className="pointer-events-none absolute max-w-none" style={{ width: w, height: h, left, top }} />
      </div>
      <label className="flex w-64 items-center gap-3 text-sm">
        <span>Size</span>
        <input type="range" min={1} max={3} step={0.01} value={zoom} onChange={(e) => resize(Number(e.target.value))} className="h-11 w-full accent-ink" />
      </label>
      <button type="button" onClick={save} disabled={busy} className="btn-primary w-full sm:w-64">{busy ? "Saving…" : "Save picture"}</button>
    </div>
  );
}
