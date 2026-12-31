/** Test times are Nigerian time, whatever the clock of the device says. Nigeria
 *  is one hour ahead of UTC all year. */
const ZONE = "Africa/Lagos";
export const when = (iso: string) => new Date(iso).toLocaleString("en-GB",
  { timeZone: ZONE, weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true });
/** For a date-and-time box. */
export const toBox = (iso: string | null | undefined) => iso ? new Date(Date.parse(iso) + 3_600_000).toISOString().slice(0, 16) : "";
export const fromBox = (typed: string) => typed ? new Date(`${typed}:00+01:00`).toISOString() : null;
