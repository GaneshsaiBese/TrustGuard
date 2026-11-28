"use client";

import { ReactNode, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, AuthUser, token } from "@/lib/api";

const roleHome: Record<AuthUser["role"], string> = {
  CANDIDATE: "/candidate",
  ANALYST: "/analyst",
  ADMIN: "/admin",
};

export default function WorkspaceGuard({ role, children }: { role: AuthUser["role"]; children: ReactNode }) {
  const router = useRouter();
  const [authorized, setAuthorized] = useState(false);

  useEffect(() => {
    let active = true;
    if (!token()) {
      router.replace("/login");
      return () => { active = false; };
    }
    api<AuthUser>("/api/me")
      .then(user => {
        if (!active) return;
        localStorage.setItem("trustguard_user", JSON.stringify(user));
        const authorized = user.role === role || (role === "ANALYST" && user.role === "ADMIN");
        if (!authorized) {
          router.replace(roleHome[user.role]);
          return;
        }
        setAuthorized(true);
      })
      .catch(() => {
        if (!active) return;
        localStorage.removeItem("trustguard_token");
        localStorage.removeItem("trustguard_user");
        router.replace("/login");
      });
    return () => { active = false; };
  }, [role, router]);

  return authorized ? children : <main className="page-loading">Verifying workspace access...</main>;
}
