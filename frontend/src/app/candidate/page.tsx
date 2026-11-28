"use client";

import { ChangeEvent, CSSProperties, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Navbar from "@/components/Navbar";
import ValidationAlert, { focusFirstInvalid, InlineFieldError, validationClass, type ValidationErrors } from "@/components/ValidationAlert";
import WebcamCapture, { CaptureValue } from "@/components/WebcamCapture";
import WorkspaceGuard from "@/components/WorkspaceGuard";
import { api, uploadFile } from "@/lib/api";

type UploadedMedia = { path: string; filename: string };
type CandidateStatus = {
  latest: any;
  attempt_count: number;
  max_attempts: number;
  remaining_attempts: number;
  enforce_max_attempts: boolean;
  soft_limit_exceeded: boolean;
  locked: boolean;
  approved: boolean;
};
type CandidateNotification = { id: number; title: string; message: string; severity: string; is_read: boolean };

function CandidateWorkspace() {
  const router = useRouter();
  const editingRef = useRef(false);
  const [step, setStep] = useState(1);
  const [onboardingType, setOnboardingType] = useState("EMPLOYEE");
  const [form, setForm] = useState({ full_name: "", email: "", dob: "", employee_id: "", nationality: "India" });
  const [offer, setOffer] = useState<any>(null);
  const [idUpload, setIdUpload] = useState<UploadedMedia | null>(null);
  const [photoUpload, setPhotoUpload] = useState<UploadedMedia | null>(null);
  const [videoUpload, setVideoUpload] = useState<UploadedMedia | null>(null);
  const [captureMetadata, setCaptureMetadata] = useState({ challenge: "BLINK", virtualCam: false });
  const [consented, setConsented] = useState(false);
  const [status, setStatus] = useState<CandidateStatus>({
    latest: null, attempt_count: 0, max_attempts: 5, remaining_attempts: 5,
    enforce_max_attempts: false, soft_limit_exceeded: false, locked: false, approved: false,
  });
  const [notifications, setNotifications] = useState<CandidateNotification[]>([]);
  const [showResult, setShowResult] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [validationErrors, setValidationErrors] = useState<ValidationErrors>({});

  function updateFormField(field: keyof typeof form, value: string) {
    setForm(current => ({ ...current, [field]: value }));
    setValidationErrors(current => {
      const next = { ...current };
      delete next[field];
      return next;
    });
  }

  function validateDetails(): boolean {
    const errors: ValidationErrors = {};
    const today = new Date().toISOString().split("T")[0];
    if (!form.full_name.trim()) errors.full_name = "Full Name is required";
    if (!form.dob || form.dob < "1940-01-01" || form.dob >= today) errors.dob = "Valid past Date of Birth is required";
    if (!form.employee_id.trim()) errors.employee_id = "Government ID Number is required";
    setValidationErrors(errors);
    if (Object.keys(errors).length) {
      focusFirstInvalid(Object.keys(errors)[0]);
      return false;
    }
    return true;
  }

  function validateMedia(): boolean {
    const errors: ValidationErrors = {};
    if (!idUpload?.path) errors.id_document = "Please upload your Government ID document";
    if (!videoUpload?.path) errors.video = "Please upload or record your Selfie/Video-KYC";
    setValidationErrors(errors);
    if (Object.keys(errors).length) {
      focusFirstInvalid(Object.keys(errors)[0]);
      return false;
    }
    return true;
  }

  async function refreshStatus() {
    const data = await api<CandidateStatus>("/api/my-status");
    setStatus(data);
    if (data.latest && !editingRef.current) setShowResult(true);
    return data;
  }

  async function refreshNotifications() {
    const data = await api<{ notifications: CandidateNotification[]; unread_count: number }>("/api/notifications");
    setNotifications(data.notifications);
  }

  useEffect(() => {
    let active = true;
    Promise.all([api<any>("/api/me"), api<any>("/api/hr-offer"), api<CandidateStatus>("/api/my-status"), api<{ notifications: CandidateNotification[] }>("/api/notifications")])
      .then(([user, hr, candidateStatus, notificationData]) => {
        if (!active) return;
        setForm(current => ({
          ...current,
          full_name: hr.found ? hr.expected_name : user.name,
          email: user.email,
          dob: hr.found ? hr.expected_dob : current.dob,
        }));
        if (hr.found) setOffer(hr);
        setStatus(candidateStatus);
        setNotifications(notificationData.notifications);
        if (candidateStatus.latest) setShowResult(true);
      })
      .catch(() => { if (active) setError("Unable to load your candidate onboarding details."); });
    const handleFocus = () => { void refreshStatus().catch(() => undefined); };
    const timer = window.setInterval(() => {
      void refreshStatus().catch(() => undefined);
      void refreshNotifications().catch(() => undefined);
    }, 5000);
    window.addEventListener("focus", handleFocus);
    return () => {
      active = false;
      window.clearInterval(timer);
      window.removeEventListener("focus", handleFocus);
    };
  }, []);

  async function saveUpload(endpoint: string, file: File, kind: "id" | "photo" | "video") {
    setUploading(true);
    setError("");
    try {
      const saved = await uploadFile(endpoint, file);
      if (kind === "id") setIdUpload({ path: saved.path, filename: saved.filename });
      else if (kind === "photo") setPhotoUpload({ path: saved.path, filename: saved.filename });
      else setVideoUpload({ path: saved.path, filename: saved.filename });
      if (kind === "id" || kind === "video") {
        const field = kind === "id" ? "id_document" : "video";
        setValidationErrors(current => {
          const next = { ...current };
          delete next[field];
          return next;
        });
      }
    } catch (uploadError) {
      setError(uploadError instanceof Error ? uploadError.message : "Media upload failed");
    } finally {
      setUploading(false);
    }
  }

  function handleIdFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) void saveUpload("/api/upload/id-document", file, "id");
    event.target.value = "";
  }

  function handlePhotoFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) void saveUpload("/api/upload/candidate-photo", file, "photo");
    event.target.value = "";
  }

  function handleVideoFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) {
      setCaptureMetadata({ challenge: "BLINK", virtualCam: false });
      void saveUpload("/api/upload/selfie-media", file, "video");
    }
    event.target.value = "";
  }

  async function handleWebcamCapture(capture: CaptureValue) {
    setUploading(true);
    setError("");
    try {
      const saved = await uploadFile("/api/upload/selfie-media", capture.file);
      setVideoUpload({ path: saved.path, filename: saved.filename });
      setCaptureMetadata({ challenge: capture.challenge, virtualCam: capture.virtualCam });
      setValidationErrors(current => {
        const next = { ...current };
        delete next.video;
        return next;
      });
    } catch (uploadError) {
      setError(uploadError instanceof Error ? uploadError.message : "Webcam media upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function beginReupload(notificationId?: number) {
    if (notificationId !== undefined) {
      try {
        await api(`/api/notifications/${notificationId}/read`, { method: "POST", body: "{}" });
        setNotifications(current => current.map(item => item.id === notificationId ? { ...item, is_read: true } : item));
      } catch (readError) {
        setError(readError instanceof Error ? readError.message : "Unable to mark the alert as read.");
        return;
      }
    }
    editingRef.current = true;
    setShowResult(false);
    setStatus(current => ({ ...current, latest: null }));
    setStep(1);
    setIdUpload(null);
    setPhotoUpload(null);
    setVideoUpload(null);
    setConsented(false);
    setError("");
  }

  async function submit() {
    if (loading || uploading) return;
    const idImagePath = idUpload?.path;
    const videoPath = videoUpload?.path;
    const errors: ValidationErrors = {};
    if (!idImagePath) errors.id_document = "Please upload your Government ID document";
    if (!videoPath) errors.video = "Please upload or record your Selfie/Video-KYC";
    if (!consented) errors.consent = "You must accept the DPDP biometric privacy consent before submitting.";
    setValidationErrors(errors);
    if (Object.keys(errors).length) {
      focusFirstInvalid(Object.keys(errors)[0]);
      return;
    }
    if (status.locked) {
      setError(`Maximum ${status.max_attempts} verification attempts reached. Your case is locked for HR/Compliance manual review.`);
      return;
    }
    if (!idImagePath || !videoPath) return;
    setLoading(true);
    setError("");
    try {
      const result = await api<any>("/api/submit", {
        method: "POST",
        body: JSON.stringify({
          onboarding_type: onboardingType,
          ...form,
          id_image_path: idImagePath,
          photo_image_path: photoUpload?.path || null,
          selfie_image_path: videoPath,
          challenge_type: captureMetadata.challenge,
          virtual_cam_flag: captureMetadata.virtualCam,
          device_hash: `browser-${btoa(form.email).slice(0, 20)}`,
          doc_id: form.employee_id,
          offer_id: offer?.offer_id,
          biometric_consent: consented,
        }),
      });
      editingRef.current = false;
      setStatus(await refreshStatus());
      setStatus(current => ({ ...current, latest: result }));
      setShowResult(true);
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "Submission failed");
    } finally {
      setLoading(false);
    }
  }

  const mediaReady = Boolean(idUpload?.path && videoUpload?.path);
  const latest = status.latest;
  const recaptureNotification = notifications.find(item => !item.is_read && item.title === "Re-upload requested");
  const activeReupload = latest?.status === "RECAPTURE_REQUESTED" || latest?.status === "RECAPTURE";
  const showReuploadAlert = !editingRef.current && Boolean(recaptureNotification || activeReupload);
  const softLimitExceeded = status.soft_limit_exceeded
    || (!status.enforce_max_attempts && status.attempt_count >= status.max_attempts);
  const candidateBadge = status.approved || latest?.decision === "APPROVED" || latest?.status === "APPROVED"
      ? "Approved"
      : latest?.decision === "REJECTED" || latest?.status === "REJECTED"
        ? "Not Approved"
        : status.locked
          ? "Locked - Max Attempts"
          : latest?.status === "RECAPTURE" || latest?.status === "RECAPTURE_REQUESTED"
            ? "Re-Upload Requested"
            : "Under HR/Analyst Review";
  const canReupload = (!status.enforce_max_attempts || status.attempt_count < status.max_attempts)
    && !status.approved && latest?.status !== "APPROVED" && latest?.decision !== "APPROVED";

  return (
    <div className="app-shell">
      <Navbar title="Digital Onboarding" />
      <main className="workspace candidate-workspace">
        {showReuploadAlert && <section className="candidate-reupload-alert" role="alert">
          <div><strong>Analyst requested a re-upload</strong><p>{recaptureNotification?.message || latest?.remarks}</p><small>{softLimitExceeded ? `Attempt ${status.attempt_count} (Standard limit of ${status.max_attempts} exceeded — flagged for Analyst review)` : `${status.remaining_attempts} of ${status.max_attempts} attempts remaining`}</small></div>
          <button className="btn primary" disabled={!canReupload} onClick={() => void beginReupload(recaptureNotification?.id)}>Re-Upload Now</button>
        </section>}
        {showResult && latest ? (
          <section className="card candidate-result">
            <div className="card-heading">
              <div><span className="eyebrow">IDENTITY VERIFICATION</span><h2>Your verification status</h2></div>
              <span className={`risk-badge ${status.approved ? "emerald" : status.locked ? "red" : "amber"}`}>{candidateBadge}</span>
            </div>
            <div className="result-pane candidate-clean-result">
              <div className="score-ring" style={{ "--score": `${(1 - Number(latest.risk_score || 0)) * 360}deg` } as CSSProperties}>
                <strong>{Math.round((1 - Number(latest.risk_score || 0)) * 100)}%</strong><span>Identity verification score</span>
              </div>
              <div className="attempt-counter"><strong>Attempt {status.attempt_count} / {status.max_attempts}</strong><span>{softLimitExceeded ? "Additional attempts flagged for Analyst review" : `${status.remaining_attempts} remaining`}</span></div>
              {softLimitExceeded && <div className="feedback-banner info">Attempt {status.attempt_count} (Standard limit of {status.max_attempts} exceeded — flagged for Analyst review)</div>}
              <p className="candidate-remarks">{latest.remarks}</p>
              {status.locked && !status.approved && <div className="alert red">Maximum {status.max_attempts} verification attempts reached. Your case is locked for HR/Compliance manual review.</div>}
              <div className="submit-row">
                <button className="btn secondary" onClick={() => {
                  localStorage.removeItem("trustguard_token");
                  localStorage.removeItem("trustguard_user");
                  router.push("/login");
                }}>Save &amp; Exit</button>
                <button className="btn primary" disabled={!canReupload} onClick={() => void beginReupload(recaptureNotification?.id)}>Re-Upload Documents</button>
              </div>
            </div>
          </section>
        ) : (
          <section className="card wizard-card">
            <div className="stepper">
              {[1, 2, 3].map(number => (
                <button key={number} className={step === number ? "active" : step > number ? "complete" : ""} onClick={() => {
                  if (number === 1 || (number === 2 && step >= 2 && !status.locked) || (number === 3 && mediaReady && !status.locked)) setStep(number);
                }}>
                  <span>{number}</span>{["HR Offer & Details", "ID & Video", "Consent & Submit"][number - 1]}
                </button>
              ))}
            </div>
            <ValidationAlert errors={validationErrors} />
            {softLimitExceeded && <div className="feedback-banner info">Attempt {status.attempt_count} (Standard limit of {status.max_attempts} exceeded — flagged for Analyst review)</div>}
            {step === 1 && <>
              <div className="card-heading"><div><span className="eyebrow">STEP 1</span><h2>HR offer and personal details</h2></div></div>
              {offer ? <div className="offer-summary"><strong>{offer.offer_id}</strong><span>{offer.role_title} · {offer.department} · Joining {offer.joining_date}</span></div> : <p className="muted">No linked HR offer was found. Your details will be reviewed by HR.</p>}
              <div className="segmented">
                <button className={onboardingType === "EMPLOYEE" ? "active" : ""} onClick={() => setOnboardingType("EMPLOYEE")}>Employee</button>
                <button className={onboardingType === "CONTRACTOR" ? "active" : ""} onClick={() => setOnboardingType("CONTRACTOR")}>Contractor / Vendor</button>
              </div>
              <div className="form-grid">
                <label>Full name<input id="full_name" className={validationClass(validationErrors, "full_name")} required value={form.full_name} onChange={event => updateFormField("full_name", event.target.value)} /><InlineFieldError message={validationErrors.full_name} /></label>
                <label>Account email<input readOnly type="email" value={form.email} /></label>
                <label>Date of birth<input id="dob" className={validationClass(validationErrors, "dob")} required type="date" min="1940-01-01" max={new Date().toISOString().split("T")[0]} value={form.dob} onChange={event => updateFormField("dob", event.target.value)} /><InlineFieldError message={validationErrors.dob} /></label>
                <label>Government ID number<input id="employee_id" className={validationClass(validationErrors, "employee_id")} required value={form.employee_id} onChange={event => updateFormField("employee_id", event.target.value)} /><InlineFieldError message={validationErrors.employee_id} /></label>
              </div>
              <button className="btn primary next" onClick={() => { if (validateDetails()) setStep(2); }}>Continue</button>
            </>}
            {step === 2 && <>
              <div className="card-heading"><div><span className="eyebrow">STEP 2</span><h2>ID, optional photograph and required video</h2></div></div>
              <div className={`upload-zone ${validationClass(validationErrors, "id_document")}`}><strong>ID document image</strong><p>Upload a clear government ID image (JPG or PNG).</p><input id="id_document" type="file" accept=".jpg,.jpeg,.png,image/jpeg,image/png" onChange={handleIdFile} /><small>{idUpload?.filename || "No ID document selected"}</small><InlineFieldError message={validationErrors.id_document} /></div>
              <section className="media-option">
                <h3>Your photograph (optional)</h3>
                <p className="muted">Optionally add a recent JPG or PNG photograph. This does not replace the required video.</p>
                <input type="file" accept=".jpg,.jpeg,.png,image/jpeg,image/png" onChange={handlePhotoFile} />
                <div className="selected-media"><strong>Photograph:</strong> {photoUpload?.filename || "No photograph selected (optional)"}</div>
              </section>
              <section className="media-option">
                <h3>Video verification (required)</h3>
                <p className="muted">Record a short liveness video now or upload an MP4/WebM video. A video is required; photos are not accepted here.</p>
                <WebcamCapture onCapture={handleWebcamCapture} />
                <div className={validationClass(validationErrors, "video")}><label>Or upload a video<input id="video" type="file" accept=".mp4,.webm,video/mp4,video/webm" onChange={handleVideoFile} /></label><InlineFieldError message={validationErrors.video} /></div>
                <div className="selected-media"><strong>Required video:</strong> {videoUpload?.filename || "No video selected"}</div>
              </section>
              {error && <div className="alert red">{error}</div>}
              <div className="submit-row">
                <button className="btn secondary" onClick={() => setStep(1)}>Back</button>
                <button className="btn primary" disabled={uploading} onClick={() => { if (validateMedia()) setStep(3); }}>{uploading ? <><span className="loading-spinner" />Preparing media…</> : "Continue to consent"}</button>
              </div>
            </>}
            {step === 3 && <>
              <div className="card-heading"><div><span className="eyebrow">STEP 3</span><h2>Biometric consent and submit</h2></div></div>
              <div className="attempt-counter"><strong>Attempt {status.attempt_count + 1} of {status.max_attempts}</strong><span>Final review decisions are made by HR/Analyst staff.</span></div>
              <label className={`consent-label ${validationClass(validationErrors, "consent")}`}><input id="consent" type="checkbox" checked={consented} onChange={event => {
                setConsented(event.target.checked);
                if (event.target.checked) setValidationErrors(current => {
                  const next = { ...current };
                  delete next.consent;
                  return next;
                });
              }} />
                <span>I explicitly consent to document, optional photograph and required video biometric processing for identity verification under policy DPDP-2026.1. I understand the purpose and may request raw biometric erasure after verification.</span>
              </label>
              <InlineFieldError message={validationErrors.consent} />
              {error && <div className="alert red">{error}</div>}
              <div className="submit-row">
                <button className="btn secondary" onClick={() => setStep(2)}>Back to documents</button>
                <button className="btn primary" disabled={uploading || loading} onClick={submit}>{loading ? <><span className="loading-spinner" />Verifying…</> : uploading ? <><span className="loading-spinner" />Preparing media…</> : "Submit & Verify"}</button>
              </div>
            </>}
          </section>
        )}
        {!showResult && <p className="muted candidate-attempt-note">Previous attempts: {status.attempt_count} / {status.max_attempts}</p>}
        {error && !showResult && <div className="alert red">{error}</div>}
      </main>
    </div>
  );
}

export default function CandidatePage() {
  return <WorkspaceGuard role="CANDIDATE"><CandidateWorkspace /></WorkspaceGuard>;
}
