"use client";

import { useState } from "react";
import { auth } from "@/lib/api";
import { getAuthSession } from "@/lib/auth";

export default function LoginPage() {
  const [status, setStatus] = useState("");

  async function submit(path: "login" | "register", form: FormData) {
    const email = String(form.get("email"));
    const password = String(form.get("password"));
    try {
      if (path === "register") await auth("register", email, password);
      const { token } = await auth("login", email, password);
      localStorage.setItem("token", token);
      const session = getAuthSession();
      window.location.replace(session?.role === "teacher" ? "/teacher" : "/student");
    } catch (e) {
      setStatus((e as Error).message);
    }
  }

  return (
    <main className="mx-auto max-w-sm p-8">
      <h1 className="mb-4 text-2xl font-bold">CoLearn</h1>
      <form action={(f) => submit("login", f)} className="flex flex-col gap-2">
        <input name="email" type="email" placeholder="Email" required className="rounded border p-2" />
        <input name="password" type="password" placeholder="Password (8+ characters)"
          minLength={8} required className="rounded border p-2" />
        <button className="rounded bg-blue-600 p-2 text-white">Log in</button>
        <button formAction={(f) => submit("register", f)} className="rounded border p-2">
          Register
        </button>
      </form>
      <p className="mt-3">{status}</p>
    </main>
  );
}