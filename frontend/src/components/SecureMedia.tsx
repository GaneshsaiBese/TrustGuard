"use client";

import { useEffect, useState } from "react";
import { assetUrl, token } from "@/lib/api";

export default function SecureMedia({
  path,
  alt,
  video = false,
  className,
}: {
  path: string | null | undefined;
  alt: string;
  video?: boolean;
  className?: string;
}) {
  const [source, setSource] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let objectUrl = "";
    setSource("");
    setError("");
    if (!path) {
      setError("Media is unavailable or has been purged");
      return;
    }
    fetch(assetUrl(path), { headers: { Authorization: `Bearer ${token()}` } })
      .then(async response => {
        if (!response.ok) throw new Error(response.status === 403 ? "Media access denied" : "Media unavailable");
        return response.blob();
      })
      .then(blob => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setSource(objectUrl);
      })
      .catch(cause => {
        if (active) setError(cause instanceof Error ? cause.message : "Media unavailable");
      });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);

  if (error) return <div className={className} role="status">{error}</div>;
  if (!source) return <div className={className} role="status">Loading protected media…</div>;
  return video
    ? <video className={className} src={source} controls preload="metadata" />
    : <img className={className} src={source} alt={alt} />;
}
