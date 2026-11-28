"use client";

import { useEffect, useMemo, useState } from "react";
import Navbar from "@/components/Navbar";
import FraudGraph, { GraphData } from "@/components/FraudGraph";
import SecureMedia from "@/components/SecureMedia";
import { focusFirstInvalid, InlineFieldError, validationClass, type ValidationErrors } from "@/components/ValidationAlert";
import WorkspaceGuard from "@/components/WorkspaceGuard";
import { api } from "@/lib/api";

function AnalystWorkspace() {
  const [cases, setCases] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("ALL");
  const [tab, setTab] = useState<"evidence" | "graph">("evidence");
  const [ela, setEla] = useState(false);
  const [graph, setGraph] = useState<GraphData>({ nodes: [], edges: [], risk_score: 0, cluster_count: 0 });
  const [decisionReason, setDecisionReason] = useState("");
  const [decisionError, setDecisionError] = useState("");
  const [decisionMessage, setDecisionMessage] = useState("");
  const [decisionValidation, setDecisionValidation] = useState<ValidationErrors>({});
  const [savingDecision, setSavingDecision] = useState<"APPROVE" | "REJECT" | "REQUEST_REUPLOAD" | "ESCALATE_ADMIN" | null>(null);
  const [simulationMessage, setSimulationMessage] = useState("");
  const [simulating, setSimulating] = useState(false);

  async function load(selectNewest = false) {
    const [queue, graphData] = await Promise.all([api<any[]>("/api/queue"), api<GraphData>("/api/graph")]);
    setCases(queue);
    setGraph(graphData);
    if ((!selectedId || selectNewest) && queue.length) setSelectedId(queue[0].id);
  }
  useEffect(() => { load(); }, []);

  const filtered = useMemo(() => cases.filter(c =>
    (!query || `${c.candidate_name} ${c.external_ref} ${c.email}`.toLowerCase().includes(query.toLowerCase())) &&
    (filter === "ALL" || c.status === filter)
  ), [cases, query, filter]);
  const selected = cases.find(c => c.id === selectedId);
  const documentEvidence = selected?.evidence?.document || {};
  const livenessEvidence = selected?.evidence?.liveness || {};
  const storedSignals = selected?.evidence?.risk_signals || {};
  const signalBreakdown = [
    ["Replay / deepfake", storedSignals.replay_risk ?? livenessEvidence.deepfake_score ?? livenessEvidence.replay_risk ?? 0],
    ["OCR / HR mismatch", storedSignals.mismatch_risk ?? Math.min(1, (documentEvidence.mismatch_count || 0) / 3)],
    ["HR offer mismatch", storedSignals.hr_offer_mismatch_risk ?? Math.min(1, (selected?.evidence?.hr_offer?.mismatch_count || 0) / 4)],
    ["Document tampering", storedSignals.tamper_risk ?? documentEvidence.ela_severity ?? 0],
    ["Face similarity", storedSignals.face_risk ?? 1 - (documentEvidence.face_similarity || 0)],
    ["Face detection", storedSignals.face_detection_risk ?? (livenessEvidence.face_detected === false ? 1 : 0)],
    ["Linked applications", storedSignals.graph_risk ?? selected?.evidence?.graph?.risk_score ?? graph.risk_score ?? 0],
    ["Image quality", storedSignals.quality_risk ?? 0],
  ] as [string, number][];

  async function decide(decision: "APPROVE" | "REJECT" | "REQUEST_REUPLOAD" | "ESCALATE_ADMIN") {
    if (savingDecision) return;
    if (!selected) {
      setDecisionError("Select a case from the queue first.");
      return;
    }
    const remarksRequired = decision !== "APPROVE";
    const trimmedRemarks = decisionReason.trim();
    const validation: ValidationErrors = {};
    if (remarksRequired && !trimmedRemarks) {
      validation.remarks = "Remarks are required when rejecting, requesting re-upload, or escalating a case.";
    } else if (decision === "ESCALATE_ADMIN" && trimmedRemarks.length < 8) {
      validation.remarks = "Escalation notes must be at least 8 characters.";
    }
    setDecisionValidation(validation);
    if (Object.keys(validation).length) {
      focusFirstInvalid("analyst-remarks");
      return;
    }
    setDecisionError("");
    setDecisionMessage("");
    setSavingDecision(decision);
    try {
      await api(`/api/decide/${selected.id}`, { method: "POST", body: JSON.stringify({ decision, notes: trimmedRemarks }) });
      setDecisionReason("");
      await load();
      setDecisionMessage(`${decision.replace(/_/g, " ")} saved for ${selected.external_ref}.`);
    } catch (decisionFailure) {
      setDecisionError(decisionFailure instanceof Error ? decisionFailure.message : "The reviewer decision could not be saved.");
    } finally {
      setSavingDecision(null);
    }
  }

  function renderDecisionButtons() {
    const actions: { decision: "APPROVE" | "REJECT" | "REQUEST_REUPLOAD" | "ESCALATE_ADMIN"; label: string; className: string }[] = [
      { decision: "REJECT", label: "Reject", className: "btn reject" },
      { decision: "REQUEST_REUPLOAD", label: "Request Re-Upload", className: "btn recapture" },
      { decision: "APPROVE", label: "Approve", className: "btn approve" },
      { decision: "ESCALATE_ADMIN", label: "Escalate to Admin", className: "btn secondary" },
    ];
    return actions.map(action => (
      <button key={action.decision} className={action.className} disabled={savingDecision !== null} onClick={() => void decide(action.decision)}>
        {savingDecision === action.decision ? <><span className="loading-spinner" />Saving…</> : action.label}
      </button>
    ));
  }

  async function simulate(scenario: "genuine" | "replay" | "tampered_dob" | "mule_ring") {
    setSimulating(true);
    setSimulationMessage("");
    try {
      const result = await api<{ created: number; case_refs: string[] }>("/api/simulate-case", {
        method: "POST",
        body: JSON.stringify({ scenario }),
      });
      await load(true);
      setSimulationMessage(`${result.created} ${scenario.replace(/_/g, " ")} case(s) added to the review queue.`);
    } catch (simulationError) {
      setSimulationMessage(simulationError instanceof Error ? simulationError.message : "Unable to generate demo case.");
    } finally {
      setSimulating(false);
    }
  }

  async function downloadReport() {
    if (!selected) return;
    const report = await api(`/api/report/${selected.id}`);
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${selected.external_ref}-audit.json`;
    link.click();
  }

  return (
    <div className="app-shell">
      <Navbar title="Human-in-the-Loop Investigation" />
      <main className="analyst-layout">
        <aside className="case-rail">
          <details className="simulation-panel">
            <summary>Simulate Incoming Case (Demo Sandbox)</summary>
            <p className="muted">Generated evidence runs through the same OCR, liveness, graph and policy pipeline.</p>
            <div className="simulation-buttons">
              <button disabled={simulating} onClick={() => void simulate("genuine")}>Genuine Hire</button>
              <button disabled={simulating} onClick={() => void simulate("replay")}>Deepfake Video Replay</button>
              <button disabled={simulating} onClick={() => void simulate("tampered_dob")}>Tampered DOB ID</button>
              <button disabled={simulating} onClick={() => void simulate("mule_ring")}>Mule Ring (3 cases)</button>
            </div>
            {simulationMessage && <small role="status">{simulationMessage}</small>}
          </details>
          <div className="rail-heading"><div><span className="eyebrow">RISK QUEUE</span><h2>Cases</h2></div><strong>{filtered.length}</strong></div>
          <input className="search" placeholder="Search candidate or case..." value={query} onChange={e => setQuery(e.target.value)} />
          <div className="filter-row">{[
            { value: "ALL", label: "All" },
            { value: "HOLD", label: "Hold" },
            { value: "REVIEW", label: "Review" },
            { value: "RECAPTURE_REQUESTED", label: "Re-upload" },
            { value: "ESCALATED_TO_ADMIN", label: "Escalated to Admin" },
            { value: "APPROVED", label: "Approved" },
          ].map(({ value, label }) => <button key={value} className={filter === value ? "active" : ""} onClick={() => setFilter(value)}>{label}</button>)}</div>
          <div className="case-list">
            {filtered.map(c => <button key={c.id} className={selectedId === c.id ? "selected" : ""} onClick={() => {
              setSelectedId(c.id);
              setDecisionError("");
              setDecisionValidation({});
            }}>
              <span className={`case-dot ${c.risk_label === "APPROVE_PROVISIONING" ? "emerald" : c.risk_label === "HIGH_RISK_HOLD" ? "red" : "amber"}`} />
              <div><strong>{c.candidate_name}</strong><small>{c.external_ref}</small></div><b>{Math.round(c.risk_score * 100)}%</b>
            </button>)}
          </div>
        </aside>
        <section className="investigation">
          {selected ? <>
            <header className="investigation-head">
              <div><span className="eyebrow">{selected.external_ref}</span><h2>{selected.candidate_name}</h2><small>{selected.email} · {selected.onboarding_type}</small></div>
              <div className="head-actions"><button className="btn secondary" onClick={downloadReport}>Download JSON</button><button className="btn secondary" onClick={() => window.print()}>Print Report</button></div>
            </header>
            {selected.analyst_notes && <div className={selected.status === "ESCALATED_TO_ADMIN" ? "admin-message" : "candidate-remarks"}><strong>{selected.status === "ESCALATED_TO_ADMIN" ? "Escalation reason" : "Reviewer notes"}:</strong> {selected.analyst_notes}</div>}
            <div className="attempt-counter"><strong>{selected.attempt_count > 0 ? `Attempt ${selected.attempt_count} / ${selected.max_attempts || 5}` : "Analyst simulation"}</strong><span>Final decision required from HR/Analyst</span></div>
            <div className="tab-row"><button className={tab === "evidence" ? "active" : ""} onClick={() => setTab("evidence")}>Evidence Viewer</button><button className={tab === "graph" ? "active" : ""} onClick={() => setTab("graph")}>Fraud Graph</button></div>
            {tab === "evidence" ? <div className="evidence-grid">
              <div className="card evidence-card">
                <div className="image-tabs"><button className={!ela ? "active" : ""} onClick={() => setEla(false)}>ID, Photograph &amp; Video Evidence</button><button aria-pressed={ela} className={ela ? "active" : ""} onClick={() => setEla(!ela)}>Toggle ELA Tampering Heatmap</button></div>
                <div className={`side-images ${selected.photo_image_path ? "with-photo" : ""}`}>
                  {ela ? <SecureMedia path={selected.ela_heatmap_path} alt="ELA tampering heatmap" /> : <>
                    <figure><span>ID DOCUMENT</span><SecureMedia path={selected.id_image_path} alt="ID document" /></figure>
                    {selected.photo_image_path && <figure><span>APPLICANT PHOTOGRAPH (OPTIONAL)</span><SecureMedia path={selected.photo_image_path} alt="Optional applicant photograph" /></figure>}
                    <figure><span>REQUIRED VIDEO FRAME</span><SecureMedia path={livenessEvidence.representative_frame_path || selected.selfie_image_path} alt="Representative video verification frame" />{/\.(mp4|webm)$/i.test(selected.selfie_image_path || "") && <SecureMedia path={selected.selfie_image_path} alt="Submitted video verification" video />}</figure>
                  </>}
                </div>
              </div>
              <div className="card diff-card">
                <h3>HR Offer vs. Applicant Form vs. Government ID OCR</h3>
                <p className="muted">{selected.evidence?.hr_offer?.offer_id ? `HR offer ${selected.evidence.hr_offer.offer_id}` : "No HR offer linked to this candidate"}</p>
                <table><thead><tr><th>Field</th><th>HR offer</th><th>Applicant form</th><th>OCR value</th><th>Result</th></tr></thead><tbody>
                  {["full_name", "dob", "employee_id", "nationality"].map(key => {
                    const formValue = selected.form_data?.[key] || "";
                    const diff = documentEvidence.ocr_diff?.[key];
                    const offerChecks = selected.evidence?.hr_offer?.checks || {};
                    const hrCheck = offerChecks[`${key}_ocr`] || offerChecks[key];
                    const hrValue = hrCheck?.hr_value || (key === "full_name" ? selected.evidence?.hr_offer?.candidate_name : "");
                    const match = diff?.matched !== false && hrCheck?.matched !== false;
                    const label = key === "employee_id" ? "Government ID Number" : key.replace(/_/g, " ");
                    return <tr key={key}><td>{label}</td><td>{hrValue || "Not available"}</td><td>{String(formValue) || "Not provided"}</td><td>{diff?.ocr_value || "Not detected"}</td><td>{!diff ? "Not analyzed" : match ? "Match" : "Mismatch"}</td></tr>;
                  })}
                </tbody></table>
                <div className="combined-score"><div><span>Combined identity-risk score</span><strong>{Math.round(selected.risk_score * 100)}%</strong></div><div className="risk-track"><span style={{ width: `${Math.min(100, Math.max(0, selected.risk_score * 100))}%` }} /></div></div>
                <h4>Signal breakdown</h4>
                <div className="signal-breakdown">{signalBreakdown.map(([label, value]) => <div className="signal-row" key={label}><span>{label}</span><div className="signal-track"><span style={{ width: `${Math.min(100, Math.max(0, Number(value) * 100))}%` }} /></div><strong>{Math.round(Number(value) * 100)}%</strong></div>)}</div>
                <div className="metrics"><div><span>Face similarity</span><strong>{Math.round((documentEvidence.face_similarity || 0) * 100)}%</strong></div><div><span>Active liveness</span><strong>{Math.round((livenessEvidence.liveness_score || 0) * 100)}%</strong></div><div><span>Deepfake score</span><strong>{Math.round((livenessEvidence.deepfake_score || 0) * 100)}%</strong></div></div>
                {(documentEvidence.forensic_flags || []).map((flag: string) => <div className="alert red" key={flag}>{flag}</div>)}
              </div>
            </div> : <div className="card"><FraudGraph graph={graph} /></div>}
            <footer className="decision-bar"><div><span>Risk disposition</span><strong className={selected.risk_label === "APPROVE_PROVISIONING" ? "emerald-text" : selected.risk_label === "HIGH_RISK_HOLD" ? "red-text" : "amber-text"}>{selected.risk_label}</strong></div><div className="decision-actions">
              <label>Analyst remarks<textarea id="analyst-remarks" className={validationClass(decisionValidation, "remarks")} value={decisionReason} onChange={event => {
                setDecisionReason(event.target.value);
                setDecisionValidation({});
              }} maxLength={1000} placeholder="Required for rejection, re-upload, and escalation. Optional for approval." /></label>
              <InlineFieldError message={decisionValidation.remarks} />
              {decisionError && <div className="alert red">{decisionError}</div>}
              {decisionMessage && <div className="feedback-banner success" role="status">{decisionMessage}</div>}
              <div>{renderDecisionButtons()}</div>
            </div></footer>
          </> : <div className="empty-investigation">
            <p>Select a case to begin.</p>
            {decisionError && <div className="alert red" role="alert">{decisionError}</div>}
            <div className="decision-actions">{renderDecisionButtons()}</div>
          </div>}
        </section>
      </main>
    </div>
  );
}

export default function AnalystPage() {
  return <WorkspaceGuard role="ANALYST"><AnalystWorkspace /></WorkspaceGuard>;
}
