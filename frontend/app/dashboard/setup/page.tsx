"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, downloadFile } from "@/lib/api";
import { useToast, useNotice, missing } from "@/components/Toast";
import { BRAND as C } from "@/components/Panels";
import { ProgressRing } from "@/components/Charts";
import { PageHeader, Badge } from "@/components/ui";
import NavIcon from "@/components/NavIcons";
import { ask } from "@/components/Ask";
import Tabs, { useTab } from "@/components/Tabs";
import { LoadFailed, LoadingRows } from "@/components/Loading";

/** The school year and term that a Nigerian school is in today: first from
 *  August, second from January, third from mid-April. */
function thisTerm(d = new Date()) {
  const m = d.getMonth(), y = d.getFullYear() - (m < 7 ? 1 : 0);
  return { session_name: `${y}/${y + 1}`, term: m >= 7 ? "first" : m < 3 || (m === 3 && d.getDate() < 15) ? "second" : "third" };
}

const SECTIONS = [
  ["overview", "Overview"], ["classes", "Classes and subjects"], ["grading", "Grading"],
  ["report", "Report cards"], ["rules", "Rules and numbers"], ["payments", "Payments and SMS"],
] as const;

type Term = {
  id: string; name: string; session: string; is_current: boolean;
  start_date: string | null; end_date: string | null;
  next_term_begins: string | null;
};
type Arm = { id: string; label: string; class_id: string; class_name: string };
type Subject = { id: string; name: string; code: string | null };
type Component = { id: string; name: string; max_score: number; sequence: number };
type SchoolSettings = {
  name: string; address: string | null; state: string | null;
  primary_color: string; principal_name: string | null;
  withhold_results_on_debt: boolean;
  result_approval_required: boolean;
  online_payments_enabled: boolean;
  settlement: string | null;
  settlement_mode: string | null;
  parent_notifications_enabled: boolean;
  rank_nursery_primary: boolean;
  attendance_mode: "full_day" | "split";
  affective_traits: string[];
  psychomotor_traits: string[];
  admission_prefix: string | null;
  admission_pad: number;
  admission_number_preview: string;
  has_logo: boolean; has_signature: boolean; has_stamp: boolean;
  logo_url: string | null;
};

type CommentBankEntry = {
  id: string; text: string; min_average: number; max_average: number;
  audience: "form_teacher" | "principal";
};

