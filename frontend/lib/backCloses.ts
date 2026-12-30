/** A phone's Back button closes the panel that is open instead of leaving the
 *  page. One history entry stands for "a panel is open", however many follow. */
const open: (() => boolean)[] = [];     // each closes its panel; false when it must stay
let entry = false;

function mark() {
  // the router's own state is kept, so it sees the same page
  window.history.pushState({ ...window.history.state, panel: true }, "");
  entry = true;
}
function back() {
  if (!entry) return;
  entry = false;
  const top = open[open.length - 1];
  if (top && !top()) mark();
}

export function backCloses(close: () => boolean): () => void {
  if (open.length === 0) window.addEventListener("popstate", back);
  open.push(close);
  if (!entry) mark();
  return () => {
    open.splice(open.indexOf(close), 1);
    // wait: another panel may be taking this one's place
    setTimeout(() => {
      if (open.length) return;
      window.removeEventListener("popstate", back);
      if (entry && window.history.state?.panel) window.history.back();
      entry = false;
    }, 0);
  };
}
