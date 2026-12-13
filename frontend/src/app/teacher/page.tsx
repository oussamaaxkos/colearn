"use client";

import { useEffect, useState } from "react";
import {
  Course, createCourse, getCourses, getMessages, getNotifications,
  Message, replyToMessage, sendHint, setLevel, uploadPdf,
} from "@/lib/api";

export default function TeacherPage() {
  const [courses, setCourses] = useState<Course[]>([]);
  const [selected, setSelected] = useState<Course>();
  const [messages, setMessages] = useState<Message[]>([]);
  const [status, setStatus] = useState("");
  const [pending, setPending] = useState<Record<number, number>>({});

  const showError = (e: Error) => setStatus(e.message);

  useEffect(() => {
    getCourses().then(setCourses).catch(showError);
  }, []);

  // refresh the counters and the open course every 5 seconds
  useEffect(() => {
    const refresh = () => {
      getNotifications()
        .then((list) => setPending(Object.fromEntries(list.map((n) => [n.course_id, n.pending]))))
        .catch(showError);
      if (selected) getMessages(selected.id).then(setMessages).catch(showError);
    };
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [selected?.id]);

  // runs an action and shows its error if it fails
  async function run(action: () => Promise<unknown>) {
    setStatus("");
    try {
      await action();
    } catch (e) {
      showError(e as Error);
    }
  }

  const reload = async (id: number) => setMessages(await getMessages(id));

  const addCourse = (form: FormData) => run(async () => {
    const course = await createCourse(String(form.get("title")));
    setCourses((current) => [...current, course]);
  });

  const open = (course: Course) => run(async () => {
    setSelected(course);
    setMessages([]);
    await reload(course.id);
  });

  const upload = (form: FormData) => run(async () => {
    setStatus("Indexing the PDF...");
    const res = await uploadPdf(selected!.id, form.get("file") as File);
    setStatus(`Done: ${res.chunks} chunks`);
  });

  const changeLevel = (level: number) => run(async () => {
    await setLevel(selected!.id, level);
    const updated = { ...selected!, level };
    setSelected(updated);
    setCourses((current) => current.map((c) => (c.id === updated.id ? updated : c)));
  });

  const submitHint = (id: number, form: FormData) => run(async () => {
    await sendHint(id, String(form.get("answer")));
    await reload(selected!.id);
  });

  const sendReply = (id: number, form: FormData) => run(async () => {
    await replyToMessage(id, String(form.get("reply")));
    await reload(selected!.id);
  });

  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="mb-4 text-2xl font-bold">Teacher</h1>
      <a href="/teacher/dashboard" className="mb-4 inline-block underline">My students</a>

      <form action={addCourse} className="mb-4 flex gap-2">
        <input name="title" placeholder="New course" required className="flex-1 rounded border p-2" />
        <button className="rounded bg-blue-600 px-4 text-white">Add</button>
      </form>

      <div className="mb-6 flex flex-wrap gap-2">
        {courses.map((c) => (
          <button key={c.id} onClick={() => open(c)}
            className={`rounded border px-3 py-1 ${selected?.id === c.id ? "bg-blue-600 text-white" : ""}`}>
            {c.title}
            {pending[c.id] > 0 && (
              <span className="ml-2 rounded-full bg-red-600 px-2 text-sm text-white">{pending[c.id]}</span>
            )}
          </button>
        ))}
      </div>

      <p className="mb-4">{status}</p>

      {selected && (
        <>
          <form action={upload} className="mb-4 flex gap-2">
            <input type="file" name="file" accept=".pdf" required className="flex-1 rounded border p-2" />
            <button className="rounded border px-4">Upload PDF</button>
          </form>

          <label className="mb-6 flex items-center gap-2">
            Delegation level
            <select value={selected.level} onChange={(e) => changeLevel(Number(e.target.value))}
              className="rounded border p-2">
              <option value={1}>1. Teacher control</option>
              <option value={2}>2. Shared control</option>
              <option value={3}>3. AI delegation</option>
            </select>
          </label>

          <h2 className="mb-2 font-bold">Student questions</h2>
          {messages.length === 0 && <p>No questions to show.</p>}
          {messages.map((m) => (
            <div key={m.id} className={`mb-3 rounded border p-3 ${m.needs_help ? "border-red-500" : ""}`}>
              {m.needs_help && <p className="text-sm font-bold text-red-500">Needs help</p>}
              <p className="text-sm opacity-70">{m.email ?? "Unknown student"}</p>
              <p className="font-semibold">{m.question}</p>
              {m.needs_help || m.approved === false ? (
                <form action={(f) => submitHint(m.id, f)} className="mt-2 flex flex-col gap-2">
                  <textarea name="answer" defaultValue={m.answer} required rows={4}
                    className="rounded border p-2" />
                  <button className="self-start rounded bg-green-600 px-3 py-1 text-white">
                    {m.approved === false ? "Approve and send" : "Send hint"}
                  </button>
                </form>
              ) : (
                <p className="mt-2 whitespace-pre-wrap">{m.answer}</p>
              )}
              {m.teacher_reply && <p className="mt-2">Your reply: {m.teacher_reply}</p>}
              <form action={(f) => sendReply(m.id, f)} className="mt-2 flex gap-2">
                <input name="reply" placeholder="Reply to the student" required
                  className="flex-1 rounded border p-2" />
                <button className="rounded border px-3">Send</button>
              </form>
            </div>
          ))}
        </>
      )}
    </main>
  );
}