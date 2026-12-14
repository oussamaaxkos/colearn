"use client";

import { useEffect, useState } from "react";
import { getAdminMajors, provisionAccounts } from "@/lib/api";

type CreatedAccount = { email: string; temporary_password: string };

export default function AdminPage() {
  const [majors, setMajors] = useState<{ id: number; name: string }[]>([]);
  const [majorId, setMajorId] = useState(0);
  const [role, setRole] = useState<"student" | "teacher">("student");
  const [created, setCreated] = useState<CreatedAccount[]>([]);
  const [status, setStatus] = useState("");

  useEffect(() => {
    getAdminMajors().then((items) => {
      setMajors(items);
      if (items[0]) setMajorId(items[0].id);
    }).catch((error: Error) => setStatus(error.message));
  }, []);

  async function submit(form: FormData) {
    setStatus("");
    setCreated([]);
    try {
      const lines = String(form.get("accounts"))
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean);
      const accounts = lines.map((line) => {
        const [email, personalEmail, ...extra] = line.split(",").map((part) => part.trim());
        if (!email || !personalEmail || extra.length > 0) {
          throw new Error("Use one line per account: login email, personal email.");
        }
        return { email, personal_email: personalEmail };
      });
      if (accounts.length === 0) {
        setStatus("Enter at least one account.");
        return;
      }
      const result = await provisionAccounts(
        role,
        accounts,
        role === "student" ? majorId : undefined,
      );
      setCreated(result.accounts);
      setStatus(`${result.accounts.length} ${role} account(s) provisioned.`);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <main>
      <h1 className="mb-2 text-2xl font-bold">Administration</h1>
      <p className="mb-5 text-sm">
        Create student or teacher accounts. Give each person their temporary password securely;
        they will verify their personal email and set a new password at first login.
      </p>

      <form action={submit} className="flex flex-col gap-3">
        <label>
          Account type
          <select value={role} onChange={(event) => {
            setRole(event.target.value as "student" | "teacher");
            setCreated([]);
          }} className="mt-1 w-full rounded border p-2">
            <option value="student">Students</option>
            <option value="teacher">Teachers</option>
          </select>
        </label>

        {role === "student" && (
          <label>
            Assign students to major
            <select value={majorId} onChange={(event) => setMajorId(Number(event.target.value))}
              required className="mt-1 w-full rounded border p-2">
              <option value={0} disabled>Select a major</option>
              {majors.map((major) => <option key={major.id} value={major.id}>{major.name}</option>)}
            </select>
          </label>
        )}

        <label>
          Login email, personal email (one account per line)
          <textarea name="accounts" required rows={7}
            placeholder={"student1@school.edu, student1@gmail.com\nstudent2@school.edu, student2@gmail.com"}
            className="mt-1 w-full rounded border p-2 font-mono text-sm" />
        </label>

        <button disabled={role === "student" && majorId === 0}
          className="self-start rounded bg-blue-600 px-4 py-2 text-white">
          Create accounts
        </button>
      </form>

      <p className="my-4" role="status">{status}</p>
      {created.length > 0 && (
        <section className="rounded border p-4">
          <h2 className="mb-2 font-semibold">Temporary passwords - shown once</h2>
          <p className="mb-3 text-sm text-red-700">
            Copy these now and distribute them privately. They will not be available again.
          </p>
          <ul className="space-y-2 font-mono text-sm">
            {created.map((account) => (
              <li key={account.email} className="break-all">
                {account.email} : {account.temporary_password}
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
