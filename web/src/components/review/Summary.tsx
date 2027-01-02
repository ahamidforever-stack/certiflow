import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowRight, Check, CheckCheck, ChevronDown, Eye, Info, OctagonAlert, PencilLine, Sparkles, Wand2, X } from "lucide-react";
import type { ChangeGroup, DocBlock, IssueGroup, QualitySummary } from "../../api";
import { useI18n } from "../../i18n";
import { cn } from "../../lib/cn";
import Checklist from "./Checklist";

// Exception-based review (Phase 7.2): a short quality summary instead of long lists. Only blockers must be cleared;
// decisions are grouped so one click covers identical findings; low-risk work done automatically is only counted.
// The full list of findings and changes stays one click away ("Show everything").

type Decision = "not_an_error" | "accepted_as_is";
interface Props {
  jobId: string; summary: QualitySummary | null; blocks: DocBlock[]; editable: boolean; dirtyIds: string[];
  selected: string | null; onJump: (id: string) => void;
  onDecide: (group: string, decision: Decision, reason: string) => Promise<boolean>;
  onChanges: (group: string, decision: "accept" | "reject") => Promise<boolean>;
  onResolveAll: () => Promise<boolean>;
}

const KNOWN = new Set(["number_mismatch", "figure_added", "identifier_changed", "missing_translation", "not_translated", "table_shape",
  "leftover_source_script", "low_confidence", "illegible", "covered_by_stamp", "space_before_punctuation", "doubled_punctuation",
  "empty_brackets", "unbalanced_note_marks", "validation_failed"]);

