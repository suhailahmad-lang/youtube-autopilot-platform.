"use client";

import { FormEvent, useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function ResetPasswordPage() {
  const [token, setToken] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setToken(new URLSearchParams(window.location.hash.slice(1)).get("token") || "");
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setNotice("");
    const endpoint = token ? "/auth/password-reset/confirm" : "/auth/password-reset/request";
    const body = token ? { token, new_password: password } : { email };
    try {
      const response = await fetch(`${API}${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
      setNotice(data.message || "Request completed.");
      if (token && response.ok) {
        setPassword("");
        setToken("");
        window.history.replaceState({}, "", "/reset-password");
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Password reset could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-shell">
      <section className="auth-card">
        <div className="brand-mark">▶</div>
        <p className="eyebrow">ACCOUNT SECURITY</p>
        <h1>{token ? "Choose a new password" : "Reset your password"}</h1>
        <p className="muted">
          {token
            ? "Use a new password with at least 12 characters. This reset link can only be used once."
            : "Enter the email address for your account. If it matches, reset instructions will be sent."}
        </p>
        <form onSubmit={submit} className="stack">
          {token ? (
            <label>
              New password
              <input
                type="password"
                required
                minLength={12}
                maxLength={1024}
                autoComplete="new-password"
                value={password}
                onChange={event => setPassword(event.target.value)}
                placeholder="At least 12 characters"
              />
            </label>
          ) : (
            <label>
              Email
              <input
                type="email"
                required
                maxLength={320}
                autoComplete="email"
                value={email}
                onChange={event => setEmail(event.target.value)}
                placeholder="you@example.com"
              />
            </label>
          )}
          <button disabled={busy}>
            {busy ? "Please wait…" : token ? "Update password" : "Send reset instructions"}
          </button>
        </form>
        {notice && <p className="notice">{notice}</p>}
        <button className="text-button" onClick={() => window.location.assign("/")}>
          Back to sign in
        </button>
      </section>
    </main>
  );
}
