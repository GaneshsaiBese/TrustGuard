"use client";

import { useEffect, useState } from "react";
import Navbar from "@/components/Navbar";
import ValidationAlert, { focusFirstInvalid, InlineFieldError, validationClass, type ValidationErrors } from "@/components/ValidationAlert";
import WorkspaceGuard from "@/components/WorkspaceGuard";
import { api } from "@/lib/api";

type AdminFeedback = { kind: "success" | "error" | "info"; text: string };

function AdminWorkspace() {
  const [users, setUsers] = useState<any[]>([]);
  const [roleDrafts, setRoleDrafts] = useState<Record<number, string>>({});
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [auditQuery, setAuditQuery] = useState("");
  const [config, setConfig] = useState<any>({});
  const [azureApiKey, setAzureApiKey] = useState("");
  const [teamsUrl, setTeamsUrl] = useState("");
  const [feedback, setFeedback] = useState<AdminFeedback | null>(null);
  const [fieldErrors, setFieldErrors] = useState<ValidationErrors>({});
  const [busyAction, setBusyAction] = useState<string | null>(null);

  async function load() {
    try {
      const [userData, configData, auditData] = await Promise.all([
        api<any[]>("/api/users"),
        api<any>("/api/config"),
        api<any[]>("/api/admin/audit-logs"),
      ]);
      setUsers(userData);
      setConfig(configData);
      setRoleDrafts(current => {
        const next = { ...current };
        userData.forEach(user => {
          if (next[user.id] === undefined) next[user.id] = user.role;
        });
        return next;
      });
      setAuditLogs(auditData);
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Unable to load administrator settings." });
    }
  }

  async function refreshAudit() {
    try {
      setAuditLogs(await api<any[]>("/api/admin/audit-logs"));
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Unable to refresh audit activity." });
    }
  }

  useEffect(() => {
    void load();
    const interval = window.setInterval(() => void refreshAudit(), 15000);
    return () => window.clearInterval(interval);
  }, []);

  function validate(errors: ValidationErrors): boolean {
    setFieldErrors(errors);
    if (Object.keys(errors).length) {
      focusFirstInvalid(Object.keys(errors)[0]);
      return false;
    }
    return true;
  }

  function clearFieldError(field: string) {
    setFieldErrors(current => {
      const next = { ...current };
      delete next[field];
      return next;
    });
  }

  async function updateRole(user: any) {
    const role = roleDrafts[user.id];
    const field = `role_${user.id}`;
    if (!role || !["CANDIDATE", "ANALYST", "ADMIN"].includes(role)) {
      validate({ [field]: "Select a valid role before assigning access." });
      setFeedback({ kind: "error", text: "Role assignment was not saved." });
      return;
    }
    setFieldErrors({});
    setBusyAction(field);
    setFeedback({ kind: "info", text: `Saving role assignment for ${user.email}…` });
    try {
      await api(`/api/users/${user.id}/role`, { method: "POST", body: JSON.stringify({ role, is_active: true }) });
      setFeedback({ kind: "success", text: `Role assignment saved for ${user.email}.` });
      await load();
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Role assignment could not be saved." });
    } finally {
      setBusyAction(null);
    }
  }

  async function savePolicy() {
    const low = Number(config.approve_threshold ?? 0.25);
    const high = Number(config.review_threshold ?? 0.65);
    const retentionDays = Number(config.biometric_retention_days ?? 365);
    const maxAttempts = Number(config.max_attempts ?? 5);
    const errors: ValidationErrors = {};
    if (!Number.isFinite(low) || !Number.isFinite(high) || low >= high) {
      errors.approve_threshold = "Low (approve) threshold must be strictly less than the high (escalate) threshold.";
      errors.review_threshold = "High threshold must be greater than the low (approve) threshold.";
    }
    if (!Number.isFinite(retentionDays) || retentionDays < 1) {
      errors.biometric_retention_days = "Retention must be at least 1 day.";
    }
    if (!Number.isInteger(maxAttempts) || maxAttempts < 1) {
      errors.max_attempts = "Maximum attempts must be a whole number of at least 1.";
    }
    if (!validate(errors)) {
      setFeedback({ kind: "error", text: "Review the highlighted policy fields." });
      return;
    }
    setBusyAction("policy");
    setFeedback({ kind: "info", text: "Saving risk policy…" });
    try {
      await api("/api/config", {
        method: "POST",
        body: JSON.stringify({
          approve_threshold: low,
          review_threshold: high,
          biometric_retention_days: retentionDays,
          max_attempts: maxAttempts,
          enforce_max_attempts: Boolean(config.enforce_max_attempts ?? false),
        }),
      });
      setFeedback({ kind: "success", text: "Risk policy saved." });
      await load();
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Risk policy could not be saved." });
    } finally {
      setBusyAction(null);
    }
  }

  function validateAzure(): boolean {
    const errors: ValidationErrors = {};
    const endpoint = String(config.azure_openai_endpoint || "").trim();
    if (!endpoint) errors.azure_endpoint = "Azure OpenAI endpoint is required.";
    else if (!endpoint.startsWith("https://")) errors.azure_endpoint = "Azure OpenAI endpoint must start with https://.";
    if (!azureApiKey.trim() && !config.azure_openai_api_key) errors.azure_key = "Azure OpenAI API key is required.";
    if (!String(config.azure_openai_deployment || "gpt-5").trim()) errors.azure_deployment = "Azure OpenAI deployment name is required.";
    if (!validate(errors)) {
      setFeedback({ kind: "error", text: "Complete the highlighted Azure OpenAI fields." });
      return false;
    }
    return true;
  }

  async function saveAzure() {
    if (!validateAzure()) return;
    setBusyAction("azure-save");
    setFeedback({ kind: "info", text: "Saving Azure OpenAI configuration…" });
    try {
      await api("/api/config", {
        method: "POST",
        body: JSON.stringify({
          azure_openai_endpoint: String(config.azure_openai_endpoint).trim(),
          azure_openai_deployment: String(config.azure_openai_deployment || "gpt-5").trim(),
          ...(azureApiKey.trim() ? { azure_openai_api_key: azureApiKey.trim() } : {}),
        }),
      });
      setAzureApiKey("");
      setFeedback({ kind: "success", text: "Azure OpenAI configuration saved securely." });
      await load();
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Azure OpenAI configuration could not be saved." });
    } finally {
      setBusyAction(null);
    }
  }

  async function testAzure() {
    if (!validateAzure()) return;
    setBusyAction("azure-test");
    setFeedback({ kind: "info", text: "Testing Azure OpenAI connection…" });
    try {
      const result = await api<any>("/api/integrations/azure/test", { method: "POST", body: "{}" });
      setFeedback({ kind: "success", text: `Azure OpenAI connected to deployment ${result.deployment}.` });
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Azure OpenAI connection test failed." });
    } finally {
      setBusyAction(null);
    }
  }

  function validateTeams(): boolean {
    const url = teamsUrl.trim();
    const errors: ValidationErrors = {};
    if (!url) errors.teams_url = "Teams webhook URL is required.";
    else if (!url.startsWith("https://")) errors.teams_url = "Teams webhook URL must start with https://.";
    if (!validate(errors)) {
      setFeedback({ kind: "error", text: "Enter a valid HTTPS Teams webhook URL." });
      return false;
    }
    return true;
  }

  async function saveTeamsWebhook() {
    if (!validateTeams()) return;
    setBusyAction("teams-save");
    setFeedback({ kind: "info", text: "Saving Teams webhook securely…" });
    try {
      await api("/api/config", { method: "POST", body: JSON.stringify({ teams_webhook_url: teamsUrl.trim() }) });
      setTeamsUrl("");
      setFeedback({ kind: "success", text: "Teams webhook saved securely." });
      await load();
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Teams webhook could not be saved." });
    } finally {
      setBusyAction(null);
    }
  }

  async function testTeams() {
    if (!validateTeams()) return;
    setBusyAction("teams-test");
    setFeedback({ kind: "info", text: "Sending Teams Adaptive Card test…" });
    try {
      const result = await api<any>("/api/integrations/teams/test", { method: "POST", body: JSON.stringify({ webhook_url: teamsUrl.trim() }) });
      setFeedback({ kind: "success", text: result.dispatched ? "Teams test delivered." : `Offline mock result: ${result.reason || "No webhook"}` });
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Teams webhook test failed." });
    } finally {
      setBusyAction(null);
    }
  }

  async function resetDemo() {
    setBusyAction("reset");
    setFeedback({ kind: "info", text: "Resetting demo data…" });
    try {
      await api("/api/reset-demo", { method: "POST", body: "{}" });
      setFeedback({ kind: "success", text: "Demo data reset successfully." });
      await load();
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Demo data could not be reset." });
    } finally {
      setBusyAction(null);
    }
  }

  async function resetCandidateAttempts() {
    if (!window.confirm("Reset the submission-attempt count for every candidate? Existing case records will remain in the audit history.")) return;
    setBusyAction("attempts-reset");
    setFeedback({ kind: "info", text: "Resetting candidate attempt counts…" });
    try {
      const result = await api<any>("/api/admin/reset-candidate-attempts", { method: "POST", body: "{}" });
      setFeedback({ kind: "success", text: `Reset attempts for ${result.cases_reset} candidate case(s).` });
    } catch (error) {
      setFeedback({ kind: "error", text: error instanceof Error ? error.message : "Candidate attempt counts could not be reset." });
    } finally {
      setBusyAction(null);
    }
  }

  const thresholds = {
    low: Number(config.approve_threshold ?? 0.25),
    high: Number(config.review_threshold ?? 0.65),
  };

  return (
    <div className="app-shell">
      <Navbar title="Platform Administration" />
      <main className="workspace admin-workspace">
        {feedback && <div className={`feedback-banner ${feedback.kind}`} role={feedback.kind === "error" ? "alert" : "status"}>{feedback.text}</div>}
        <ValidationAlert errors={fieldErrors} />
        <div className="admin-grid">
          <section className="card admin-users"><div className="card-heading"><div><span className="eyebrow">ACCESS CONTROL</span><h2>RBAC User Manager</h2></div></div>
            <div className="admin-table-wrap"><table><thead><tr><th>User</th><th>Email</th><th>Role</th><th>Status</th><th>Action</th></tr></thead><tbody>
              {users.map(user => {
                const field = `role_${user.id}`;
                return <tr key={user.id}>
                  <td><strong>{user.name}</strong></td><td>{user.email}</td>
                  <td><select id={field} className={validationClass(fieldErrors, field)} value={roleDrafts[user.id] || ""} onChange={event => {
                    setRoleDrafts(current => ({ ...current, [user.id]: event.target.value }));
                    clearFieldError(field);
                  }}><option value="">Select role</option><option value="CANDIDATE">CANDIDATE</option><option value="ANALYST">ANALYST</option><option value="ADMIN">ADMIN</option></select><InlineFieldError message={fieldErrors[field]} /></td>
                  <td><span className={user.is_active ? "status-active" : "status-inactive"}>{user.is_active ? "Active" : "Inactive"}</span></td>
                  <td><button className="btn secondary" disabled={busyAction !== null} onClick={() => void updateRole(user)}>{busyAction === field ? <><span className="loading-spinner" />Saving…</> : "Assign role"}</button></td>
                </tr>;
              })}
            </tbody></table></div>
          </section>
          <section className="card risk-config"><div className="card-heading"><div><span className="eyebrow">POLICY ENGINE</span><h2>Risk thresholds</h2></div></div>
            <label>Approve under <strong>{Math.round(thresholds.low * 100)}%</strong><input id="approve_threshold" className={validationClass(fieldErrors, "approve_threshold")} type="range" min="0.10" max="0.94" step="0.01" value={thresholds.low} onChange={event => {
              setConfig({ ...config, approve_threshold: Number(event.target.value) });
              clearFieldError("approve_threshold");
              clearFieldError("review_threshold");
            }} /><InlineFieldError message={fieldErrors.approve_threshold} /></label>
            <label>Escalate above <strong>{Math.round(thresholds.high * 100)}%</strong><input id="review_threshold" className={validationClass(fieldErrors, "review_threshold")} type="range" min="0.11" max="0.95" step="0.01" value={thresholds.high} onChange={event => {
              setConfig({ ...config, review_threshold: Number(event.target.value) });
              clearFieldError("approve_threshold");
              clearFieldError("review_threshold");
            }} /><InlineFieldError message={fieldErrors.review_threshold} /></label>
            <label>Raw biometric retention (days)<input id="biometric_retention_days" className={validationClass(fieldErrors, "biometric_retention_days")} type="number" min="1" max="3650" value={config.biometric_retention_days ?? 365} onChange={event => {
              setConfig({ ...config, biometric_retention_days: Number(event.target.value) });
              clearFieldError("biometric_retention_days");
            }} /><InlineFieldError message={fieldErrors.biometric_retention_days} /></label>
            <label>Standard maximum attempts<input id="max_attempts" className={validationClass(fieldErrors, "max_attempts")} type="number" min="1" step="1" value={config.max_attempts ?? 5} onChange={event => {
              setConfig({ ...config, max_attempts: Number(event.target.value) });
              clearFieldError("max_attempts");
            }} /><InlineFieldError message={fieldErrors.max_attempts} /></label>
            <label className="consent-label"><input id="enforce_max_attempts" type="checkbox" checked={Boolean(config.enforce_max_attempts ?? false)} onChange={event => setConfig({ ...config, enforce_max_attempts: event.target.checked })} /><span>Strictly Lock Candidate After Max Attempts</span></label>
            <p className="muted">When off (default), candidates can continue after the limit and are flagged for Analyst review.</p>
            <button className="btn primary full" disabled={busyAction !== null} onClick={() => void savePolicy()}>{busyAction === "policy" ? <><span className="loading-spinner" />Saving policy…</> : "Save Policy"}</button>
            <button className="btn secondary full" disabled={busyAction !== null} onClick={() => void resetCandidateAttempts()}>{busyAction === "attempts-reset" ? <><span className="loading-spinner" />Resetting attempts…</> : "Reset All Candidate Attempts"}</button>
          </section>
          <section className="card azure-config"><div className="card-heading"><div><span className="eyebrow">OPTIONAL AI</span><h2>Azure OpenAI GPT-5</h2></div><span className={config.azure_openai_endpoint ? "status-active" : "status-inactive"}>{config.azure_openai_endpoint ? "Configured" : "Local mode"}</span></div>
            <label>Azure endpoint<input id="azure_endpoint" className={validationClass(fieldErrors, "azure_endpoint")} placeholder="https://your-resource.openai.azure.com" value={config.azure_openai_endpoint || ""} onChange={event => {
              setConfig({ ...config, azure_openai_endpoint: event.target.value });
              clearFieldError("azure_endpoint");
            }} /><InlineFieldError message={fieldErrors.azure_endpoint} /></label>
            <label>API key<input id="azure_key" className={validationClass(fieldErrors, "azure_key")} type="password" autoComplete="new-password" placeholder={config.azure_openai_api_key ? "Configured — enter a replacement to update" : "Enter Azure OpenAI key"} value={azureApiKey} onChange={event => {
              setAzureApiKey(event.target.value);
              clearFieldError("azure_key");
            }} /><InlineFieldError message={fieldErrors.azure_key} /></label>
            <label>Deployment name<input id="azure_deployment" className={validationClass(fieldErrors, "azure_deployment")} value={config.azure_openai_deployment || "gpt-5"} onChange={event => {
              setConfig({ ...config, azure_openai_deployment: event.target.value });
              clearFieldError("azure_deployment");
            }} /><InlineFieldError message={fieldErrors.azure_deployment} /></label>
            <button className="btn primary full" disabled={busyAction !== null} onClick={() => void saveAzure()}>{busyAction === "azure-save" ? <><span className="loading-spinner" />Saving Azure configuration…</> : "Save Azure Configuration"}</button>
            <button className="btn secondary full" disabled={busyAction !== null} onClick={() => void testAzure()}>{busyAction === "azure-test" ? <><span className="loading-spinner" />Testing connection…</> : "Test Azure OpenAI connection"}</button>
          </section>
          <section className="card integrations"><div className="card-heading"><div><span className="eyebrow">INTEGRATIONS</span><h2>Microsoft Teams</h2></div></div>
            <label>Webhook URL<input id="teams_url" className={validationClass(fieldErrors, "teams_url")} type="url" value={teamsUrl} onChange={event => {
              setTeamsUrl(event.target.value);
              clearFieldError("teams_url");
            }} placeholder={config.teams_webhook_url ? "Configured — enter URL to test or replace" : "Enter an HTTPS Teams webhook"} /><InlineFieldError message={fieldErrors.teams_url} /></label>
            <button className="btn secondary full" disabled={busyAction !== null} onClick={() => void saveTeamsWebhook()}>{busyAction === "teams-save" ? <><span className="loading-spinner" />Saving webhook…</> : "Save webhook securely"}</button>
            <button className="btn secondary full" disabled={busyAction !== null} onClick={() => void testTeams()}>{busyAction === "teams-test" ? <><span className="loading-spinner" />Testing webhook…</> : "Test Adaptive Card"}</button>
            <button className="btn danger full" disabled={busyAction !== null} onClick={() => void resetDemo()}>{busyAction === "reset" ? <><span className="loading-spinner" />Resetting…</> : "Reset Demo Data"}</button>
          </section>
        </div>
        <section className="card audit-monitor">
          <div className="card-heading"><div><span className="eyebrow">GOVERNANCE</span><h2>Live Audit &amp; Activity Monitor</h2></div></div>
          <input className="search" aria-label="Search audit logs" placeholder="Search user email, action, or case ID..." value={auditQuery} onChange={event => setAuditQuery(event.target.value)} />
          <div className="audit-table-wrap"><table><thead><tr><th>Timestamp</th><th>Actor</th><th>Role</th><th>Action</th><th>Case ID</th><th>Details</th></tr></thead><tbody>
            {auditLogs.filter(row => `${row.actor_email} ${row.action} ${row.target_case_id ?? ""}`.toLowerCase().includes(auditQuery.toLowerCase())).map((row, index) => <tr key={`${row.timestamp}-${row.actor_email}-${index}`}><td>{new Date(row.timestamp).toLocaleString()}</td><td>{row.actor_email}</td><td>{row.actor_role}</td><td>{row.action}</td><td>{row.target_case_id ?? "—"}</td><td>{JSON.stringify(row.details)}</td></tr>)}
            {auditLogs.length === 0 && <tr><td colSpan={6}>No audit events have been recorded.</td></tr>}
          </tbody></table></div>
        </section>
      </main>
    </div>
  );
}

export default function AdminPage() {
  return <WorkspaceGuard role="ADMIN"><AdminWorkspace /></WorkspaceGuard>;
}