export default function SetupPage() {
  const [terms, setTerms] = useState<Term[]>([]);
  const [arms, setArms] = useState<Arm[]>([]);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [components, setComponents] = useState<Component[]>([]);
  const [school, setSchool] = useState<SchoolSettings | null>(null);
  const [admPrefix, setAdmPrefix] = useState("");
  const [admPad, setAdmPad] = useState(3);
  const [newTrait, setNewTrait] = useState("");
  const [newPsy, setNewPsy] = useState("");
  const [gbands, setGbands] = useState<{ grade: string; min: number; remark: string }[]>([]);
  const [gIsWaec, setGIsWaec] = useState(true);
  const [pbands, setPbands] = useState<{ grade: string; min: number; remark: string }[]>([]);
  const [pIsCustom, setPIsCustom] = useState(false);
  const [bank, setBank] = useState<CommentBankEntry[]>([]);
  const [newComment, setNewComment] = useState<{ text: string; min: string; max: string; audience: "form_teacher" | "principal" }>(
    { text: "", min: "0", max: "100", audience: "form_teacher" });
  const [integrations, setIntegrations] = useState<{
    sms: { live: boolean; message: string };
    online_payments: { live: boolean; message: string };
  } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const setNotice = useNotice();
  const [testPhone, setTestPhone] = useState("");
  const toast = useToast();
  const [tab, setTab] = useTab(SECTIONS.map(([t]) => t));
  const [failed, setFailed] = useState(false);

  // quick setup form
  const [qs, setQs] = useState(() => ({
    ...thisTerm(),
    classes: "JSS1, JSS2, JSS3",
    arms: "A",
    subjects: "Mathematics, English Language, Basic Science",
  }));

  // individual adds
  const [newClass, setNewClass] = useState({ name: "", category: "junior" });
  const [newArm, setNewArm] = useState({ class_id: "", name: "" });
  const [newSubject, setNewSubject] = useState({ name: "", code: "" });

  const load = useCallback(async () => {
    try {
      const [t, a, s, c, sc] = await Promise.all([
        api<Term[]>("/api/academics/terms"),
        api<Arm[]>("/api/academics/arms"),
        api<Subject[]>("/api/academics/subjects"),
        api<Component[]>("/api/assessment-components"),
        api<SchoolSettings>("/api/schools/me"),
      ]);
      api<typeof integrations>("/api/notifications/status")
        .then(setIntegrations).catch(() => {});
      setFailed(false);
      setTerms(t); setArms(a); setSubjects(s); setSchool(sc);
      setComponents([...c].sort((x, y) => x.sequence - y.sequence));
    } catch (e) {
      setFailed(true);
      setNotice({
        kind: "err",
        text: e instanceof ApiError && e.status === 403
          ? "Only the school admin can configure the school."
          : "Could not load the school structure.",
      });
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const configured = terms.length > 0;
  const split = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

  async function removeSubject(id: string, name: string) {
    if (!await ask(
      `Remove ${name}?\n\nIt leaves the pick lists, its teacher assignments end, and its timetable lessons are removed. Past results and printed report cards keep the subject.`,
      { yes: "Remove", danger: true })) return;
    setBusy(`sub-${id}`); setNotice(null);
    try {
      const r = await api<{ note: string; assignments_closed: number; lessons_removed: number }>(
        `/api/academics/subjects/${id}`, { method: "DELETE" });
      toast.ok(`${name} removed. ${r.note}`);
      await load();
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "Could not remove the subject.");
    } finally { setBusy(null); }
  }

  async function sendTestSms() {
    setBusy("sms");
    try {
      const r = await api<{ ok: boolean; status: string; provider: string; error: string | null; note: string; sent_to: string; endpoint: string | null }>(
        "/api/notifications/test-sms", {
          method: "POST", body: JSON.stringify({ phone: testPhone.trim() }),
        });
      if (r.provider === "mock") {
        toast.info("SMS is in preview mode — nothing was delivered. Set TERMII_API_KEY to go live.");
      } else if (r.ok) {
        toast.ok(`Message sent to ${r.sent_to}. If it doesn't arrive shortly, your sender ID may still be pending approval.`);
      } else {
        toast.err(`Termii rejected the message (via ${r.endpoint ?? "?"}): ${r.error ?? "unknown error"}`);
      }
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "Could not send the test SMS.");
    } finally { setBusy(null); }
  }

  async function exportSchoolData() {
    setBusy("export");
    try {
      await downloadFile("/api/export/school.xlsx", "fiyox-school-export.xlsx");
      toast.ok("Your export is downloading — one Excel file with all your school's records.");
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "Could not build the export.");
    } finally { setBusy(null); }
  }

  async function uploadAsset(asset: "logo" | "signature" | "stamp", file: File) {
    setBusy(asset); setNotice(null);
    try {
      if (file.size > 300_000) {
        throw new ApiError(413, `That image is ${Math.round(file.size / 1024)} KB — please use one under 300 KB.`);
      }
      const fd = new FormData();
      fd.append("file", file);
      await api(`/api/schools/me/branding/${asset}`, { method: "POST", body: fd });
      setNotice({ kind: "ok", text: `${asset[0].toUpperCase()}${asset.slice(1)} uploaded — it will appear on every report card.` });
      await load();
    } catch (e) {
      // show what actually went wrong, not a generic message
      const detail = e instanceof ApiError
        ? `${e.message} (HTTP ${e.status})`
        : e instanceof Error
          ? e.message
          : "Unknown error";
      setNotice({ kind: "err", text: `Could not upload the ${asset}: ${detail}` });
    } finally { setBusy(null); }
  }

  async function savePrincipal(name: string) {
    setBusy("principal"); setNotice(null);
    try {
      await api("/api/schools/me", {
        method: "PATCH", body: JSON.stringify({ principal_name: name }),
      });
      setNotice({ kind: "ok", text: "Principal's name saved." });
      await load();
    } catch { setNotice({ kind: "err", text: "Could not save the name." }); }
    finally { setBusy(null); }
  }

  useEffect(() => {
    if (school) { setAdmPrefix(school.admission_prefix ?? ""); setAdmPad(school.admission_pad ?? 3); }
  }, [school?.admission_prefix, school?.admission_pad]);  // eslint-disable-line react-hooks/exhaustive-deps

  async function saveAdmissionPattern(prefix: string, pad: number) {
    setBusy("admission"); setNotice(null);
    try {
      await api("/api/schools/me", {
        method: "PATCH", body: JSON.stringify({ admission_prefix: prefix, admission_pad: pad }),
      });
      setNotice({ kind: "ok", text: "Admission number format saved." });
      await load();
    } catch { setNotice({ kind: "err", text: "Could not save the format." }); }
    finally { setBusy(null); }
  }

  async function saveTermDates(termId: string, field: string, value: string) {
    setBusy(`t-${termId}`); setNotice(null);
    try {
      await api(`/api/academics/terms/${termId}`, {
        method: "PATCH", body: JSON.stringify({ [field]: value }),
      });
      setNotice({
        kind: "ok",
        text: field === "next_term_begins"
          ? "Resumption date saved — it now prints on every report card."
          : "Term dates saved.",
      });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not save the date." });
    } finally { setBusy(null); }
  }

  async function toggleOnlinePayments(next: boolean) {
    setBusy("onlinepay"); setNotice(null);
    try {
      await api("/api/schools/me", {
        method: "PATCH", body: JSON.stringify({ online_payments_enabled: next }),
      });
      toast.ok(next
        ? "Online payments switched ON — parents now see a Pay online button."
        : "Online payments switched OFF — parents are asked to pay at the bursary.");
      await load();
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "Could not change the setting.");
    } finally { setBusy(null); }
  }

  const loadBank = useCallback(async () => {
    try { setBank(await api<CommentBankEntry[]>("/api/comment-bank")); }
    catch { /* non-fatal */ }
  }, []);
  useEffect(() => { loadBank(); }, [loadBank]);

  const loadGrading = useCallback(async () => {
    try {
      const g = await api<{
        bands: { grade: string; min: number; remark: string }[]; is_waec: boolean;
        primary_bands: { grade: string; min: number; remark: string }[]; primary_is_custom: boolean;
      }>("/api/schools/me/grading");
      setGbands(g.bands.map((b) => ({ grade: b.grade, min: b.min, remark: b.remark })));
      setGIsWaec(g.is_waec);
      setPbands((g.primary_bands || []).map((b) => ({ grade: b.grade, min: b.min, remark: b.remark })));
      setPIsCustom(g.primary_is_custom);
    } catch { /* non-fatal */ }
  }, []);
  useEffect(() => { loadGrading(); }, [loadGrading]);

  function editBand(i: number, key: "grade" | "min" | "remark", value: string) {
    setGbands((bs) => bs.map((b, j) => j === i
      ? { ...b, [key]: key === "min" ? (Number(value.replace(/[^0-9]/g, "")) || 0) : value }
      : b));
  }
  function addBand() { setGbands((bs) => [...bs, { grade: "", min: 0, remark: "" }]); }
  function removeBand(i: number) { setGbands((bs) => bs.filter((_, j) => j !== i)); }

  function editPBand(i: number, key: "grade" | "min" | "remark", value: string) {
    setPbands((bs) => bs.map((b, j) => j === i
      ? { ...b, [key]: key === "min" ? (Number(value.replace(/[^0-9]/g, "")) || 0) : value }
      : b));
  }
  function addPBand() { setPbands((bs) => [...bs, { grade: "", min: 0, remark: "" }]); }
  function removePBand(i: number) { setPbands((bs) => bs.filter((_, j) => j !== i)); }

  async function resetPrimaryGrading() {
    setBusy("pgrading");
    try {
      await api("/api/schools/me/grading/primary/reset", { method: "POST" });
      await loadGrading();
      toast.ok("Primary grading reset to the default scale.");
    } catch { toast.err("Could not reset the primary grading scale."); }
    finally { setBusy(null); }
  }
  async function savePrimaryGrading() {
    const bands = pbands.map((b) => ({ grade: b.grade.trim(), min: b.min, remark: b.remark.trim() }))
                        .filter((b) => b.grade);
    if (bands.length === 0) { toast.err("Add at least one grade band."); return; }
    const kept = pbands.map((b, i) => ({ ...b, i })).filter((b) => b.grade.trim());
    const last = kept.reduce((a, b) => (b.min < a.min ? b : a));
    const twice = kept.find((b, i) => kept.slice(0, i).some((x) => x.min === b.min));
    if (missing([
      [!!twice, `pband-${twice?.i}`, "Another band starts at this score."],
      [last.min !== 0, `pband-${last.i}`, "The lowest band must start at 0."],
    ])) return;
    setBusy("pgrading");
    try {
      await api("/api/schools/me/grading/primary", { method: "PUT", body: JSON.stringify({ bands }) });
      await loadGrading();
      toast.ok("Primary grading scale saved.");
    } catch (e) { toast.err(e instanceof ApiError ? e.message : "Could not save the primary grading scale."); }
    finally { setBusy(null); }
  }

  async function useWaec() {
    setBusy("grading");
    try {
      await api("/api/schools/me/grading/reset", { method: "POST" });
      await loadGrading();
      toast.ok("Grading set to the WAEC standard.");
    } catch { toast.err("Could not reset the grading system."); }
    finally { setBusy(null); }
  }
  async function saveGrading() {
    const bands = gbands.map((b) => ({ grade: b.grade.trim(), min: b.min, remark: b.remark.trim() }))
                        .filter((b) => b.grade);
    if (bands.length === 0) { toast.err("Add at least one grade band."); return; }
    const kept = gbands.map((b, i) => ({ ...b, i })).filter((b) => b.grade.trim());
    const last = kept.reduce((a, b) => (b.min < a.min ? b : a));
    const twice = kept.find((b, i) => kept.slice(0, i).some((x) => x.min === b.min));
    if (missing([
      [!!twice, `band-${twice?.i}`, "Another band starts at this score."],
      [last.min !== 0, `band-${last.i}`, "The lowest band must start at 0."],
    ])) return;
    setBusy("grading");
    try {
      await api("/api/schools/me/grading", { method: "PUT", body: JSON.stringify({ bands }) });
      await loadGrading();
      toast.ok("Grading system saved.");
    } catch (e) { toast.err(e instanceof ApiError ? e.message : "Could not save the grading system."); }
    finally { setBusy(null); }
  }

  // sorted high -> low with derived upper bound, for display
  const gradingRows = [...gbands.map((b, i) => ({ ...b, i }))].sort((a, b) => b.min - a.min)
    .map((b, idx, arr) => ({ ...b, max: idx === 0 ? 100 : arr[idx - 1].min - 1 }));
  const primaryRows = [...pbands.map((b, i) => ({ ...b, i }))].sort((a, b) => b.min - a.min)
    .map((b, idx, arr) => ({ ...b, max: idx === 0 ? 100 : arr[idx - 1].min - 1 }));

  async function saveTraits(next: string[]) {
    setBusy("traits");
    try {
      await api("/api/schools/me", { method: "PATCH",
        body: JSON.stringify({ affective_traits: next }) });
      await load();
    } catch {
      toast.err("Could not save the traits.");
    } finally { setBusy(null); }
  }
  function addTrait() {
    const t = newTrait.trim();
    if (!t || !school) return;
    if (school.affective_traits.some((x) => x.toLowerCase() === t.toLowerCase())) {
      missing([[true, "trait", "That trait is already in the list."]]); return;
    }
    setNewTrait("");
    saveTraits([...school.affective_traits, t]);
  }
  function removeTrait(t: string) {
    if (!school) return;
    saveTraits(school.affective_traits.filter((x) => x !== t));
  }

  async function savePsy(next: string[]) {
    setBusy("psy");
    try {
      await api("/api/schools/me", { method: "PATCH",
        body: JSON.stringify({ psychomotor_traits: next }) });
      await load();
    } catch { toast.err("Could not save the skills."); }
    finally { setBusy(null); }
  }
  function addPsy() {
    const t = newPsy.trim();
    if (!t || !school) return;
    if (school.psychomotor_traits.some((x) => x.toLowerCase() === t.toLowerCase())) {
      missing([[true, "skill", "That skill is already in the list."]]); return;
    }
    setNewPsy("");
    savePsy([...school.psychomotor_traits, t]);
  }
  function removePsy(t: string) {
    if (!school) return;
    savePsy(school.psychomotor_traits.filter((x) => x !== t));
  }

  async function addComment() {
    const text = newComment.text.trim();
    const min = Number(newComment.min), max = Number(newComment.max);
    if (missing([
      [!text, "comment", "Enter the comment."],
      [!(min >= 0 && min <= 100), "comment-min", "Enter 0 to 100."],
      [!(max >= min && max <= 100), "comment-max", "Enter a number from the lower one to 100."],
    ])) return;
    setBusy("comment");
    try {
      await api("/api/comment-bank", { method: "POST", body: JSON.stringify({
        text, min_average: min, max_average: max, audience: newComment.audience }) });
      setNewComment({ text: "", min: "0", max: "100", audience: newComment.audience });
      await loadBank();
      toast.ok("Comment added to the bank.");
    } catch {
      toast.err("Could not add the comment.");
    } finally { setBusy(null); }
  }
  async function deleteComment(id: string) {
    setBusy(`c-${id}`);
    try {
      await api(`/api/comment-bank/${id}`, { method: "DELETE" });
      await loadBank();
    } catch {
      toast.err("Could not remove the comment.");
    } finally { setBusy(null); }
  }

  async function toggleApproval(next: boolean) {
    setBusy("approval"); setNotice(null);
    try {
      await api("/api/schools/me", {
        method: "PATCH",
        body: JSON.stringify({ result_approval_required: next }),
      });
      setNotice({
        kind: "ok",
        text: next
          ? "Result approval is ON — results now need the principal's approval before publishing."
          : "Result approval is OFF — an admin publishes results directly.",
      });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not change the setting." });
    } finally { setBusy(null); }
  }

  async function toggleWithhold(next: boolean) {
    setBusy("withhold"); setNotice(null);
    try {
      await api("/api/schools/me", {
        method: "PATCH",
        body: JSON.stringify({ withhold_results_on_debt: next }),
      });
      setNotice({
        kind: "ok",
        text: next
          ? "Results are now withheld from parents who owe for the term or an earlier one."
          : "Withholding is off — parents can see published results regardless of fees.",
      });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not save the policy." });
    } finally { setBusy(null); }
  }

  async function toggleParentNotifications(next: boolean) {
    setBusy("parentnotif"); setNotice(null);
    try {
      await api("/api/schools/me", {
        method: "PATCH",
        body: JSON.stringify({ parent_notifications_enabled: next }),
      });
      setNotice({
        kind: "ok",
        text: next
          ? "Parent notifications are ON — a parent is messaged when a result is published or a payment is recorded."
          : "Parent notifications are OFF — results and payments are no longer announced to parents automatically.",
      });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not change the setting." });
    } finally { setBusy(null); }
  }

  async function toggleRankLower(next: boolean) {
    setBusy("ranklower"); setNotice(null);
    try {
      await api("/api/schools/me", {
        method: "PATCH",
        body: JSON.stringify({ rank_nursery_primary: next }),
      });
      setNotice({
        kind: "ok",
        text: next
          ? "Nursery & primary report cards will show class positions."
          : "Nursery & primary report cards will show grades and remarks without class positions.",
      });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not change the setting." });
    } finally { setBusy(null); }
  }

  async function setAttendanceMode(next: "full_day" | "split") {
    setBusy("attmode"); setNotice(null);
    try {
      await api("/api/schools/me", {
        method: "PATCH",
        body: JSON.stringify({ attendance_mode: next }),
      });
      setNotice({
        kind: "ok",
        text: next === "split"
          ? "The register opens in Split mode — separate morning and afternoon roll calls."
          : "The register opens in Full day mode — one call marks both sessions.",
      });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not change the setting." });
    } finally { setBusy(null); }
  }

  async function runQuickSetup() {
    setBusy("quick"); setNotice(null);
    try {
      const res = await api<{ classes: string[]; subjects: string[] }>(
        "/api/academics/quick-setup", {
          method: "POST",
          body: JSON.stringify({
            session_name: qs.session_name.trim(),
            term: qs.term,
            classes: split(qs.classes),
            arms: split(qs.arms),
            subjects: split(qs.subjects),
            with_default_components: true,
          }),
        });
      setNotice({
        kind: "ok",
        text: `School configured — ${res.classes.length} classes, ${res.subjects.length} subjects, and the standard CA/Exam columns. You can now admit students.`,
      });
      await load();
    } catch (e) {
      setNotice({
        kind: "err",
        text: e instanceof ApiError ? e.message : "Setup failed.",
      });
    } finally { setBusy(null); }
  }

  async function addClass() {
    if (missing([[!newClass.name.trim(), "class-name", "Name the class, e.g. SS1."]])) return;
    setBusy("class"); setNotice(null);
    try {
      await api("/api/academics/classes", {
        method: "POST",
        body: JSON.stringify({ name: newClass.name.trim(), category: newClass.category }),
      });
      setNewClass({ name: "", category: newClass.category });
      setNotice({ kind: "ok", text: `${newClass.name.trim()} added.` });
      await load();
    } catch { setNotice({ kind: "err", text: "Could not add the class." }); }
    finally { setBusy(null); }
  }

  async function addArm() {
    if (missing([
      [!newArm.class_id, "arm-class", "Pick a class."],
      [!newArm.name.trim(), "arm-name", "Name the arm, e.g. B."],
    ])) return;
    setBusy("arm"); setNotice(null);
    try {
      await api("/api/academics/arms", {
        method: "POST",
        body: JSON.stringify({ class_id: newArm.class_id, name: newArm.name.trim() }),
      });
      setNewArm({ class_id: "", name: "" });
      setNotice({ kind: "ok", text: `${classes.find((c) => c.id === newArm.class_id)?.name ?? "Class"} ${newArm.name.trim()} added.` });
      await load();
    } catch { setNotice({ kind: "err", text: "Could not add the arm." }); }
    finally { setBusy(null); }
  }

  async function closeArm(armId: string, label: string) {
    setBusy(`arm-${armId}`); setNotice(null);
    try {
      await api(`/api/academics/arms/${armId}`, { method: "DELETE" });
      setNotice({ kind: "ok", text: `${label} closed.` });
      await load();
    } catch (e) {
      setNotice({
        kind: "err",
        text: e instanceof ApiError
          ? e.message      // e.g. "3 student(s) are still in this arm. Move them first."
          : "Could not close the arm.",
      });
    } finally { setBusy(null); }
  }

  async function addSubject() {
    if (missing([[!newSubject.name.trim(), "subject-name", "Name the subject."]])) return;
    setBusy("subject"); setNotice(null);
    try {
      await api("/api/academics/subjects", {
        method: "POST",
        body: JSON.stringify({ name: newSubject.name.trim(),
                               code: newSubject.code.trim() || null }),
      });
      setNewSubject({ name: "", code: "" });
      setNotice({ kind: "ok", text: `${newSubject.name.trim()} added.` });
      await load();
    } catch { setNotice({ kind: "err", text: "Could not add the subject." }); }
    finally { setBusy(null); }
  }

  // unique classes from arms
  const classes = Array.from(
    new Map(arms.map((a) => [a.class_id, a.class_name])).entries(),
  ).map(([id, name]) => ({ id, name }));

  return (
    <div className="space-y-6">
      <PageHeader icon={<NavIcon name="setup" className="h-5 w-5" />}
        title="School setup"
        subtitle="Done once. Everything else in Fiyox depends on it." />

      <Tabs label="Parts of the setup" value={tab} onChange={setTab} tabs={SECTIONS} />

      {!school ? (failed ? <LoadFailed what="the school setup" onRetry={load} /> : <><LoadingRows rows={4} /><LoadingRows rows={3} /></>) : <>
      {tab === "overview" && <>
      {/* setup readiness */}
      {(() => {
        const items = [
          { label: "Terms & session", done: terms.length > 0, at: "classes" },
          { label: "Classes & arms", done: arms.length > 0, at: "classes" },
          { label: "Subjects", done: subjects.length > 0, at: "classes" },
          { label: "Score columns", done: components.length > 0, at: "classes" },
          { label: "Grading scale", done: gbands.length > 0, at: "grading" },
          { label: "Admission number format", done: !!admPrefix.trim(), at: "rules" },
        ] as const;
        const done = items.filter((i) => i.done).length;
        const pct = Math.round((done / items.length) * 100);
        return (
          <div className="rounded-xl border border-line bg-card p-5 flex flex-col sm:flex-row items-center gap-6 fiyox-rise">
            <ProgressRing value={pct} sub={pct === 100 ? "ready" : "set up"} label={`${done} of ${items.length} essentials`}
                          color={pct === 100 ? C.ledger : C.brass} size={128} />
            <ul className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1.5 text-sm w-full">
              {items.map((i) => (
                <li key={i.label} className="flex items-center gap-2">
                  <span className="grid h-5 w-5 place-items-center rounded-full text-xs shrink-0"
                        style={{ background: i.done ? C.ledger : "var(--color-line,#e5e7eb)",
                                 color: i.done ? "#fff" : "var(--color-ink-soft,#274264)" }}>
                    {i.done ? "✓" : "–"}
                  </span>
                  <button type="button" onClick={() => setTab(i.at)} className="text-left underline decoration-ink/25 underline-offset-2 hover:decoration-ink">{i.label}</button>
                </li>
              ))}
            </ul>
          </div>
        );
      })()}


      {!configured && (
        <section className="rounded-lg border border-brass bg-brass/10 p-4 space-y-3">
          <div>
            <p className="font-medium">Quick setup</p>
            <p className="text-sm text-ink-soft">
              This school has no academic structure yet. One click creates the
              session, current term, classes with arms, subjects, and the standard
              Nigerian CA/Exam columns (Test 1, Test 2, Assignment /10 each + Exam /70).
            </p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">Session</span>
              <input value={qs.session_name}
                     onChange={(e) => setQs({ ...qs, session_name: e.target.value })}
                     className="w-full rounded border border-line px-2 py-1.5 text-sm bg-white" />
            </label>
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">Current term</span>
              <select value={qs.term} onChange={(e) => setQs({ ...qs, term: e.target.value })}
                      className="w-full rounded border border-line px-2 py-1.5 text-sm bg-white">
                <option value="first">First</option>
                <option value="second">Second</option>
                <option value="third">Third</option>
              </select>
            </label>
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">Classes (comma separated)</span>
              <input value={qs.classes}
                     onChange={(e) => setQs({ ...qs, classes: e.target.value })}
                     className="w-full rounded border border-line px-2 py-1.5 text-sm bg-white" />
            </label>
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">Arms per class</span>
              <input value={qs.arms}
                     onChange={(e) => setQs({ ...qs, arms: e.target.value })}
                     className="w-full rounded border border-line px-2 py-1.5 text-sm bg-white" />
            </label>
            <label className="block sm:col-span-2">
              <span className="block text-xs text-ink-soft mb-1">Subjects (comma separated)</span>
              <input value={qs.subjects}
                     onChange={(e) => setQs({ ...qs, subjects: e.target.value })}
                     className="w-full rounded border border-line px-2 py-1.5 text-sm bg-white" />
            </label>
          </div>
          <button onClick={runQuickSetup} disabled={busy !== null}
                  className="btn-primary">
            {busy === "quick" ? "Setting up…" : "Set up my school"}
          </button>
        </section>
      )}

      {/* the school's data belongs to the school */}
      <section className="rounded-lg border border-line bg-card p-4 space-y-2">
        <p className="text-sm font-medium">Your data</p>
        <p className="text-xs text-ink-soft">
          Download everything — students, guardians, staff, results, subject
          scores, invoices, payments, expenses, salaries and attendance — as one Excel workbook.
          Your school&apos;s records belong to your school, and you can take them
          with you at any time.
        </p>
        <button onClick={exportSchoolData} disabled={busy !== null}
                className="btn-secondary">
          {busy === "export" ? "Preparing…" : "Download full export (.xlsx)"}
        </button>
      </section>
      </>}

      {tab === "classes" && <>
      {/* current structure */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <section className="rounded-lg border border-line bg-card p-4">
          <p className="text-sm font-medium mb-2">Terms</p>
          {terms.length === 0 ? (
            <p className="text-sm text-ink-soft">None yet.</p>
          ) : (
            <ul className="text-sm space-y-3">
              {terms.map((t) => (
                <li key={t.id} className="space-y-1.5">
                  <div>
                    {t.name} term · {t.session}{" "}
                    {t.is_current && (
                      <Badge tone="success">current</Badge>
                    )}
                  </div>
                  <div className="flex flex-wrap items-end gap-3">
                    {([
                      { key: "start_date", label: "Term starts", value: t.start_date },
                      { key: "end_date", label: "Term ends", value: t.end_date },
                      { key: "next_term_begins", label: "Next term begins", value: t.next_term_begins },
                    ]).map((f) => (
                      <label key={f.key} className="block">
                        <span className="block text-xs text-ink-soft mb-0.5">
                          {f.label}
                          {f.key === "next_term_begins" && (
                            <span className="text-brass-ink"> (on report card)</span>
                          )}
                        </span>
                        <input
                          type="date"
                          defaultValue={f.value ?? ""}
                          disabled={busy !== null}
                          onChange={(e) => {
                            if (e.target.value) saveTermDates(t.id, f.key, e.target.value);
                          }}
                          className="rounded border border-line px-2 py-1 text-sm bg-white"
                        />
                      </label>
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rounded-lg border border-line bg-card p-4">
          <p className="text-sm font-medium mb-2">Score columns</p>
          {components.length === 0 ? (
            <p className="text-sm text-ink-soft">None yet.</p>
          ) : (
            <p className="text-sm">
              {components.map((c) => `${c.name} /${c.max_score}`).join(" · ")}
              <span className="text-ink-soft">
                {" "}(total {components.reduce((s, c) => s + c.max_score, 0)})
              </span>
            </p>
          )}
        </section>

        <section className="rounded-lg border border-line bg-card p-4 space-y-3">
          <p className="text-sm font-medium">Classes &amp; arms</p>
          {arms.length === 0 ? (
            <p className="text-sm text-ink-soft">None yet.</p>
          ) : (
            <>
              <div className="flex flex-wrap gap-1.5">
                {arms.map((a) => (
                  <span key={a.id}
                        className="inline-flex items-center gap-1.5 rounded-full border border-line bg-paper px-3 py-1 text-xs">
                    {a.label}
                    <button
                      onClick={async () => {
                        if (await ask(`Close ${a.label}?\n\nThis is refused if students are still in it.`, { yes: "Close class", danger: true }))
                          closeArm(a.id, a.label);
                      }}
                      disabled={busy !== null}
                      aria-label={`Close ${a.label}`}
                      className="text-ink-soft hover:text-sanction disabled:opacity-40"
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
              <p className="text-xs text-ink-soft">
                Closing an arm is refused while students are in it — move them to
                another arm first, so results and invoices are never orphaned.
              </p>
            </>
          )}
          <div className="flex flex-wrap items-end gap-2 pt-1">
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">New class</span>
              <input data-field="class-name" value={newClass.name} placeholder="SS1"
                     onChange={(e) => setNewClass({ ...newClass, name: e.target.value })}
                     className="w-24 rounded border border-line px-2 py-1.5 text-sm" />
            </label>
            <select value={newClass.category}
                    onChange={(e) => setNewClass({ ...newClass, category: e.target.value })}
                    className="rounded border border-line px-2 py-1.5 text-sm bg-white">
              <option value="nursery">Nursery / KG</option>
              <option value="primary">Primary</option>
              <option value="junior">Junior (JSS)</option>
              <option value="senior">Senior (SS)</option>
            </select>
            <button onClick={addClass} disabled={busy !== null}
                    className="btn-secondary btn-sm">
              {busy === "class" ? "Adding…" : "Add class"}
            </button>
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">New arm in</span>
              <select data-field="arm-class" value={newArm.class_id}
                      onChange={(e) => setNewArm({ ...newArm, class_id: e.target.value })}
                      className="rounded border border-line px-2 py-1.5 text-sm bg-white">
                <option value="">Class…</option>
                {classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </label>
            <input data-field="arm-name" value={newArm.name} placeholder="B"
                   onChange={(e) => setNewArm({ ...newArm, name: e.target.value })}
                   className="w-20 rounded border border-line px-2 py-1.5 text-sm" />
            <button onClick={addArm} disabled={busy !== null}
                    className="btn-secondary btn-sm">
              {busy === "arm" ? "Adding…" : "Add arm"}
            </button>
          </div>
        </section>

        <section className="rounded-lg border border-line bg-card p-4 space-y-3">
          <p className="text-sm font-medium">Subjects</p>
          {subjects.length === 0 ? (
            <p className="text-sm text-ink-soft">None yet.</p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {subjects.map((s) => (
                <span key={s.id}
                      className="inline-flex items-center gap-1.5 rounded-full border border-line bg-paper px-3 py-1 text-xs">
                  {s.name}{s.code ? ` (${s.code})` : ""}
                  <button onClick={() => removeSubject(s.id, s.name)} disabled={busy !== null}
                          aria-label={`Remove ${s.name}`}
                          className="text-ink-soft hover:text-sanction disabled:opacity-40">
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
          <div className="flex flex-wrap items-end gap-2 pt-1">
            <input data-field="subject-name" value={newSubject.name} placeholder="Civic Education"
                   onChange={(e) => setNewSubject({ ...newSubject, name: e.target.value })}
                   className="rounded border border-line px-2 py-1.5 text-sm" />
            <input value={newSubject.code} placeholder="CIV"
                   onChange={(e) => setNewSubject({ ...newSubject, code: e.target.value })}
                   className="w-20 rounded border border-line px-2 py-1.5 text-sm" />
            <button onClick={addSubject} disabled={busy !== null}
                    className="btn-secondary btn-sm">
              {busy === "subject" ? "Adding…" : "Add subject"}
            </button>
          </div>
        </section>
      </div>
      </>}

      {tab === "grading" && <>
      {/* grading system */}
      {school && (
        <section className="rounded-lg border border-line bg-card p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
            <p className="text-sm font-medium">Grading system</p>
            <span className={`text-xs rounded-full px-2.5 py-0.5 ${gIsWaec ? "bg-ledger/10 text-ledger" : "bg-brass/15 text-brass-ink"}`}>
              {gIsWaec ? "WAEC standard" : "Custom"}
            </span>
          </div>
          <p className="text-xs text-ink-soft mb-3">
            The grade each score earns on report cards and results. Use the WAEC
            standard, or set your school&apos;s own bands. Each band&apos;s range runs from
            its start score up to the next band — the lowest must start at 0. Changing
            this applies to results the next time they are computed.
          </p>

          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="table-premium w-full text-sm">
              <thead>
                <tr className="bg-ink text-white text-left">
                  <th className="px-3 py-2 font-medium">Grade</th>
                  <th className="px-3 py-2 font-medium">From (%)</th>
                  <th className="px-3 py-2 font-medium">Range</th>
                  <th className="px-3 py-2 font-medium">Remark</th>
                  <th className="px-2 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {gradingRows.map((b) => (
                  <tr key={b.i} className="border-t border-line">
                    <td className="px-3 py-1.5">
                      <input value={b.grade} onChange={(e) => editBand(b.i, "grade", e.target.value)}
                             placeholder="A1" maxLength={6}
                             className="w-16 rounded border border-line px-2 py-1 text-sm" />
                    </td>
                    <td className="px-3 py-1.5">
                      <input data-field={`band-${b.i}`} value={String(b.min)} onChange={(e) => editBand(b.i, "min", e.target.value)}
                             inputMode="numeric"
                             className="w-16 rounded border border-line px-2 py-1 text-sm tabular" />
                    </td>
                    <td className="px-3 py-1.5 tabular text-ink-soft">{b.min}–{b.max}</td>
                    <td className="px-3 py-1.5">
                      <input value={b.remark} onChange={(e) => editBand(b.i, "remark", e.target.value)}
                             placeholder="e.g. Credit" maxLength={40}
                             className="w-full min-w-[7rem] rounded border border-line px-2 py-1 text-sm" />
                    </td>
                    <td className="px-2 py-1.5 text-right">
                      <button onClick={() => removeBand(b.i)} aria-label={`Remove ${b.grade}`}
                              className="text-sanction text-xs hover:underline">Remove</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button onClick={addBand} className="btn-secondary btn-sm">+ Add band</button>
            <button onClick={saveGrading} disabled={busy === "grading"}
                    className="btn-primary btn-sm">
              {busy === "grading" ? "Saving…" : "Save grading system"}
            </button>
            {!gIsWaec && (
              <button onClick={useWaec} disabled={busy === "grading"}
                      className="btn-secondary btn-sm">
                Reset to WAEC standard
              </button>
            )}
          </div>
        </section>
      )}

      {/* primary & nursery grading */}
      {school && (
        <section className="rounded-lg border border-line bg-card p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
            <p className="text-sm font-medium">Primary &amp; nursery grading</p>
            <span className={`text-xs rounded-full px-2.5 py-0.5 ${pIsCustom ? "bg-brass/15 text-brass-ink" : "bg-ledger/10 text-ledger"}`}>
              {pIsCustom ? "Custom" : "Default scale"}
            </span>
          </div>
          <p className="text-xs text-ink-soft mb-3">
            Nursery and primary classes are graded on this simpler scale (e.g. A–F
            with descriptive remarks) instead of the WAEC codes above — secondary
            classes keep the WAEC scale. Changing this applies the next time results
            are computed.
          </p>

          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="table-premium w-full text-sm">
              <thead>
                <tr className="bg-ink text-white text-left">
                  <th className="px-3 py-2 font-medium">Grade</th>
                  <th className="px-3 py-2 font-medium">From (%)</th>
                  <th className="px-3 py-2 font-medium">Range</th>
                  <th className="px-3 py-2 font-medium">Remark</th>
                  <th className="px-2 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {primaryRows.map((b) => (
                  <tr key={b.i} className="border-t border-line">
                    <td className="px-3 py-1.5">
                      <input value={b.grade} onChange={(e) => editPBand(b.i, "grade", e.target.value)}
                             placeholder="A" maxLength={6}
                             className="w-16 rounded border border-line px-2 py-1 text-sm" />
                    </td>
                    <td className="px-3 py-1.5">
                      <input data-field={`pband-${b.i}`} value={String(b.min)} onChange={(e) => editPBand(b.i, "min", e.target.value)}
                             inputMode="numeric"
                             className="w-16 rounded border border-line px-2 py-1 text-sm tabular" />
                    </td>
                    <td className="px-3 py-1.5 tabular text-ink-soft">{b.min}–{b.max}</td>
                    <td className="px-3 py-1.5">
                      <input value={b.remark} onChange={(e) => editPBand(b.i, "remark", e.target.value)}
                             placeholder="e.g. Very Good" maxLength={40}
                             className="w-full min-w-[7rem] rounded border border-line px-2 py-1 text-sm" />
                    </td>
                    <td className="px-2 py-1.5 text-right">
                      <button onClick={() => removePBand(b.i)} aria-label={`Remove ${b.grade}`}
                              className="text-sanction text-xs hover:underline">Remove</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button onClick={addPBand} className="btn-secondary btn-sm">+ Add band</button>
            <button onClick={savePrimaryGrading} disabled={busy === "pgrading"}
                    className="btn-primary btn-sm">
              {busy === "pgrading" ? "Saving…" : "Save primary scale"}
            </button>
            {pIsCustom && (
              <button onClick={resetPrimaryGrading} disabled={busy === "pgrading"}
                      className="btn-secondary btn-sm">
                Reset to default scale
              </button>
            )}
          </div>
        </section>
      )}
      </>}

      {tab === "report" && <>
      {/* branding */}
      {school && (
        <section className="rounded-lg border border-line bg-card p-4 space-y-3">
          <div>
            <p className="text-sm font-medium">Report card branding</p>
            <p className="text-xs text-ink-soft">
              The crest, the principal&apos;s signature and the school stamp are
              printed on every report card. PNG or JPEG, under 300 KB.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            {([
              { key: "logo" as const, label: "School crest / logo", has: school.has_logo },
              { key: "signature" as const, label: "Principal's signature", has: school.has_signature },
              { key: "stamp" as const, label: "School stamp", has: school.has_stamp },
            ]).map((a) => (
              <div key={a.key} className="rounded-md border border-line bg-paper p-3">
                <p className="text-xs font-medium mb-1">{a.label}</p>
                <p className={`text-xs mb-2 ${a.has ? "text-ledger" : "text-ink-soft"}`}>
                  {a.has ? "Uploaded ✓" : "Not set"}
                </p>
                <input
                  type="file"
                  accept="image/png,image/jpeg"
                  disabled={busy !== null}
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) uploadAsset(a.key, f);
                    e.target.value = "";
                  }}
                  className="block w-full text-xs file:mr-2 file:rounded file:border-0 file:bg-ink file:px-2 file:py-1 file:text-white file:text-xs"
                />
                {busy === a.key && <p className="text-xs text-ink-soft mt-1">Uploading…</p>}
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-end gap-2">
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">Principal&apos;s name (printed under the signature)</span>
              <input
                defaultValue={school.principal_name ?? ""}
                placeholder="Rev. J. A. Danjuma"
                onBlur={(e) => {
                  const v = e.target.value.trim();
                  if (v && v !== (school.principal_name ?? "")) savePrincipal(v);
                }}
                className="w-64 rounded border border-line px-2 py-1.5 text-sm"
              />
            </label>
            <span className="text-xs text-ink-soft pb-2">Saves when you click away.</span>
          </div>
        </section>
      )}

      {/* affective (character) traits */}
      {school && (
        <section className="rounded-lg border border-line bg-card p-4">
          <p className="text-sm font-medium mb-1">Affective traits — character (report card)</p>
          <p className="text-xs text-ink-soft mb-3">
            Character traits your school rates 1–5 on the report card (e.g.
            Punctuality, Neatness, Honesty). Form teachers rate a whole class at
            once from the Results page.
          </p>
          <div className="flex flex-wrap gap-1.5 mb-3">
            {school.affective_traits.length === 0 ? (
              <span className="text-xs text-ink-soft">None yet — add your first trait below.</span>
            ) : school.affective_traits.map((t) => (
              <span key={t} className="inline-flex items-center gap-1.5 rounded-full border border-line bg-paper px-3 py-1 text-xs">
                {t}
                <button onClick={() => removeTrait(t)} disabled={busy !== null}
                        aria-label={`Remove ${t}`}
                        className="text-ink-soft hover:text-sanction disabled:opacity-40">×</button>
              </span>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input data-field="trait" value={newTrait} placeholder="e.g. Punctuality"
                   onChange={(e) => setNewTrait(e.target.value)}
                   onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addTrait(); } }}
                   className="rounded border border-line px-2 py-1.5 text-sm" />
            <button onClick={addTrait} disabled={busy !== null || !newTrait.trim()}
                    className="btn-secondary btn-sm">
              {busy === "traits" ? "Saving…" : "Add trait"}
            </button>
          </div>
        </section>
      )}

      {/* psychomotor skills */}
      {school && (
        <section className="rounded-lg border border-line bg-card p-4">
          <p className="text-sm font-medium mb-1">Psychomotor skills (report card)</p>
          <p className="text-xs text-ink-soft mb-3">
            Practical skills your school rates 1–5 on the report card (e.g.
            Handwriting, Sports, Drawing, Handling tools). These print as a
            separate row from the character traits.
          </p>
          <div className="flex flex-wrap gap-1.5 mb-3">
            {school.psychomotor_traits.length === 0 ? (
              <span className="text-xs text-ink-soft">None yet — add your first skill below.</span>
            ) : school.psychomotor_traits.map((t) => (
              <span key={t} className="inline-flex items-center gap-1.5 rounded-full border border-line bg-paper px-3 py-1 text-xs">
                {t}
                <button onClick={() => removePsy(t)} disabled={busy !== null}
                        aria-label={`Remove ${t}`}
                        className="text-ink-soft hover:text-sanction disabled:opacity-40">×</button>
              </span>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input data-field="skill" value={newPsy} placeholder="e.g. Handwriting"
                   onChange={(e) => setNewPsy(e.target.value)}
                   onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addPsy(); } }}
                   className="rounded border border-line px-2 py-1.5 text-sm" />
            <button onClick={addPsy} disabled={busy !== null || !newPsy.trim()}
                    className="btn-secondary btn-sm">
              {busy === "psy" ? "Saving…" : "Add skill"}
            </button>
          </div>
        </section>
      )}

      {/* comment bank */}
      {school && (
        <section className="rounded-lg border border-line bg-card p-4">
          <p className="text-sm font-medium mb-1">Comment bank</p>
          <p className="text-xs text-ink-soft mb-3">
            Reusable report-card comments, each tied to an average range. When a
            teacher writes a comment, Fiyox suggests the ones that fit the
            student&apos;s average. Audience is whose comment line it fills.
          </p>

          {bank.length > 0 && (
            <div className="overflow-x-auto rounded-lg border border-line mb-3">
              <table className="table-premium min-w-[520px] w-full text-sm">
                <thead>
                  <tr className="bg-paper text-left text-xs text-ink-soft">
                    <th className="px-3 py-1.5 font-medium">Comment</th>
                    <th className="px-3 py-1.5 font-medium">For average</th>
                    <th className="px-3 py-1.5 font-medium">Audience</th>
                    <th className="px-3 py-1.5"></th>
                  </tr>
                </thead>
                <tbody>
                  {bank.map((c) => (
                    <tr key={c.id} className="border-t border-line">
                      <td className="px-3 py-1.5">{c.text}</td>
                      <td className="px-3 py-1.5 tabular whitespace-nowrap">{c.min_average}–{c.max_average}%</td>
                      <td className="px-3 py-1.5 text-xs">{c.audience === "principal" ? "Principal" : "Form teacher"}</td>
                      <td className="px-3 py-1.5 text-right">
                        <button onClick={() => deleteComment(c.id)} disabled={busy !== null}
                                className="text-xs text-sanction underline underline-offset-2 hover:opacity-70 disabled:opacity-40">
                          {busy === `c-${c.id}` ? "…" : "Remove"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-[1fr_auto_auto_auto] gap-2 items-end">
            <input data-field="comment" value={newComment.text} placeholder="A hardworking and focused student."
                   onChange={(e) => setNewComment({ ...newComment, text: e.target.value })}
                   className="rounded border border-line px-2 py-1.5 text-sm" />
            <input data-field="comment-min" value={newComment.min} type="number" min={0} max={100} aria-label="Minimum average"
                   onChange={(e) => setNewComment({ ...newComment, min: e.target.value })}
                   className="w-20 rounded border border-line px-2 py-1.5 text-sm" />
            <input data-field="comment-max" value={newComment.max} type="number" min={0} max={100} aria-label="Maximum average"
                   onChange={(e) => setNewComment({ ...newComment, max: e.target.value })}
                   className="w-20 rounded border border-line px-2 py-1.5 text-sm" />
            <select value={newComment.audience}
                    onChange={(e) => setNewComment({ ...newComment, audience: e.target.value as "form_teacher" | "principal" })}
                    className="rounded border border-line px-2 py-1.5 text-sm">
              <option value="form_teacher">Form teacher</option>
              <option value="principal">Principal</option>
            </select>
          </div>
          <button onClick={addComment} disabled={busy !== null}
                  className="mt-2 btn-secondary btn-sm">
            {busy === "comment" ? "Adding…" : "Add comment"}
          </button>
        </section>
      )}
      </>}

      {tab === "rules" && <>
      {/* admission numbers */}
      {school && (
        <section className="rounded-lg border border-line bg-card p-4">
          <p className="text-sm font-medium">Admission numbers</p>
          <p className="text-xs text-ink-soft mt-1 mb-3">
            New students are given an admission number automatically when you enrol them. Set your
            school&apos;s format here — a prefix and the number of digits.
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">Prefix</span>
              <input value={admPrefix} onChange={(e) => setAdmPrefix(e.target.value.toUpperCase())}
                     placeholder="e.g. FAD" maxLength={12}
                     className="w-28 rounded border border-line px-2 py-1.5 text-sm" />
            </label>
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">Digits</span>
              <select value={admPad} onChange={(e) => setAdmPad(Number(e.target.value))}
                      className="rounded border border-line px-2 py-1.5 text-sm">
                {[2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} ({String(1).padStart(n, "0")})</option>)}
              </select>
            </label>
            <div className="pb-1">
              <span className="block text-xs text-ink-soft mb-1">Next will look like</span>
              <span className="tabular font-semibold">
                {`${(admPrefix.trim() || school.admission_number_preview.split("/")[0])}/${new Date().getFullYear() % 100}/${String(1).padStart(admPad, "0")}`}
              </span>
            </div>
            <button onClick={() => saveAdmissionPattern(admPrefix.trim(), admPad)}
                    disabled={busy === "admission"}
                    className="btn-primary">
              {busy === "admission" ? "Saving…" : "Save format"}
            </button>
          </div>
          <p className="text-xs text-ink-soft mt-2">
            Leave the prefix blank to use your school&apos;s initials. The year updates automatically each session.
          </p>
        </section>
      )}

      {/* policies */}
      {school && (
        <section className="rounded-lg border border-line bg-card p-4">
          <p className="text-sm font-medium mb-2">Policies</p>
          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={school.withhold_results_on_debt}
              disabled={busy !== null}
              onChange={(e) => toggleWithhold(e.target.checked)}
              className="mt-0.5 h-4 w-4 shrink-0 accent-[color:var(--ink,#0B2239)]"
            />
            <span className="text-sm">
              Withhold results from fee debtors
              <span className="block text-xs text-ink-soft mt-0.5">
                When on, a parent or student who owes for the term, or for an earlier one,
                sees what is owed instead of the report card. A family given extra time is
                not held back while it keeps to its dates. Staff are never blocked, and the
                result opens as soon as the payment is recorded.
              </span>
            </span>
          </label>
          {school.withhold_results_on_debt && (
            <p className="mt-2 text-xs text-brass-ink bg-brass/15 rounded px-2 py-1 inline-block">
              Currently withholding results from debtors.
            </p>
          )}

          <label className="flex items-start gap-3 cursor-pointer mt-4 pt-4 border-t border-line">
            <input
              type="checkbox"
              checked={school.result_approval_required}
              disabled={busy !== null}
              onChange={(e) => toggleApproval(e.target.checked)}
              className="mt-0.5 h-4 w-4 shrink-0 accent-[color:var(--ink,#0B2239)]"
            />
            <span className="text-sm">
              Require approval before results are published
              <span className="block text-xs text-ink-soft mt-0.5">
                When on, a form teacher submits a class&apos;s results and the principal
                approves them (or returns them with a reason) before they can be
                published to parents. When off, an admin publishes directly, as now.
              </span>
            </span>
          </label>
          {school.result_approval_required && (
            <p className="mt-2 text-xs text-brass-ink bg-brass/15 rounded px-2 py-1 inline-block">
              Results pass through the approval gate before publishing.
            </p>
          )}

          <label className="flex items-start gap-3 cursor-pointer mt-4 pt-4 border-t border-line">
            <input
              type="checkbox"
              checked={school.parent_notifications_enabled}
              disabled={busy !== null}
              onChange={(e) => toggleParentNotifications(e.target.checked)}
              className="mt-0.5 h-4 w-4 shrink-0 accent-[color:var(--ink,#0B2239)]"
            />
            <span className="text-sm">
              Notify parents of results and payments
              <span className="block text-xs text-ink-soft mt-0.5">
                When on, a student&apos;s parent is messaged automatically (SMS and/or
                email, by what&apos;s on file) the moment a term result is published or a
                fee payment is recorded. Every message is saved in the delivery log.
                Turn it off to control SMS cost.
              </span>
            </span>
          </label>
          {!school.parent_notifications_enabled && (
            <p className="mt-2 text-xs text-ink-soft bg-ink/5 rounded px-2 py-1 inline-block">
              Automatic parent notifications are off.
            </p>
          )}

          <label className="flex items-start gap-3 cursor-pointer mt-4 pt-4 border-t border-line">
            <input
              type="checkbox"
              checked={school.rank_nursery_primary}
              disabled={busy !== null}
              onChange={(e) => toggleRankLower(e.target.checked)}
              className="mt-0.5 h-4 w-4 shrink-0 accent-[color:var(--ink,#0B2239)]"
            />
            <span className="text-sm">
              Rank nursery &amp; primary pupils on report cards
              <span className="block text-xs text-ink-soft mt-0.5">
                When on, nursery and primary report cards show each pupil&apos;s class
                position, like the secondary cards. Turn it off and young pupils&apos;
                cards show grades and remarks without competitive positions. Secondary
                classes always keep positions.
              </span>
            </span>
          </label>
          {!school.rank_nursery_primary && (
            <p className="mt-2 text-xs text-ink-soft bg-ink/5 rounded px-2 py-1 inline-block">
              Nursery &amp; primary report cards omit class positions.
            </p>
          )}

          <div className="mt-4 pt-4 border-t border-line">
            <p className="text-sm">Default roll-call mode</p>
            <p className="text-xs text-ink-soft mt-0.5 mb-2">
              How the attendance register opens. Full day marks both the morning and
              afternoon session in one tap; Split takes two separate roll calls. Teachers
              can still switch mode on the register for a given day.
            </p>
            <div className="inline-flex rounded-md border border-line bg-white p-0.5 text-sm">
              {([["full_day", "Full day", "(AM+PM)"], ["split", "Split", "(AM / PM)"]] as const).map(([v, lbl, part]) => (
                <button key={v} disabled={busy !== null}
                        onClick={() => school.attendance_mode !== v && setAttendanceMode(v)}
                        className={`rounded px-3 py-1.5 font-medium whitespace-nowrap transition-colors disabled:opacity-60 ${
                          school.attendance_mode === v ? "bg-ink text-white" : "text-ink-soft hover:text-ink"}`}>
                  {lbl}<span className="hidden sm:inline"> {part}</span>
                </button>
              ))}
            </div>
          </div>
        </section>
      )}
      </>}

      {tab === "payments" && <>
      {/* integrations */}
      {integrations && (
        <section className="rounded-lg border border-line bg-card p-4">
          <p className="text-sm font-medium mb-2">Integrations</p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {[
              {
                label: "Online payments (Paystack)",
                live: Boolean(school?.settlement && school?.online_payments_enabled),
                message: !integrations.online_payments.live
                  ? integrations.online_payments.message
                  : !school?.settlement
                    ? "No settlement account is connected for this school yet."
                  : school?.online_payments_enabled
                    ? "Parents can pay online with Paystack."
                    : "The payment gateway is configured, but online payment is switched OFF for this school — parents are asked to pay at the bursary.",
              },
              { label: "SMS to parents (Termii)", ...integrations.sms },
            ].map((i) => (
              <div key={i.label} className="rounded-md border border-line bg-paper p-3">
                <div className="flex items-center gap-2">
                  <span className={`inline-block h-2 w-2 rounded-full ${
                    i.live ? "bg-ledger" : "bg-ink-soft"}`} />
                  <span className="text-xs font-medium">{i.label}</span>
                  <span className={`text-xs ${i.live ? "text-ledger" : "text-ink-soft"}`}>
                    {i.live ? "live" : "off"}
                  </span>
                </div>
                <p className="text-xs text-ink-soft mt-1">{i.message}</p>
              </div>
            ))}
          </div>

          {/* the school decides whether parents may pay online */}
          <div className="mt-3 flex items-start gap-3 rounded-md border border-line bg-paper p-3">
            <input type="checkbox" id="onlinepay"
                   checked={school?.online_payments_enabled ?? false}
                   disabled={busy !== null || (!school?.settlement && !school?.online_payments_enabled)}
                   onChange={(e) => toggleOnlinePayments(e.target.checked)}
                   className="mt-0.5 h-4 w-4 shrink-0" />
            <label htmlFor="onlinepay" className="text-xs">
              <span className="font-medium block text-sm">Allow parents to pay online</span>
              <span className="text-ink-soft">
                {school?.settlement ? <>
                  Money parents pay online goes to <b className="text-ink">{school.settlement}</b>.
                  Check that this is the school&apos;s own account before you switch it on.
                  {school.settlement_mode === "test" && " This is a test connection: no real money moves."}
                </> : <>
                  To use this, Fiyox support must first connect the school&apos;s own bank
                  account. Until then parents see no pay button.
                </>}
              </span>
            </label>
          </div>

          {/* verify SMS actually works, before term-time */}
          <div className="mt-3 rounded-md border border-line bg-paper p-3">
            <p className="text-xs font-medium mb-1.5">Test SMS delivery</p>
            <p className="text-xs text-ink-soft mb-2">
              Send one real message to your own phone to confirm SMS is working.
              Nigerian format (0803…) is fine — it&apos;s converted automatically.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <input value={testPhone} onChange={(e) => setTestPhone(e.target.value)}
                     placeholder="08031234567" inputMode="tel"
                     className="rounded border border-line px-2 py-1.5 text-sm w-44" />
              <button onClick={sendTestSms} disabled={busy !== null || !testPhone.trim()}
                      className="btn-secondary btn-sm">
                {busy === "sms" ? "Sending…" : "Send test"}
              </button>
            </div>
          </div>
        </section>
      )}
      </>}

      </>}
    </div>
  );
}
