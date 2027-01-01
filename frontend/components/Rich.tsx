import { Fragment, memo, type ReactNode } from "react";

/** Question text with powers, small numbers, fractions and roots, written the
 *  way a teacher can type them: x^2 or x^{n+1}, H_{2}O, {3/4}, √{x + 1}.
 *  Everything else is shown as it was typed. */
export const hasMaths = (t: string) => /\^|_\{|√\{|\{[^{}]*\/[^{}]*/.test(t);

/** Where the bracket that opens at `i` closes. */
function close(t: string, i: number): number {
  let deep = 0;
  for (let j = i; j < t.length; j++) {
    if (t[j] === "{") deep++;
    else if (t[j] === "}" && --deep === 0) return j;
  }
  return -1;
}
/** The / of a fraction, not one inside its own brackets. */
function bar(t: string): number {
  let deep = 0;
  for (let j = 0; j < t.length; j++) {
    if (t[j] === "{") deep++; else if (t[j] === "}") deep--;
    else if (t[j] === "/" && deep === 0) return j;
  }
  return -1;
}

function draw(t: string, depth = 0): ReactNode[] {
  const out: ReactNode[] = [];
  let plain = "";
  const put = (node: ReactNode) => { if (plain) out.push(plain); plain = ""; out.push(<Fragment key={out.length}>{node}</Fragment>); };
  for (let i = 0; i < t.length; i++) {
    const c = t[i], next = t[i + 1];
    if (depth < 6) {
      if ((c === "^" || c === "_" || c === "√") && next === "{") {
        const end = close(t, i + 1);
        if (end > 0) {
          const inner = draw(t.slice(i + 2, end), depth + 1);
          put(c === "^" ? <sup>{inner}</sup> : c === "_" ? <sub>{inner}</sub>
            : <span className="whitespace-nowrap">√<span className="border-t border-current px-0.5">{inner}</span></span>);
          i = end;
          continue;
        }
      }
      if (c === "^" && /[\w)\]}°]/.test(t[i - 1] ?? "")) {        // x^2, 10^-3, x^n
        const m = /^[-+−]?\d+|^[a-z]/i.exec(t.slice(i + 1));
        if (m) { put(<sup>{m[0]}</sup>); i += m[0].length; continue; }
      }
      if (c === "{") {
        const end = close(t, i), body = end > 0 ? t.slice(i + 1, end) : "", at = bar(body);
        if (at > 0 && body.slice(at + 1).trim()) {
          put(<span className="mx-0.5 inline-flex flex-col items-center align-middle text-[0.85em] leading-tight">
            <span className="border-b border-current px-1">{draw(body.slice(0, at).trim(), depth + 1)}</span>
            <span className="sr-only"> over </span>
            <span className="px-1">{draw(body.slice(at + 1).trim(), depth + 1)}</span></span>);
          i = end;
          continue;
        }
      }
    }
    plain += c;
  }
  if (plain) out.push(plain);
  return out;
}

const Rich = memo(function Rich({ text }: { text: string }) {
  return <>{hasMaths(text) ? draw(text) : text}</>;
});
export default Rich;
