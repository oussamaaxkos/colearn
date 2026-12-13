"use client";

import { useEffect, useState } from "react";
import { Course, createCourse, getCourses, getMessages, Message, uploadPdf } from "@/lib/api";

export default function TeacherPage() {
  const [courses, setCourses] = useState<Course[]>([]);
  const [selected, setSelected] = useState<Course>();
  const [messages, setMessages] = useState<Message[]>([]);
  const [status, setStatus] = useState("");

  const showError = (e: Error) => setStatus(e.message);

  useEffect(() => {
    getCourses().then(setCourses).catch(showError);
  }, []);

  async function addCourse(formData: FormData) {
    const title = String(formData.get("title")).trim();
    if (!title) return;
    try {
      const course = await createCourse(title);
      setCourses((current) => [...current, course]);
    } catch (e) {
      showError(e as Error);
    }
  }

  async function open(course: Course) {
    setSelected(course);
    setMessages([]);
    setStatus("");
    await getMessages(course.id).then(setMessages).catch(showError);
  }

  async function upload(formData: FormData) {
    if (!selected) return;
    setStatus("Indexing the PDF...");
    try {
      const res = await uploadPdf(selected.id, formData.get("file") as File);
      setStatus(`Done: ${res.chunks} chunks`);
    } catch (e) {
      showError(e as Error);
    }
  }

  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="mb-4 text-2xl font-bold">Teacher</h1>

      <form action={addCourse} className="mb-4 flex gap-2">
        <input name="title" placeholder="New course" required className="flex-1 rounded border p-2" />
        <button className="rounded bg-blue-600 px-4 text-white">Add</button>
      </form>

      <div className="mb-6 flex flex-wrap gap-2">
        {courses.map((c) => (
          <button key={c.id} onClick={() => open(c)}
            className={`rounded border px-3 py-1 ${selected?.id === c.id ? "bg-blue-600 text-white" : ""}`}>
            {c.title}
          </button>
        ))}
      </div>

      <p className="mb-4">{status}</p>

      {selected && (
        <>
          <form action={upload} className="mb-6 flex gap-2">
            <input type="file" name="file" accept=".pdf" required className="flex-1 rounded border p-2" />
            <button className="rounded border px-4">Upload PDF</button>
          </form>

          <h2 className="mb-2 font-bold">Student questions</h2>
          {messages.length === 0 && <p>No questions to show.</p>}
          {messages.map((m) => (
            <div key={m.id} className={`mb-3 rounded border p-3 ${m.needs_help ? "border-red-500" : ""}`}>
              {m.needs_help && <p className="text-sm font-bold text-red-500">Needs help</p>}
              <p className="font-semibold">{m.question}</p>
              <p className="mt-2 whitespace-pre-wrap">{m.answer}</p>
            </div>
          ))}
        </>
      )}
    </main>
  );
}