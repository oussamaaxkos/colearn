"use client";

import { Suspense, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { getStudent, StudentDetail } from "@/lib/api";

function Detail() {
  const { id } = useParams<{ id: string }>();
  const [student, setStudent] = useState<StudentDetail>();
  const [error, setError] = useState("");

  useEffect(() => {
    getStudent(id).then(setStudent).catch((e) => setError(e.message));
  }, [id]);

  if (!student) return <p>{error || "Loading..."}</p>;

  return (
    <>
      <h1 className="my-4 text-2xl font-bold">{student.email}</h1>
      <p className="mb-4 text-sm">
        Major: {student.majors.join(", ") || "None"} | Modules: {student.modules.join(", ") || "None"}
        {" | "}Sections: {student.sections.join(", ") || "None"}
      </p>
      {student.messages.length === 0 && <p>No course activity in your assigned sections yet.</p>}
      {student.messages.map((m) => (
        <div key={m.id} className="mb-4 rounded border p-3">
          <p className="text-sm opacity-70">{m.course}</p>
          <p className="font-semibold">{m.question}</p>
          {m.ai_answer && <p className="mt-2 opacity-70">Original AI hint: {m.ai_answer}</p>}
          <p className="mt-2">Hint: {m.answer}</p>
          {m.teacher_reply && <p className="mt-2">Your reply: {m.teacher_reply}</p>}
          <ul className="mt-2 text-sm opacity-70">
            {m.events.map((e, i) => (
              <li key={i}>{e.kind.replaceAll("_", " ")}{e.detail && ` (${e.detail})`}: {new Date(e.created_at).toLocaleString()}</li>
            ))}
          </ul>
        </div>
      ))}
    </>
  );
}

export default function StudentDetailPage() {
  return (
    <main className="mx-auto max-w-2xl p-8">
      <a href="/teacher/dashboard" className="text-sm underline">Back to students</a>
      <Suspense fallback={<p>Loading...</p>}>
        <Detail />
      </Suspense>
    </main>
  );
}