export default function Summary({ jobId, summary, blocks, editable, dirtyIds, selected, onJump, onDecide, onChanges, onResolveAll }: Props) {
  const { t } = useI18n();
  const [all, setAll] = useState(false);
  const [busyAll, setBusyAll] = useState(false);
  if (!summary) return <div className="space-y-3 p-3" aria-hidden>{[0, 1, 2].map((i) => <div key={i} className="skeleton h-16" />)}</div>;
  const d = summary.done;
  const auto = d.corrected_automatically + d.auto_resolved + d.changes_accepted_automatically;
  const ready = summary.blockers.length === 0 && dirtyIds.length === 0;
  const openN = summary.decisions.reduce((a, g) => a + g.count, 0) + summary.changes.reduce((a, g) => a + g.count, 0);
  const resolveAll = async () => {
    if (!window.confirm(t("qsResolveAllConfirm", { n: openN }))) return;
    setBusyAll(true); await onResolveAll(); setBusyAll(false);
  };

  return (
    <aside className="flex h-full min-h-0 flex-col bg-sidebar" aria-label={t("qsTitle")}>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3">
        {/* what the system already did */}
        <section className="rounded-xl border border-slate-200 bg-surface p-3.5">
          <h3 className="eyebrow mb-2">{t("qsTitle")}</h3>
          <p className="text-[13px] text-slate-700">{t("qsChecked", { n: summary.blocks })}</p>
          <ul className="mt-2 space-y-1 text-[13px] text-slate-600">
            {auto > 0 && <li className="flex items-center gap-1.5"><Wand2 className="h-3.5 w-3.5 text-emerald-600" />{t("qsAuto", { n: auto })}</li>}
            {d.fixed > 0 && <li className="flex items-center gap-1.5"><Check className="h-3.5 w-3.5 text-emerald-600" />{t("qsFixed", { n: d.fixed })}</li>}
            {d.overridden > 0 && <li className="flex items-center gap-1.5"><Check className="h-3.5 w-3.5 text-slate-400" />{t("qsOverridden", { n: d.overridden })}</li>}
          </ul>
          {summary.time_counted && <p className="mt-2 text-xs text-slate-500">{t("qsTimeCounted")}</p>}
        </section>

        {/* readiness: only blockers (and unsaved edits) stand between the document and approval */}
        {editable && (
          <section className={cn("rounded-xl border p-3.5", ready ? "border-seal-300 bg-seal-50" : "border-red-200 bg-red-50/60")}>
            {ready ? (<>
              <p className="text-[13px] leading-relaxed text-seal-800">
                {summary.decisions.length || summary.changes.length ? t("qsReadyWithOpen", { n: summary.decisions.length + summary.changes.length }) : t("edAllClear")}
              </p>
              <Link to={`/jobs/${jobId}`} className="btn-seal btn-sm mt-3 w-full">{t("edGoApprove")}<ArrowRight className="h-3.5 w-3.5 rtl:-scale-x-100" /></Link>
            </>) : (
              <ul className="space-y-1 text-[13px] text-red-800">
                {summary.blockers.length > 0 && <li className="flex items-center gap-1.5"><OctagonAlert className="h-3.5 w-3.5" />{t("qsBlockersLeft", { n: summary.blockers.length })}</li>}
                {dirtyIds.length > 0 && <li className="flex items-center gap-1.5"><PencilLine className="h-3.5 w-3.5" />{t("qsUnsaved", { n: dirtyIds.length })}</li>}
              </ul>
            )}
          </section>
        )}

        {/* one click for everything that is not a blocker: accept the AI changes, keep the decision findings */}
        {editable && openN > 0 && (
          <div>
            <button className="btn-primary btn-sm w-full" disabled={busyAll} onClick={resolveAll}>
              <CheckCheck className="h-3.5 w-3.5" />{t("qsResolveAll", { n: openN })}
            </button>
            {summary.blockers.length > 0 && <p className="mt-1 px-1 text-[11px] text-slate-500">{t("qsResolveAllNoBlockers")}</p>}
          </div>
        )}

        <Section title={t("qsBlockers")} icon={<OctagonAlert className="h-3.5 w-3.5 text-red-500" />} n={summary.blockers.length} empty={t("qsNoBlockers")}>
          {summary.blockers.map((g) => <GroupCard key={g.key} g={g} tone="red" editable={editable} selected={selected} onJump={onJump} onDecide={onDecide} />)}
        </Section>
        <Section title={t("qsDecisions")} icon={<AlertTriangle className="h-3.5 w-3.5 text-amber-500" />} n={summary.decisions.length} empty={t("qsNoDecisions")}>
          {summary.decisions.map((g) => <GroupCard key={g.key} g={g} tone="amber" editable={editable} selected={selected} onJump={onJump} onDecide={onDecide} />)}
        </Section>
        <Section title={t("qsChanges")} icon={<Sparkles className="h-3.5 w-3.5 text-brand-500" />} n={summary.changes.length} empty={t("qsNoChanges")}>
          {summary.changes.map((g) => <ChangeCard key={g.key} g={g} editable={editable} selected={selected} onJump={onJump} onChanges={onChanges} />)}
        </Section>
        {summary.info.length > 0 && (
          <details className="group rounded-lg">
            <summary className="flex cursor-pointer list-none items-center gap-1.5 px-1 text-[11px] font-semibold text-slate-500">
              <Info className="h-3.5 w-3.5" />{t("qsInfo", { n: summary.info.reduce((a, g) => a + g.count, 0) })}
              <ChevronDown className="ms-auto h-3.5 w-3.5 transition group-open:rotate-180" />
            </summary>
            <ul className="mt-1 space-y-px">
              {summary.info.map((g) => (
                <li key={g.key}>
                  <button onClick={() => onJump(g.blocks[0])} className="flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-start text-[13px] text-slate-600 hover:bg-slate-200/50">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-slate-300" />
                    <span className="min-w-0 flex-1"><GroupTitle g={g} /></span>
                    <span className="tabular-nums text-[11px] text-slate-400"><bdi>{g.count}</bdi></span>
                  </button>
                </li>
              ))}
            </ul>
          </details>
        )}

        <button className="btn-quiet btn-sm w-full" onClick={() => setAll((v) => !v)} aria-expanded={all}>
          <ChevronDown className={cn("h-3.5 w-3.5 transition", all && "rotate-180")} />{all ? t("qsHideAll") : t("qsShowAll")}
        </button>
      </div>
      {all && (
        <div className="max-h-[45%] min-h-0 overflow-y-auto border-t border-slate-200">
          <Checklist jobId={jobId} blocks={blocks} editable={false} dirtyIds={dirtyIds} selected={selected} onJump={onJump} />
        </div>
      )}
    </aside>
  );
}

function Section({ title, icon, n, empty, children }: { title: string; icon: React.ReactNode; n: number; empty: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-1.5 flex items-center gap-1.5 px-1 text-[11px] font-semibold text-slate-500">{icon}{title}<span className="ms-auto tabular-nums">{n}</span></h3>
      {n ? <div className="space-y-2">{children}</div> : <p className="px-1 text-xs text-slate-400">{empty}</p>}
    </section>
  );
}

function GroupTitle({ g }: { g: IssueGroup }) {
  const { t } = useI18n();
  return KNOWN.has(g.code) ? <>{t(`qc_${g.code}`)}</> : <span dir="auto">{g.message || g.code}</span>;
}

/** Jump through the blocks of a group, one per click. */
function useCycler(blocks: string[], onJump: (id: string) => void) {
  const [i, setI] = useState(0);
  return () => { onJump(blocks[i % blocks.length]); setI((x) => x + 1); };
}

