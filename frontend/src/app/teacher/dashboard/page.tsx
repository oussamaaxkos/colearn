"use client";

import { useEffect, useState } from "react";
import { getStudents, Student } from "@/lib/api";

export default function DashboardPage() {
  const [students, setStudents] = useState<Student[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    getStudents().then(setStudents).catch((e) => setError(e.message));
  }, []);

  return (
    <main className="mx-auto max-w-2xl p-8">
      <a href="/teacher" className="text-sm underline">Back to courses</a>
      <h1 className="my-4 text-2xl font-bold">My students</h1>
      <p>{error}</p>
      <table className="w-full text-left">
        <thead>
          <tr className="border-b">
            <th className="p-2">Student</th>
            <th>Major / sections</th>
            <th>Status</th>
            <th>Questions</th>
            <th>Help requests</th>
          </tr>
        </thead>
        <tbody>
          {students.map((s) => (
            <tr key={s.email} className="border-b">
              <td className="p-2">
                <a href={`/teacher/students/${s.id}`} className="underline">{s.email}</a>
              </td>
              <td>{[...s.majors, ...s.sections].join(" / ")}</td>
              <td className={s.status === "Needs help" ? "font-bold text-red-500" : ""}>{s.status}</td>
              <td>{s.questions}</td>
              <td>{s.help_requests}</td>
            </tr>
          ))}
          {students.length === 0 && (
            <tr><td colSpan={5} className="p-3 text-center">No students are enrolled in your sections.</td></tr>
          )}
        </tbody>
      </table>
    </main>
  );
}