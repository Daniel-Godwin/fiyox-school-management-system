/** What the watch recorded, in words for a teacher. */
const KIND: Record<string, string> = {
  copy: "Tried to copy", cut: "Tried to cut", paste: "Tried to paste", right_click: "Right-clicked", print: "Tried to print",
  screenshot: "Tried to take a screenshot", tab_switch: "Left for another tab or app", blur: "Left for another window",
  closed_page: "Closed the test and came back", second_device: "Tried to open the test on a second device",
  came_back: "Came back", fullscreen_exit: "Closed full screen", split_screen: "Made the test window small", refresh: "Refreshed the page",
  internet_lost: "Internet went off", internet_back: "Internet came back", network_change: "Changed to another internet connection",
  long_press: "Held a finger on the page", page_tools: "Tried to open the browser's tools",
};
const COUNTED = new Set(["copy", "cut", "paste", "right_click", "print", "screenshot", "tab_switch", "blur", "closed_page", "second_device"]);
export const kindLabel = (k: string) => KIND[k] ?? k.replace(/_/g, " ");
export const isWarning = (k: string) => COUNTED.has(k);
