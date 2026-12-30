import { Skeleton } from "@/components/ui";

/** Grey outlines in the shape of what is coming, so the screen does not jump. */
export function LoadingRows({ rows = 6, label = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-label={label} className="divide-y divide-line rounded-xl border border-line bg-card">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-4 px-4 py-3.5">
          <div className="flex-1 space-y-2">
            <Skeleton className={`h-3.5 ${["w-2/5", "w-1/2", "w-1/3"][i % 3]}`} />
            <Skeleton className="h-3 w-1/4" />
          </div>
          <Skeleton className="h-6 w-16 rounded-full" />
        </div>
      ))}
    </div>
  );
}

export function LoadingCards({ cards = 4 }: { cards?: number }) {
  return (
    <div role="status" aria-label="Loading" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {Array.from({ length: cards }, (_, i) => (
        <div key={i} className="space-y-3 rounded-xl border border-line bg-card p-4">
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-6 w-1/2" />
        </div>
      ))}
    </div>
  );
}

/** A few lines of a card or a panel. */
export function LoadingLines({ lines = 3 }: { lines?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-2.5 py-1">
      {Array.from({ length: lines }, (_, i) => <Skeleton key={i} className={`h-3.5 ${["w-3/4", "w-full", "w-1/2"][i % 3]}`} />)}
    </div>
  );
}

/** A whole screen: its title, its figures and its list. */
export function LoadingPage() {
  return (
    <div className="max-w-5xl space-y-5">
      <div className="space-y-2.5 pt-1">
        <Skeleton className="h-6 w-40" />
        <Skeleton className="h-3.5 w-64 max-w-full" />
      </div>
      <LoadingCards />
      <LoadingRows />
    </div>
  );
}

/** What was asked for did not come. */
export function LoadFailed({ onRetry, what = "this page" }: { onRetry: () => void; what?: string }) {
  return (
    <div role="alert" className="rounded-xl border border-line bg-card p-6 text-center">
      <p className="font-medium">Could not load {what}</p>
      <p className="mt-1 text-sm text-ink-soft">Check your internet connection, then try again.</p>
      <button type="button" onClick={onRetry} className="btn-primary mt-4">Try again</button>
    </div>
  );
}
