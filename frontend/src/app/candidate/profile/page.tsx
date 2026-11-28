"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Navbar from "@/components/Navbar";
import ValidationAlert, { focusFirstInvalid, InlineFieldError, validationClass, type ValidationErrors } from "@/components/ValidationAlert";
import WorkspaceGuard from "@/components/WorkspaceGuard";
import { api } from "@/lib/api";

function CandidateProfile() {
  const router = useRouter();
  const [profile, setProfile] = useState<any>(null);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [savingPassword, setSavingPassword] = useState(false);
  const [purging, setPurging] = useState(false);
  const [validationErrors, setValidationErrors] = useState<ValidationErrors>({});

  function validate(errors: ValidationErrors): boolean {
    setValidationErrors(errors);
    if (Object.keys(errors).length) {
      focusFirstInvalid(Object.keys(errors)[0]);
      return false;
    }
    return true;
  }

  function clearValidation(...fields: string[]) {
    setValidationErrors(current => {
      const next = { ...current };
      fields.forEach(field => delete next[field]);
      return next;
    });
  }

  async function loadProfile() {
    setProfile(await api<any>("/api/profile"));
  }

  useEffect(() => {
    loadProfile().catch(cause => setError(cause instanceof Error ? cause.message : "Could not load profile"));
  }, []);

  async function saveSettings(event: FormEvent) {
    event.preventDefault();
    if (!profile) return;
    const email = String(profile.notification_email || "").trim();
    const errors: ValidationErrors = {};
    if (!email) errors.notification_email = "Notification email is required.";
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) errors.notification_email = "Enter a valid notification email address.";
    if (!validate(errors)) return;
    setSaving(true);
    setMessage("");
    setError("");
    try {
      await api("/api/profile", {
        method: "PATCH",
        body: JSON.stringify({
          notification_email: email,
          email_alerts: profile.email_alerts,
          status_alerts: profile.status_alerts,
        }),
      });
      setMessage("Notification settings saved.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save settings");
    } finally { setSaving(false); }
  }

  async function changePassword(event: FormEvent) {
    event.preventDefault();
    const errors: ValidationErrors = {};
    if (!currentPassword) errors.current_password = "Current password is required.";
    if (!newPassword) errors.new_password = "New password is required.";
    else if (newPassword.length < 8 || !/[A-Z]/.test(newPassword) || !/\d/.test(newPassword) || !/[^A-Za-z0-9]/.test(newPassword)) {
      errors.new_password = "Use at least 8 characters with an uppercase letter, a number, and a symbol.";
    }
    if (!confirmPassword) errors.confirm_password = "Please confirm your new password.";
    else if (confirmPassword !== newPassword) errors.confirm_password = "The new passwords do not match.";
    if (!validate(errors)) return;
    setMessage("");
    setError("");
    setSavingPassword(true);
    try {
      await api("/api/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      localStorage.removeItem("trustguard_token");
      localStorage.removeItem("trustguard_user");
      router.replace("/login");
    } catch (cause) {
      const errorMessage = cause instanceof Error ? cause.message : "Password change failed";
      if (/current password|incorrect password|invalid password/i.test(errorMessage)) {
        setValidationErrors({ current_password: errorMessage });
        focusFirstInvalid("current_password");
      } else {
        setError(errorMessage);
      }
    } finally {
      setSavingPassword(false);
    }
  }

  async function purgeBiometrics() {
    if (!window.confirm("Permanently delete your raw ID and selfie/video evidence, retaining only an audit hash?")) return;
    setMessage("");
    setError("");
    setPurging(true);
    try {
      const result = await api<any>("/api/biometrics/purge", { method: "POST", body: "{}" });
      setMessage(`${result.message}. ${result.files_removed} local evidence file(s) removed.`);
      await loadProfile();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Biometric purge failed");
    } finally {
      setPurging(false);
    }
  }

  return (
    <div className="app-shell">
      <Navbar title="Account & Privacy Settings" />
      <main className="workspace profile-workspace">
        <div className="profile-heading"><span className="eyebrow">CANDIDATE ACCOUNT</span><h1>Security & privacy</h1><p>Manage sign-in protection, onboarding notifications and biometric data rights.</p></div>
        {message && <div className="feedback-banner success" role="status">{message}</div>}
        {error && <div className="alert red" role="alert">{error}</div>}
        {profile && <ValidationAlert errors={validationErrors} />}
        {profile && <div className="profile-grid">
          <section className="card">
            <h2>Change password</h2>
            <p className="muted">Use at least 8 characters with an uppercase letter, a number and a symbol. Changing your password revokes existing sessions.</p>
            <form noValidate onSubmit={changePassword}>
              <label>Current password<input id="current_password" className={validationClass(validationErrors, "current_password")} type="password" autoComplete="current-password" value={currentPassword} onChange={event => {
                setCurrentPassword(event.target.value);
                clearValidation("current_password");
              }} /><InlineFieldError message={validationErrors.current_password} /></label>
              <label>New password<input id="new_password" className={validationClass(validationErrors, "new_password")} type="password" autoComplete="new-password" value={newPassword} onChange={event => {
                setNewPassword(event.target.value);
                clearValidation("new_password", "confirm_password");
              }} /><InlineFieldError message={validationErrors.new_password} /></label>
              <label>Confirm new password<input id="confirm_password" className={validationClass(validationErrors, "confirm_password")} type="password" autoComplete="new-password" value={confirmPassword} onChange={event => {
                setConfirmPassword(event.target.value);
                clearValidation("confirm_password");
              }} /><InlineFieldError message={validationErrors.confirm_password} /></label>
              <button className="btn primary" type="submit" disabled={savingPassword}>{savingPassword ? <><span className="loading-spinner" />Changing password…</> : "Change password"}</button>
            </form>
          </section>
          <section className="card">
            <h2>Email & notifications</h2>
            <p><strong>Account email:</strong> {profile.email}</p>
            <form noValidate onSubmit={saveSettings}>
              <label>Notification email<input id="notification_email" className={validationClass(validationErrors, "notification_email")} type="email" value={profile.notification_email || ""} onChange={event => {
                setProfile({ ...profile, notification_email: event.target.value });
                setValidationErrors(current => {
                  const next = { ...current };
                  delete next.notification_email;
                  return next;
                });
              }} /><InlineFieldError message={validationErrors.notification_email} /></label>
              <label className="toggle-label"><input type="checkbox" checked={profile.email_alerts} onChange={event => setProfile({ ...profile, email_alerts: event.target.checked })} /><span>Email alerts</span></label>
              <label className="toggle-label"><input type="checkbox" checked={profile.status_alerts} onChange={event => setProfile({ ...profile, status_alerts: event.target.checked })} /><span>Onboarding status alerts</span></label>
              <button className="btn primary" type="submit" disabled={saving}>{saving ? <><span className="loading-spinner" />Saving…</> : "Save notification settings"}</button>
            </form>
            <p className="profile-meta"><strong>Last login:</strong> {profile.last_login_at ? new Date(profile.last_login_at).toLocaleString() : "Not recorded"}</p>
          </section>
          <section className="card privacy-card">
            <h2>DPDP biometric consent & right to erasure</h2>
            <p>Policy version: <strong>{profile.biometric_consent_policy || "No consent recorded"}</strong></p>
            <p>Consent timestamp: {profile.biometric_consent_at ? new Date(profile.biometric_consent_at).toLocaleString() : "No consent recorded"}</p>
            <p>Raw biometric purge: {profile.raw_biometrics_purged_at ? new Date(profile.raw_biometrics_purged_at).toLocaleString() : "Not requested"}</p>
            <p className="muted">Purging removes stored ID images, selfie/video files, representative frames and ELA heatmaps from your cases. Case audit history remains with a SHA-256 integrity digest.</p>
            <button className="btn danger" disabled={purging} onClick={purgeBiometrics}>{purging ? <><span className="loading-spinner" />Purging…</> : "Purge My Raw Biometrics (Retain Audit Hash Only)"}</button>
          </section>
        </div>}
      </main>
    </div>
  );
}

export default function CandidateProfilePage() {
  return <WorkspaceGuard role="CANDIDATE"><CandidateProfile /></WorkspaceGuard>;
}
