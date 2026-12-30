let holds = 0;

/** Keep the page behind a panel or a question still, without the shift where
 *  the scroll bar was. Call what it returns to let go; the last one frees it. */
export function lockPage(): () => void {
  const page = document.documentElement;
  if (holds++ === 0) {
    page.style.paddingRight = `${window.innerWidth - page.clientWidth}px`;
    page.classList.add("asking");
  }
  let held = true;
  return () => {
    if (!held) return;
    held = false;
    if (--holds === 0) { page.classList.remove("asking"); page.style.paddingRight = ""; }
  };
}