function GroupCard({ g, tone, editable, selected, onJump, onDecide }: {
  g: IssueGroup; tone: "red" | "amber"; editable: boolean; selected: string | null;
  onJump: (id: string) => void; onDecide: Props["onDecide"];
}) {
  const { t } = useI18n();
  const [mode, setMode] = useState<Decision | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const next = useCycler(g.blocks, onJump);
  const needReason = g.tier === "blocker";
  const submit = async () => {
    if (!mode || (needReason && !reason.trim())) return;
    setBusy(true);
    const ok = await onDecide(g.key, mode, reason);
    setBusy(false);
    if (ok) { setMode(null); setReason(""); }
  };
  const active = !!selected && g.blocks.includes(selected);
  return (
    <div className={cn("rounded-lg border bg-surface p-2.5 text-[13px]", tone === "red" ? "border-red-200" : "border-amber-200", active && "ring-2 ring-brand-100")}>
      <div className="flex items-start gap-2">
        <span className={cn("mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full", tone === "red" ? "bg-red-500" : "bg-amber-400")} />
        <div className="min-w-0 flex-1">
          <div className="font-medium text-slate-800"><GroupTitle g={g} /></div>
          {KNOWN.has(g.code) && g.message && <p className="mt-0.5 line-clamp-2 text-xs text-slate-500" dir="auto">{g.message}</p>}
          <p className="mt-1 text-[11px] text-slate-500">
            {t("qsWhere", { n: g.blocks.length })}{g.pages.length > 0 && <> · {t("qsPages")} <bdi>{g.pages.join(", ")}</bdi></>}
          </p>
        </div>
      </div>
      <div className="mt-2 flex flex-wrap gap-1">
        <button className="chip-btn" onClick={next}><Eye className="h-3 w-3" />{g.blocks.length > 1 ? t("qsShowNext") : t("qsShow")}</button>
        {editable && !mode && (<>
          <button className="chip-btn" onClick={() => setMode("not_an_error")}>{t("qsNotAnError")}</button>
          <button className="chip-btn" onClick={() => setMode("accepted_as_is")}>{t("qsKeep")}</button>
        </>)}
      </div>
      {mode && (
        <form className="mt-2 space-y-1.5" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <label className="text-[11px] text-slate-600" htmlFor={`r-${g.key}`}>
            {mode === "not_an_error" ? t("qsWhyNotError") : t("qsWhyKeep")}{needReason ? " *" : ` (${t("qsOptional")})`}
          </label>
          <input id={`r-${g.key}`} className="input py-1 text-[13px]" dir="auto" value={reason} autoFocus
            onChange={(e) => setReason(e.target.value)} maxLength={500} />
          {g.blocks.length > 1 && <p className="text-[11px] text-slate-500">{t("qsAppliesToAll", { n: g.count })}</p>}
          <div className="flex justify-end gap-1.5">
            <button type="button" className="btn-quiet btn-sm" onClick={() => { setMode(null); setReason(""); }}>{t("rvCancel")}</button>
            <button type="submit" className="btn-primary btn-sm" disabled={busy || (needReason && !reason.trim())}>{t("qsConfirm")}</button>
          </div>
          {needReason && !reason.trim() && <p className="text-[11px] text-slate-500">{t("qsReasonNeeded")}</p>}
        </form>
      )}
    </div>
  );
}

function ChangeCard({ g, editable, selected, onJump, onChanges }: {
  g: ChangeGroup; editable: boolean; selected: string | null; onJump: (id: string) => void; onChanges: Props["onChanges"];
}) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const next = useCycler(g.blocks, onJump);
  const run = async (d: "accept" | "reject") => {
    if (d === "reject" && !window.confirm(t("qsRejectConfirm", { n: g.count }))) return;
    setBusy(true); await onChanges(g.key, d); setBusy(false);
  };
  const active = !!selected && g.blocks.includes(selected);
  return (
    <div className={cn("rounded-lg border border-brand-200 bg-surface p-2.5 text-[13px]", active && "ring-2 ring-brand-100")}>
      <div className="font-medium text-slate-800">{t("qsChangeTitle", { n: g.count, agent: t(`agent_${g.actor}`) })}</div>
      {g.reasons.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1">
          {g.reasons.map((r) => <span key={r} className="rounded-full bg-brand-50 px-1.5 py-px text-[11px] text-brand-700">{t(`qr_${r}`)}</span>)}
        </div>
      )}
      <p className="mt-1 text-[11px] text-slate-500">{t("qsWhere", { n: g.blocks.length })}</p>
      <div className="mt-2 flex flex-wrap gap-1">
        <button className="chip-btn" onClick={next}><Eye className="h-3 w-3" />{g.blocks.length > 1 ? t("qsShowNext") : t("qsShow")}</button>
        {editable && (<>
          <button className="chip-btn" disabled={busy} onClick={() => run("accept")}><Check className="h-3 w-3" />{t("qsAcceptGroup")}</button>
          <button className="chip-btn" disabled={busy} onClick={() => run("reject")}><X className="h-3 w-3" />{t("qsRejectGroup")}</button>
        </>)}
      </div>
    </div>
  );
}
