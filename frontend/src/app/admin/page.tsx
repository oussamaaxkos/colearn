"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AdminStudent, changeStudentMajor, getAdminMajors, getAdminStudents, provisionAccounts,
} from "@/lib/api";

type CreatedAccount = { email: string; temporary_password: string };

export default function AdminPage() {
  const [majors, setMajors] = useState<{ id: number; name: string }[]>([]);
  const [majorId, setMajorId] = useState(0);
  const [targetMajorId, setTargetMajorId] = useState(0);
  const [role, setRole] = useState<"student" | "teacher">("student");
  const [created, setCreated] = useState<CreatedAccount[]>([]);
  const [students, setStudents] = useState<AdminStudent[]>([]);
  const [selectedStudentId, setSelectedStudentId] = useState(0);
  const [status, setStatus] = useState("");
  const [assignmentStatus, setAssignmentStatus] = useState("");

  const applyMajors = useCallback((items: { id: number; name: string }[]) => {
    setMajors(items);
    setMajorId((current) =>
      items.some((major) => major.id === current) ? current : items[0]?.id ?? 0,
    );
    setTargetMajorId((current) =>
      items.some((major) => major.id === current) ? current : items[0]?.id ?? 0,
    );
  }, []);

  const applyStudents = useCallback((items: AdminStudent[]) => {
    setStudents(items);
    setSelectedStudentId((current) =>
      items.some((student) => student.id === current) ? current : items[0]?.id ?? 0,
    );
  }, []);

  useEffect(() => {
    getAdminMajors()
      .then(applyMajors)
      .catch((error: Error) => setStatus(error.message));
  }, [applyMajors]);

  useEffect(() => {
    getAdminStudents()
      .then(applyStudents)
      .catch((error: Error) => setAssignmentStatus(error.message));
  }, [applyStudents]);

  async function submit(form: FormData) {
    setStatus("");
    setCreated([]);
    try {
      const submittedRole = form.get("role");
      if (submittedRole !== "student" && submittedRole !== "teacher") {
        throw new Error("Choose an account type.");
      }
      const selectedMajorId = Number(form.get("major_id"));
      if (submittedRole === "student" &&
        (!Number.isInteger(selectedMajorId) || selectedMajorId <= 0)) {
        throw new Error("Choose a major for student accounts.");
      }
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
        submittedRole,
        accounts,
        submittedRole === "student" ? selectedMajorId : undefined,
      );
      setCreated(result.accounts);
      setStatus(`${result.accounts.length} ${result.role} account(s) provisioned.`);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function assignStudentMajor(form: FormData) {
    setAssignmentStatus("");
    const studentId = Number(form.get("student_id"));
    const newMajorId = Number(form.get("target_major_id"));
    const student = students.find((item) => item.id === studentId);
    const newMajor = majors.find((item) => item.id === newMajorId);
    if (!student || !newMajor) {
      setAssignmentStatus("Choose an existing student and a major.");
      return;
    }
    if (!window.confirm(
      "Changing majors removes the student's old section enrollments. Existing messages and events remain stored. Continue?",
    )) return;

    try {
      const result = await changeStudentMajor(studentId, newMajorId);
      setAssignmentStatus(result.changed
        ? `${student.email} is now assigned to ${newMajor.name}. Removed ${result.removed_section_enrollments} old section enrollment(s).`
        : `${student.email} is already assigned to ${newMajor.name}.`);
      getAdminStudents()
        .then(applyStudents)
        .catch((error: Error) =>
          setAssignmentStatus(`Major updated, but the student list could not refresh: ${error.message}`),
        );
    } catch (error) {
      setAssignmentStatus(error instanceof Error ? error.message : String(error));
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
          <select name="role" value={role} onChange={(event) => {
            setRole(event.target.value as "student" | "teacher");
            setCreated([]);
            setStatus("");
          }} className="mt-1 w-full rounded border p-2">
            <option value="student">Students</option>
            <option value="teacher">Teachers</option>
          </select>
        </label>

        <label>
          Major for student accounts
          <select name="major_id" value={majorId}
            onChange={(event) => setMajorId(Number(event.target.value))}
            className="mt-1 w-full rounded border p-2">
            <option value={0} disabled>Select a major</option>
            {majors.map((major) => <option key={major.id} value={major.id}>{major.name}</option>)}
          </select>
        </label>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span>
            {role === "student"
              ? "Student accounts will be assigned to this major."
              : "Teachers are assigned to sections; this major selection is ignored."}
          </span>
          <button type="button" onClick={() => {
            getAdminMajors()
              .then(applyMajors)
              .catch((error: Error) => setStatus(error.message));
          }} className="underline">
            Refresh majors
          </button>
        </div>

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

      <section className="mt-8 rounded border p-4">
        <h2 className="mb-2 text-xl font-semibold">Change an existing student&apos;s major</h2>
        <p className="mb-4 text-sm">
          The student will leave sections in their current major. Existing messages and events
          remain stored; a teacher must enroll them in sections in the new major.
        </p>
        <form action={assignStudentMajor} className="flex flex-col gap-3">
          <label>
            Student account
            <select name="student_id" value={selectedStudentId}
              onChange={(event) => setSelectedStudentId(Number(event.target.value))}
              required className="mt-1 w-full rounded border p-2">
              <option value={0} disabled>
                {students.length > 0 ? "Select a student" : "No student accounts found"}
              </option>
              {students.map((student) => (
                <option key={student.id} value={student.id}>
                  {student.email} - Current major: {student.major_name ?? "Unassigned"}
                </option>
              ))}
            </select>
          </label>
          <label>
            New major
            <select name="target_major_id" value={targetMajorId}
              onChange={(event) => setTargetMajorId(Number(event.target.value))}
              required className="mt-1 w-full rounded border p-2">
              <option value={0} disabled>Select a major</option>
              {majors.map((major) => (
                <option key={major.id} value={major.id}>{major.name}</option>
              ))}
            </select>
          </label>
          <div className="flex flex-wrap items-center gap-3">
            <button type="submit"
              disabled={selectedStudentId === 0 || targetMajorId === 0 || students.length === 0 || majors.length === 0}
              className="self-start rounded bg-blue-600 px-4 py-2 text-white">
              Change major
            </button>
            <button type="button" onClick={() => {
              getAdminStudents()
                .then(applyStudents)
                .catch((error: Error) => setAssignmentStatus(error.message));
            }} className="underline">
              Refresh students
            </button>
          </div>
        </form>
        <p className="mt-3" role="status">{assignmentStatus}</p>
      </section>
    </main>
  );
}
