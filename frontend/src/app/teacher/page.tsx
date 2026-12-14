"use client";

import { useCallback, useEffect, useState } from "react";
import {
  assignSectionStudent, assignSectionTeacher, Course, createCourse, createJoinCode,
  createMajor, createModule, createSection, deleteCourse, getCourses, getMajors,
  enrollMajorInSection, getMessages, getModules, getNotifications, getSectionRoster, getSections,
  Major, Message, Module, replyToMessage, Section, SectionRoster, sendHint, setLevel,
  updateCourse, uploadPdf,
} from "@/lib/api";

function pdfStatusLabel(course: Course) {
  if (course.pdf_status === "indexed") {
    return `Indexed - ${course.indexed_chunks ?? 0} chunks`;
  }
  if (course.pdf_status === "indexing") return "Indexing";
  if (course.pdf_status === "failed") {
    if (course.indexed_chunks === null) {
      return "Replacement failed - previous index status unknown";
    }
    return course.indexed_chunks > 0
      ? `Replacement failed - previous index retained (${course.indexed_chunks} chunks)`
      : "Indexing failed - no index available";
  }
  if (course.pdf_status === "unknown") return "Existing index status unknown";
  return "No PDF indexed";
}

export default function TeacherPage() {
  const [majors, setMajors] = useState<Major[]>([]);
  const [modules, setModules] = useState<Module[]>([]);
  const [sections, setSections] = useState<Section[]>([]);
  const [roster, setRoster] = useState<SectionRoster>();
  const [courses, setCourses] = useState<Course[]>([]);
  const [selectedMajorId, setSelectedMajorId] = useState(0);
  const [selectedModuleId, setSelectedModuleId] = useState(0);
  const [selectedSectionId, setSelectedSectionId] = useState(0);
  const [selected, setSelected] = useState<Course>();
  const [messages, setMessages] = useState<Message[]>([]);
  const [status, setStatus] = useState("");
  const [pending, setPending] = useState<Record<number, number>>({});
  const [uploading, setUploading] = useState(false);
  const [joinCode, setJoinCode] = useState("");

  const showError = useCallback((error: Error) => setStatus(error.message), []);
  const selectedMajor = majors.find((major) => major.id === selectedMajorId);
  const selectedSection = sections.find((section) => section.id === selectedSectionId);
  const moduleCourses = courses.filter((course) => course.module_id === selectedModuleId);
  const selectedId = selected?.id;

  useEffect(() => {
    getMajors().then((items) => {
      setMajors(items);
      if (items[0]) setSelectedMajorId(items[0].id);
    }).catch(showError);
    getCourses().then(setCourses).catch(showError);
  }, [showError]);

  useEffect(() => {
    setModules([]);
    setSelectedModuleId(0);
    setSections([]);
    setSelectedSectionId(0);
    setRoster(undefined);
    setSelected(undefined);
    setMessages([]);
    if (!selectedMajorId) return;
    getModules(selectedMajorId).then((items) => {
      setModules(items);
      if (items[0]) setSelectedModuleId(items[0].id);
    }).catch(showError);
  }, [selectedMajorId, showError]);

  useEffect(() => {
    setSections([]);
    setSelectedSectionId(0);
    setRoster(undefined);
    setSelected(undefined);
    setMessages([]);
    if (!selectedModuleId) return;
    getSections(selectedModuleId).then((items) => {
      setSections(items);
      if (items[0]) setSelectedSectionId(items[0].id);
    }).catch(showError);
  }, [selectedModuleId, showError]);

  useEffect(() => {
    setRoster(undefined);
    setJoinCode("");
    if (!selectedSectionId) return;
    getSectionRoster(selectedSectionId).then(setRoster).catch(showError);
  }, [selectedSectionId, showError]);

  useEffect(() => {
    const refresh = () => {
      getNotifications()
        .then((list) => setPending(Object.fromEntries(list.map((item) => [item.course_id, item.pending]))))
        .catch(showError);
      if (selectedId !== undefined) getMessages(selectedId).then(setMessages).catch(showError);
    };
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [selectedId, showError]);

  async function run(action: () => Promise<unknown>) {
    setStatus("");
    try {
      await action();
    } catch (error) {
      showError(error instanceof Error ? error : new Error(String(error)));
    }
  }

  const reloadMessages = async (courseId: number) => setMessages(await getMessages(courseId));
  const reloadRoster = async (sectionId: number) => setRoster(await getSectionRoster(sectionId));

  const addMajor = (form: FormData) => run(async () => {
    const major = await createMajor(String(form.get("name")).trim());
    setMajors((current) => [...current, major]);
    setSelectedMajorId(major.id);
  });

  const addModule = (form: FormData) => run(async () => {
    if (!selectedMajorId) return;
    const module = await createModule(selectedMajorId, String(form.get("name")).trim());
    const items = await getModules(selectedMajorId);
    setModules(items);
    setSelectedModuleId(module.id);
  });

  const addSection = (form: FormData) => run(async () => {
    if (!selectedModuleId) return;
    const section = await createSection(selectedModuleId, String(form.get("name")).trim());
    const items = await getSections(selectedModuleId);
    setSections(items);
    setSelectedSectionId(section.id);
  });

  const addSectionStudent = (form: FormData) => run(async () => {
    if (!selectedSectionId) return;
    await assignSectionStudent(selectedSectionId, String(form.get("email")).trim());
    await reloadRoster(selectedSectionId);
    setStatus("Student added to this section.");
  });

  const addMajorStudents = () => run(async () => {
    if (!selectedSection) return;
    const result = await enrollMajorInSection(selectedSection.id, selectedSection.major_id);
    await reloadRoster(selectedSection.id);
    setStatus(`Added ${result.added} students from this major to the section.`);
  });

  const addSectionTeacher = (form: FormData) => run(async () => {
    if (!selectedSectionId) return;
    await assignSectionTeacher(selectedSectionId, String(form.get("email")).trim());
    await reloadRoster(selectedSectionId);
    setStatus("Teacher assigned to this section.");
  });

  const makeJoinCode = () => run(async () => {
    if (!selectedSectionId) return;
    const result = await createJoinCode(selectedSectionId);
    setJoinCode(result.code);
    setStatus(`Join code expires ${new Date(result.expires_at).toLocaleString()}.`);
  });

  const addCourse = (form: FormData) => run(async () => {
    if (!selectedModuleId) return;
    const course = await createCourse(selectedModuleId, String(form.get("title")).trim());
    setCourses((current) => [...current, course]);
    setSelected(course);
    setMessages([]);
  });

  const renameCourse = (form: FormData) => run(async () => {
    if (!selected) return;
    const title = String(form.get("title")).trim();
    const updated = await updateCourse(selected.id, title, selected.module_id);
    setSelected(updated);
    setCourses((current) => current.map((course) => course.id === updated.id ? updated : course));
  });

  const removeCourse = () => {
    if (!selected || !window.confirm(
      "Delete this course? Courses with student questions cannot be deleted.",
    )) return;
    return run(async () => {
      await deleteCourse(selected.id);
      setCourses((current) => current.filter((course) => course.id !== selected.id));
      setSelected(undefined);
      setMessages([]);
    });
  };

  const openCourse = (course: Course) => run(async () => {
    setSelected(course);
    setMessages([]);
    await reloadMessages(course.id);
  });

  const upload = (form: FormData) => run(async () => {
    if (!selected) return;
    setStatus("Indexing the PDF...");
    const courseId = selected.id;
    const indexing = { ...selected, pdf_status: "indexing" as const };
    setSelected(indexing);
    setCourses((current) => current.map((course) => course.id === courseId ? indexing : course));
    setUploading(true);
    try {
      const result = await uploadPdf(courseId, form.get("file") as File);
      const updated = {
        ...indexing,
        pdf_status: result.pdf_status,
        indexed_chunks: result.chunks,
      };
      setSelected(updated);
      setCourses((current) => current.map((course) => course.id === courseId ? updated : course));
      setStatus(`PDF indexed: ${result.chunks} chunks`);
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : String(error);
      try {
        const refreshed = await getCourses();
        setCourses(refreshed);
        setSelected(refreshed.find((course) => course.id === courseId));
      } catch (refreshError) {
        const refreshMessage = refreshError instanceof Error
          ? refreshError.message
          : String(refreshError);
        throw new Error(`${errorMessage}; could not refresh course status: ${refreshMessage}`);
      }
      throw error;
    } finally {
      setUploading(false);
    }
  });

  const changeLevel = (level: number) => run(async () => {
    if (!selected) return;
    await setLevel(selected.id, level);
    const updated = { ...selected, level };
    setSelected(updated);
    setCourses((current) => current.map((course) => course.id === updated.id ? updated : course));
  });

  const submitHint = (id: number, form: FormData) => run(async () => {
    if (!selected) return;
    await sendHint(id, String(form.get("answer")));
    await reloadMessages(selected.id);
  });

  const sendReply = (id: number, form: FormData) => run(async () => {
    if (!selected) return;
    await replyToMessage(id, String(form.get("reply")));
    await reloadMessages(selected.id);
  });

  return (
    <main className="mx-auto max-w-3xl p-8">
      <h1 className="mb-4 text-2xl font-bold">Teacher workspace</h1>
      <a href="/teacher/dashboard" className="mb-5 inline-block underline">My students</a>

      <section className="mb-6 rounded border p-4">
        <h2 className="mb-3 font-bold">Major &gt; Module &gt; Section</h2>
        <form action={addMajor} className="mb-4 flex gap-2">
          <input name="name" placeholder="New major / filiere" required
            className="flex-1 rounded border p-2" />
          <button className="rounded bg-blue-600 px-4 text-white">Add major</button>
        </form>

        {majors.length > 0 && (
          <label className="mb-3 block">
            Major
            <select value={selectedMajorId} onChange={(event) => setSelectedMajorId(Number(event.target.value))}
              className="mt-1 w-full rounded border p-2">
              {majors.map((major) => <option key={major.id} value={major.id}>{major.name}</option>)}
            </select>
          </label>
        )}

        {selectedMajor?.is_owner && (
          <form action={addModule} className="mb-4 flex gap-2">
            <input name="name" placeholder="New module" required className="flex-1 rounded border p-2" />
            <button disabled={!selectedMajorId} className="rounded border px-4">Add module</button>
          </form>
        )}

        {modules.length > 0 && (
          <label className="mb-3 block">
            Module
            <select value={selectedModuleId} onChange={(event) => setSelectedModuleId(Number(event.target.value))}
              className="mt-1 w-full rounded border p-2">
              {modules.map((module) => <option key={module.id} value={module.id}>{module.name}</option>)}
            </select>
          </label>
        )}

        {selectedMajor && modules.length === 0 && <p className="mb-3 text-sm">Create a module to organize courses.</p>}

        {selectedModuleId > 0 && selectedMajor?.is_owner && (
          <form action={addSection} className="mb-4 flex gap-2">
            <input name="name" placeholder="New class / section" required className="flex-1 rounded border p-2" />
            <button className="rounded border px-4">Add section</button>
          </form>
        )}

        {sections.length > 0 && (
          <label className="mb-3 block">
            Section / class
            <select value={selectedSectionId} onChange={(event) => setSelectedSectionId(Number(event.target.value))}
              className="mt-1 w-full rounded border p-2">
              {sections.map((section) => <option key={section.id} value={section.id}>{section.name}</option>)}
            </select>
          </label>
        )}

        {selectedSection && roster && (
          <div className="mt-4 border-t pt-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold">{selectedSection.name} roster</h3>
              <button type="button" onClick={makeJoinCode} className="rounded border px-3 py-1">
                Generate student join code
              </button>
            </div>
            {joinCode && <p className="mb-2 break-all rounded bg-slate-100 p-2 font-mono">{joinCode}</p>}
            <button type="button" onClick={addMajorStudents} className="mb-3 rounded border px-3 py-1">
              Add all students assigned to {selectedMajor?.name ?? "this major"}
            </button>
            <form action={addSectionStudent} className="mb-3 flex gap-2">
              <input name="email" type="email" placeholder="Student account email" required
                className="flex-1 rounded border p-2" />
              <button className="rounded border px-3">Add student</button>
            </form>
            {roster.is_owner && (
              <form action={addSectionTeacher} className="mb-3 flex gap-2">
                <input name="email" type="email" placeholder="Teacher account email" required
                  className="flex-1 rounded border p-2" />
                <button className="rounded border px-3">Assign teacher</button>
              </form>
            )}
            <p className="mb-1 text-sm font-semibold">Teachers</p>
            <ul className="mb-3 list-inside list-disc text-sm">
              {roster.teachers.map((teacher) => <li key={teacher.id}>{teacher.email}</li>)}
            </ul>
            <p className="mb-1 text-sm font-semibold">Students</p>
            {roster.students.length === 0
              ? <p className="text-sm opacity-70">No students enrolled yet.</p>
              : <ul className="list-inside list-disc text-sm">
                {roster.students.map((student) => <li key={student.id}>{student.email}</li>)}
              </ul>}
          </div>
        )}
      </section>

      <section className="mb-6 rounded border p-4">
        <h2 className="mb-3 font-bold">Courses in {modules.find((module) => module.id === selectedModuleId)?.name ?? "module"}</h2>
        {selectedModuleId > 0 && (
          <form action={addCourse} className="mb-4 flex gap-2">
            <input name="title" placeholder="New course" required className="flex-1 rounded border p-2" />
            <button className="rounded bg-blue-600 px-4 text-white">Add course</button>
          </form>
        )}
        {moduleCourses.length === 0
          ? <p className="text-sm opacity-70">No courses in this module.</p>
          : <div className="flex flex-wrap gap-2">
            {moduleCourses.map((course) => (
              <button key={course.id} onClick={() => openCourse(course)} disabled={uploading}
                className={`rounded border px-3 py-1 ${selected?.id === course.id ? "bg-blue-600 text-white" : ""}`}>
                {course.title}
                {pending[course.id] > 0 && (
                  <span className="ml-2 rounded-full bg-red-600 px-2 text-sm text-white">{pending[course.id]}</span>
                )}
              </button>
            ))}
          </div>}
      </section>

      <p className="mb-4" role="status">{status}</p>

      {selected && (
        <>
          <section className="mb-4 rounded border p-3">
            <p className="mb-2 text-sm">{selected.major_name} / {selected.module_name} | {pdfStatusLabel(selected)}</p>
            <form action={renameCourse} className="flex gap-2">
              <input key={`${selected.id}-${selected.title}`} name="title" defaultValue={selected.title}
                required disabled={uploading} className="flex-1 rounded border p-2" aria-label="Course title" />
              <button disabled={uploading} className="rounded border px-3">Save title</button>
            </form>
            <button type="button" onClick={removeCourse} disabled={uploading}
              className="mt-2 text-sm text-red-600 underline">Delete course</button>
          </section>

          <form action={upload} className="mb-4 flex gap-2">
            <input type="file" name="file" accept=".pdf" required disabled={uploading}
              className="flex-1 rounded border p-2" />
            <button disabled={uploading} className="rounded border px-4">Upload PDF</button>
          </form>

          <label className="mb-6 flex items-center gap-2">
            Delegation level
            <select value={selected.level} onChange={(event) => changeLevel(Number(event.target.value))}
              className="rounded border p-2">
              <option value={1}>1. Teacher control</option>
              <option value={2}>2. Shared control</option>
              <option value={3}>3. AI delegation</option>
            </select>
          </label>

          <h2 className="mb-2 font-bold">Student questions</h2>
          {messages.length === 0 && <p>No questions to show.</p>}
          {messages.map((message) => (
            <div key={message.id} className={`mb-3 rounded border p-3 ${message.needs_help ? "border-red-500" : ""}`}>
              {message.needs_help && <p className="text-sm font-bold text-red-500">Needs help</p>}
              <p className="text-sm opacity-70">{message.email ?? "Unknown student"}</p>
              <p className="font-semibold">{message.question}</p>
              {message.needs_help || message.approved === false ? (
                <form action={(form) => submitHint(message.id, form)} className="mt-2 flex flex-col gap-2">
                  <textarea name="answer" defaultValue={message.answer} required rows={4}
                    className="rounded border p-2" />
                  <button className="self-start rounded bg-green-600 px-3 py-1 text-white">
                    {message.approved === false ? "Approve and send" : "Send hint"}
                  </button>
                </form>
              ) : <p className="mt-2 whitespace-pre-wrap">{message.answer}</p>}
              {message.teacher_reply && <p className="mt-2">Your reply: {message.teacher_reply}</p>}
              <form action={(form) => sendReply(message.id, form)} className="mt-2 flex gap-2">
                <input name="reply" placeholder="Reply to the student" required className="flex-1 rounded border p-2" />
                <button className="rounded border px-3">Send</button>
              </form>
            </div>
          ))}
        </>
      )}
    </main>
  );
}
