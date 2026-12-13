"use client";

import { useEffect, useState } from "react";
import { Answer, askQuestion, askTeacher, Course, getCourses } from "@/lib/api";

type Item = Answer & { question: string; helped?: boolean };

export default function StudentPage() {
  const [courses, setCourses] = useState<Course[]>([]);
  const [items, setItems] = useState<Item[]>([]);
  const [status, setStatus] = useState("");

  useEffect(() => {
    getCourses().then(setCourses).catch((e) => setStatus(e.message));
  }, []);

  async function send(formData: FormData) {
    const courseId = Number(formData.get("course"));
    const question = String(formData.get("question")).trim();
    if (!courseId || !question) return;
    setStatus("Thinking...");
    try {
      const res = await askQuestion(courseId, question);
      setItems((current) => [...current, { ...res, question }]);
      setStatus("");
    } catch (e) {
      setStatus((e as Error).message);
    }
  }

  async function help(id: number) {
    try {
      await askTeacher(id);
      setItems((current) => current.map((i) => (i.id === id ? { ...i, helped: true } : i)));
    } catch (e) {
      setStatus((e as Error).message);
    }
  }

  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="text-2xl font-bold">Ask your tutor</h1>
      <p className="mb-4 text-sm opacity-70">Your teacher can read your questions.</p>

      {items.map((i) => (
        <div key={i.id} className="mb-4 rounded border p-3">
          <p className="font-semibold">{i.question}</p>
          <p className="my-2 whitespace-pre-wrap">{i.answer}</p>
          <button onClick={() => help(i.id)} disabled={i.helped}
            className="rounded border px-3 py-1 text-sm">
            {i.helped ? "Teacher notified" : "I need my teacher"}
          </button>
        </div>
      ))}

      <p className="mb-2">{status}</p>
      <form action={send} className="flex flex-col gap-2">
        <select name="course" className="rounded border p-2">
          {courses.map((c) => (
            <option key={c.id} value={c.id}>{c.title}</option>
          ))}
        </select>
        <textarea name="question" placeholder="Your question" required
          className="rounded border p-2" />
        <button className="rounded bg-blue-600 p-2 text-white">Ask</button>
      </form>
    </main>
  );
}   