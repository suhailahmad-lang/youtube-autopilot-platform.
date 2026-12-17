"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function VerifyEmailPage() {
  const [token, setToken] = useState("");
  const [notice, setNotice] = useState("Checking verification link…");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const value = new URLSearchParams(window.location.hash.slice(1)).get("token") || "";
    setToken(value);
    if (!value) setNotice("Verification token is missing. Request a fresh email from the sign-in page.");
  }, []);
  async function verify() {
    setBusy(true); setNotice("");
    try {
      const response = await fetch(API + "/auth/email-verification/confirm", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Verification failed (" + response.status + ")");
      setNotice(data.message || "Email verified. You can now sign in.");
      setToken(""); window.history.replaceState(null, "", "/verify-email");
    } catch (error) { setNotice(error instanceof Error ? error.message : "Verification failed"); }
    finally { setBusy(false); }
  }
  return <main className="auth-shell"><section className="auth-card"><div className="brand-mark">✓</div><p className="eyebrow">ACCOUNT SECURITY</p><h1>Verify your email</h1><p className="muted">Confirm your email address to activate sign-in for your account.</p><p className="notice">{notice}</p>{token && <button disabled={busy} onClick={verify}>{busy ? "Verifying…" : "Verify email address"}</button>}<Link className="text-button" href="/">Return to sign in</Link></section></main>;
}
