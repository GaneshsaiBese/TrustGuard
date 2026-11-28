"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function Home() {
  const router = useRouter();
  useEffect(() => {
    const saved = localStorage.getItem("trustguard_user");
    if (!saved) {
      router.replace("/login");
      return;
    }
    const role = JSON.parse(saved).role;
    router.replace(role === "ADMIN" ? "/admin" : role === "ANALYST" ? "/analyst" : "/candidate");
  }, [router]);
  return <main className="page-loading">Loading TrustGuard...</main>;
}
