"use client";

import { useState } from "react";
import {
  auth, AuthResult, changeTemporaryPassword, verifyFirstLogin,
} from "@/lib/api";

type LoginToken = Extract<AuthResult, { token: string }>;
type OtpChallenge = Extract<AuthResult, { requires_otp: true }>;

function redirectByRole(role: LoginToken["role"]) {
  window.location.replace(`/${role}`);
}

export default function LoginPage() {
  const [status, setStatus] = useState("");
  const [challenge, setChallenge] = useState<OtpChallenge>();
  const [mustChangePassword, setMustChangePassword] = useState(false);
  const [pendingToken, setPendingToken] = useState("");

  function finishLogin(result: LoginToken) {
    if (result.must_change_password) {
      setPendingToken(result.token);
      setMustChangePassword(true);
      setStatus("Choose a new password to finish activating your account.");
      return;
    }
    localStorage.setItem("token", result.token);
    redirectByRole(result.role);
  }

  async function submitLogin(form: FormData) {
    setStatus("");
    try {
      const result = await auth(
        String(form.get("email")).trim(),
        String(form.get("password")),
      );
      if ("requires_otp" in result) {
        setChallenge(result);
        setStatus(`Enter the code sent to ${result.delivery_address}.`);
        return;
      }
      finishLogin(result);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function submitCode(form: FormData) {
    if (!challenge) return;
    setStatus("");
    try {
      const result = await verifyFirstLogin(
        challenge.challenge,
        String(form.get("code")).trim(),
      );
      setChallenge(undefined);
      finishLogin(result);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function submitNewPassword(form: FormData) {
    const password = String(form.get("password"));
    const confirmation = String(form.get("confirm"));
    if (password !== confirmation) {
      setStatus("The passwords do not match.");
      return;
    }
    setStatus("");
    try {
      const result = await changeTemporaryPassword(password, pendingToken);
      localStorage.setItem("token", result.token);
      redirectByRole(result.role);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <main className="mx-auto max-w-sm p-8">
      <h1 className="mb-4 text-2xl font-bold">CoLearn</h1>
      {mustChangePassword ? (
        <form action={submitNewPassword} className="flex flex-col gap-2">
          <h2 className="font-semibold">Set your new password</h2>
          <input name="password" type="password" placeholder="New password (12+ characters)"
            minLength={12} maxLength={72} required className="rounded border p-2" />
          <input name="confirm" type="password" placeholder="Confirm new password"
            minLength={12} maxLength={72} required className="rounded border p-2" />
          <button className="rounded bg-blue-600 p-2 text-white">Change password</button>
        </form>
      ) : challenge ? (
        <form action={submitCode} className="flex flex-col gap-2">
          <h2 className="font-semibold">Verify your personal email</h2>
          <p className="text-sm">The six-digit code expires in 10 minutes.</p>
          <input name="code" inputMode="numeric" pattern="[0-9]{6}" minLength={6} maxLength={6}
            placeholder="Verification code" required className="rounded border p-2" />
          <button className="rounded bg-blue-600 p-2 text-white">Verify code</button>
          <button type="button" onClick={() => setChallenge(undefined)} className="text-sm underline">
            Back to login
          </button>
        </form>
      ) : (
        <form action={submitLogin} className="flex flex-col gap-2">
          <input name="email" type="email" placeholder="Email" required className="rounded border p-2" />
          <input name="password" type="password" placeholder="Password"
            minLength={8} required className="rounded border p-2" />
          <button className="rounded bg-blue-600 p-2 text-white">Log in</button>
        </form>
      )}
      <p className="mt-3" role="status">{status}</p>
    </main>
  );
}
