"use client";

import { useEffect, useRef, useState } from "react";

export type CaptureValue = { file: File; challenge: string; virtualCam: boolean };

export default function WebcamCapture({ onCapture }: { onCapture: (value: CaptureValue) => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [challenge, setChallenge] = useState("BLINK");
  const [streamError, setStreamError] = useState("");
  const [detectedVirtualCam, setDetectedVirtualCam] = useState(false);
  const [recording, setRecording] = useState(false);
  const [cameraReady, setCameraReady] = useState(false);

  useEffect(() => {
    const challenges = ["TURN_LEFT", "TURN_RIGHT", "BLINK", "SMILE"];
    setChallenge(challenges[Math.floor(Math.random() * challenges.length)]);
    return () => streamRef.current?.getTracks().forEach(track => track.stop());
  }, []);

  async function startCamera() {
    setStreamError("");
    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        setStreamError("No webcam is available in this browser or VM. Upload an MP4 or WebM video instead.");
        return;
      }
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false });
      streamRef.current?.getTracks().forEach(track => track.stop());
      streamRef.current = stream;
      setCameraReady(true);
      if (videoRef.current) videoRef.current.srcObject = stream;
      const label = stream.getVideoTracks()[0]?.label || "";
      setDetectedVirtualCam(/OBS|ManyCam|Virtual/i.test(label));
    } catch (error) {
      const name = error instanceof DOMException ? error.name : "";
      setStreamError(name === "NotFoundError"
        ? "No webcam hardware detected. Upload an MP4 or WebM video instead."
        : "Webcam access failed. Check browser permission or upload a video instead.");
    }
  }

  function recordLivenessClip() {
    const stream = streamRef.current;
    if (!stream || typeof MediaRecorder === "undefined" || !MediaRecorder.isTypeSupported("video/webm")) {
      setStreamError("Live video recording is unavailable. Upload an MP4 or WebM video instead.");
      return;
    }
    setStreamError("");
    setRecording(true);
    const recorder = new MediaRecorder(stream, { mimeType: "video/webm" });
    const chunks: BlobPart[] = [];
    recorder.ondataavailable = event => {
      if (event.data.size) chunks.push(event.data);
    };
    recorder.onstop = () => {
      const file = new File(chunks, "live-liveness.webm", { type: "video/webm" });
      onCapture({ file, challenge, virtualCam: detectedVirtualCam });
      setRecording(false);
    };
    recorder.start();
    window.setTimeout(() => {
      if (recorder.state === "recording") recorder.stop();
    }, 5000);
  }

  return (
    <div className="capture-grid">
      <div className="video-shell">
        <video ref={videoRef} autoPlay muted playsInline />
        <div className="face-guide" />
      </div>
      <div>
        <div className="challenge-card"><span>ACTIVE LIVENESS</span><strong>{challenge.replace("_", " ")}</strong></div>
        {detectedVirtualCam && <div className="alert amber">Virtual camera detected</div>}
        {streamError && <div className="alert amber">{streamError}</div>}
        <div className="button-row">
          <button className="btn secondary" onClick={startCamera}>Start Live Camera</button>
          <button className="btn primary" disabled={!cameraReady || recording} onClick={recordLivenessClip}>{recording ? "Recording 5-second liveness..." : "Record Liveness Video"}</button>
        </div>
      </div>
    </div>
  );
}
