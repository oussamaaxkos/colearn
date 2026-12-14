"use client";

import { useCallback, useEffect, useState } from "react";
import {
  askQuestion, askTeacher, Course, getCourses, getMyMessages, joinSection, Message,
} from "@/lib/api";

export default function StudentPage() {
  const [courses, setCourses] = useState<Course[]>([]);
  const [courseId, setCourseId] = useState(0);
  const [items, setItems] = useState<Message[]>([]);
  const [status, setStatus] = useState("");

  const showError = useCallback((e: Error) => setStatus(e.message), []);
  const reload = () => getMyMessages(courseId).then(setItems);

  useEffect(() => {
    getCourses().then((list) => {
      setCourses(list);
      if (list[0]) setCourseId(list[0].id);
    }).catch(showError);
  }, [showError]);

  useEffect(() => {
    if (!courseId) return;
    const refresh = () => getMyMessages(courseId).then(setItems).catch(showError);
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [courseId, showError]);

  async function send(formData: FormData) {
    const question = String(formData.get("question")).trim();
    if (!courseId || !question) return;
    setStatus("Thinking...");
    try {
      await askQuestion(courseId, question);
      await reload();
      setStatus("");
    } catch (e) {
      showError(e as Error);
    }
  }

  async function help(id: number) {
    try {
      await askTeacher(id);
      await reload();
    } catch (e) {
      showError(e as Error);
    }
  }

  async function join(formData: FormData) {
    const code = String(formData.get("code")).trim();
    if (!code) return;
    setStatus("Joining section...");
    try {
      const section = await joinSection(code);
      const list = await getCourses();
      setCourses(list);
      if (list[0]) setCourseId(list[0].id);
      setStatus(`Joined ${section.major} / ${section.module} / ${section.section}.`);
    } catch (e) {
      showError(e as Error);
    }
  }

  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="text-2xl font-bold">Ask your tutor</h1>
      <p className="mb-4 text-sm opacity-70">Your teacher can read your questions.</p>

      <form action={join} className="mb-4 flex gap-2">
        <input name="code" placeholder="Class join code" required className="min-w-0 flex-1 rounded border p-2" />
        <button className="rounded border px-3">Join class</button>
      </form>

      {courses.length > 0 ? (
        <select value={courseId} onChange={(e) => setCourseId(Number(e.target.value))}
          className="mb-4 w-full rounded border p-2">
          {courses.map((course) => (
            <option key={course.id} value={course.id}>
              {course.major_name} / {course.module_name} / {course.title}
            </option>
          ))}
        </select>
      ) : <p className="mb-4 rounded border p-3">No courses are available yet. Join a class with your teacher's code.</p>}

      {items.map((i) => (
        <div key={i.id} className="mb-4 rounded border p-3">
          <p className="font-semibold">{i.question}</p>
          <p className="my-2 whitespace-pre-wrap">{i.answer}</p>
          {i.teacher_reply && (
            <p className="mb-2 rounded border border-green-500 p-2">Teacher: {i.teacher_reply}</p>
          )}
          <button onClick={() => help(i.id)} disabled={i.needs_help}
            className="rounded border px-3 py-1 text-sm">
            {i.needs_help ? "Teacher notified" : "I need my teacher"}
          </button>
        </div>
      ))}

      <p className="mb-2">{status}</p>
      {courseId > 0 && <form action={send} className="flex flex-col gap-2">
        <textarea name="question" placeholder="Your question" required className="rounded border p-2" />
        <button className="rounded bg-blue-600 p-2 text-white">Ask</button>
      </form>}
    </main>
  );
}