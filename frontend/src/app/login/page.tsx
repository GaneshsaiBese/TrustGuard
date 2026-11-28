"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register" | "forgot" | "reset">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [token, setToken] = useState("");
  const [message, setMessage] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setMessage("");
    try {
      if (mode === "login") {
        const data = await api<any>("/api/login", { method: "POST", body: JSON.stringify({ email, password }) });
        localStorage.setItem("trustguard_token", data.access_token);
        localStorage.setItem("trustguard_user", JSON.stringify(data.user));
        router.push(data.user.role === "ADMIN" ? "/admin" : data.user.role === "ANALYST" ? "/analyst" : "/candidate");
      } else if (mode === "register") {
        await api("/api/register", { method: "POST", body: JSON.stringify({ email, password, full_name: name }) });
        setMessage("Account created. Sign in to continue.");
        setMode("login");
      } else if (mode === "forgot") {
        const data = await api<any>("/api/forgot-password", { method: "POST", body: JSON.stringify({ email }) });
        setMessage(data.reset_token ? `Local reset token: ${data.reset_token}` : data.message);
        if (data.reset_token) setMode("reset");
      } else {
        await api("/api/reset-password", { method: "POST", body: JSON.stringify({ token, new_password: password }) });
        setMessage("Password reset. Sign in to continue.");
        setMode("login");
      }
    } catch (error: any) {
      setMessage(error.message);
    }
  }

  return (
    <main className="login-page">
      <aside className="login-rail">
        <div className="brand light"><span className="brand-mark">H</span><div><strong>HEXAWARE</strong><small>TRUSTGUARD</small></div></div>
        <div className="rail-content"><span>ENTERPRISE DEFENSE</span><h1>Secure digital onboarding</h1><p>Document, liveness and relationship intelligence in one decision workflow.</p></div>
      </aside>
      <section className="login-panel">
        <div className="login-content">
        <form className="auth-card" onSubmit={submit}>
          <div className="auth-heading">
            <h2>{mode === "login" ? "Welcome back" : mode === "register" ? "Create account" : mode === "forgot" ? "Forgot password" : "Reset password"}</h2>
            <p>Hexaware TrustGuard Identity Defense</p>
          </div>
          {mode === "register" && <label>Full name<input required value={name} onChange={e => setName(e.target.value)} /></label>}
          {mode !== "reset" && <label>Email<input type="email" required value={email} onChange={e => setEmail(e.target.value)} /></label>}
          {(mode === "login" || mode === "register" || mode === "reset") && <label>{mode === "reset" ? "New password" : "Password"}<input type="password" required value={password} onChange={e => setPassword(e.target.value)} /></label>}
          {mode === "reset" && <label>Reset token<input required value={token} onChange={e => setToken(e.target.value)} /></label>}
          {message && <div className="auth-message">{message}</div>}
          <button className="btn primary full" type="submit">{mode === "login" ? "Sign in" : mode === "register" ? "Create account" : mode === "forgot" ? "Generate local token" : "Reset password"}</button>
          <div className="auth-links">
            {mode === "login" && <><button type="button" onClick={() => setMode("register")}>Self-register</button><button type="button" onClick={() => setMode("forgot")}>Forgot password</button></>}
            {mode !== "login" && <button type="button" onClick={() => setMode("login")}>Back to sign in</button>}
          </div>
        </form>
        {mode === "login" && <aside className="demo-credentials">
          <strong>Demo accounts</strong>
          <span>Candidate: candidate@demo.com</span>
          <span>Analyst: analyst@hexaware.com</span>
          <span>Admin: admin@hexaware.com</span>
          <small>Password for all demo accounts: Hexaware@123</small>
        </aside>}
        </div>
      </section>
    </main>
  );
}
