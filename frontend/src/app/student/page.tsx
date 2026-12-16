"use client";

import dynamic from "next/dynamic";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  askAcrossSections,
  askQuestion,
  askTeacher,
  Answer,
  Course,
  getCoursePdf,
  getCourses,
  getMyMessages,
  joinSection,
  Message,
  requestTeacherHelp,
  SectionSearchAnswer,
} from "@/lib/api";

const PdfReader = dynamic(() => import("./PdfReader"), {
  ssr: false,
  loading: () => <p className="p-6">Opening PDF reader...</p>,
});

function toError(error: unknown): Error {
  return error instanceof Error ? error : new Error("The request could not be completed");
}

function isSectionSearchAnswer(
  result: Answer | SectionSearchAnswer,
): result is SectionSearchAnswer {
  return "course_id" in result && typeof result.course_id === "number";
}

export default function StudentPage() {
  const [courses, setCourses] = useState<Course[]>([]);
  const [courseId, setCourseId] = useState(0);
  const [askMode, setAskMode] = useState<"course" | "sections">("course");
  const [searchMatch, setSearchMatch] = useState<{
    courseId: number;
    title: string;
    module: string;
    major: string;
  } | null>(null);
  const [messageState, setMessageState] = useState<{
    courseId: number;
    items: Message[];
  } | null>(null);
  const [pdfDocument, setPdfDocument] = useState<{ courseId: number; url: string } | null>(null);
  const [pdfError, setPdfError] = useState<{ courseId: number; message: string } | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [teacherSuggestion, setTeacherSuggestion] = useState<{
    messageId: number;
    reason: string;
  } | null>(null);
  const chatRef = useRef<HTMLElement>(null);
  const pdfUrls = useRef(new Map<number, string>());

  const items = messageState?.courseId === courseId ? messageState.items : [];
  const pdfUrl = pdfDocument?.courseId === courseId ? pdfDocument.url : null;
  const currentPdfError = pdfError?.courseId === courseId ? pdfError.message : "";

  const showError = useCallback((error: Error) => {
    setStatus(error.message);
    setBusy(false);
  }, []);

  const reload = async (targetCourseId = courseId) => {
    const messages = await getMyMessages(targetCourseId);
    setMessageState({ courseId: targetCourseId, items: messages });
  };

  useEffect(() => {
    getCourses().then((list) => {
      setCourses(list);
      if (list[0]) setCourseId(list[0].id);
    }).catch(showError);
  }, [showError]);

  useEffect(() => {
    if (!courseId) return;
    let active = true;
    const cachedUrl = pdfUrls.current.get(courseId);
    if (cachedUrl) {
      Promise.resolve().then(() => {
        if (active) setPdfDocument({ courseId, url: cachedUrl });
      });
      return () => {
        active = false;
      };
    }
    getCoursePdf(courseId)
      .then((blob) => {
        if (active) {
          const url = URL.createObjectURL(blob);
          pdfUrls.current.set(courseId, url);
          setPdfDocument({ courseId, url });
          setPdfError(null);
        }
      })
      .catch((error: unknown) => {
        if (active) setPdfError({ courseId, message: toError(error).message });
      });
    return () => {
      active = false;
    };
  }, [courseId]);

  useEffect(() => () => {
    pdfUrls.current.forEach((url) => URL.revokeObjectURL(url));
    pdfUrls.current.clear();
  }, []);

  useEffect(() => {
    if (!courseId) return;
    const refresh = () => {
      getMyMessages(courseId)
        .then((messages) => setMessageState({ courseId, items: messages }))
        .catch(showError);
    };
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [courseId, showError]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const question = String(formData.get("question")).trim();
    const targetCourseId = courseId;
    if (!targetCourseId || !question) return;
    setBusy(true);
    setStatus("Thinking...");
    try {
      const result = askMode === "sections"
        ? await askAcrossSections(question, searchMatch?.courseId)
        : await askQuestion(targetCourseId, question);
      if (isSectionSearchAnswer(result)) {
        setCourseId(result.course_id);
        setSearchMatch({
          courseId: result.course_id,
          title: result.course_title,
          module: result.module_name,
          major: result.major_name,
        });
      } else {
        setSearchMatch(null);
      }
      setTeacherSuggestion(
        result.suggest_teacher
          ? { messageId: result.id, reason: result.suggestion_reason }
          : null,
      );
      await reload(isSectionSearchAnswer(result) ? result.course_id : targetCourseId);
      form.reset();
      setStatus(
        isSectionSearchAnswer(result)
          ? `Best matching PDF: ${result.major_name} / ${result.module_name} / ${result.course_title}`
          : "",
      );
    } catch (error) {
      showError(toError(error));
    } finally {
      setBusy(false);
    }
  }

  async function askAiAboutPassage(passage: string) {
    if (!courseId) return;
    const targetCourseId = courseId;
    setBusy(true);
    setStatus("Asking AI about the selected passage...");
    chatRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    try {
      const result = await askQuestion(
        targetCourseId,
        `Please explain this selected passage from the course PDF in simple terms:\n\n${passage}`,
      );
      setTeacherSuggestion(
        result.suggest_teacher
          ? { messageId: result.id, reason: result.suggestion_reason }
          : null,
      );
      await reload(targetCourseId);
      setStatus("");
    } catch (error) {
      showError(toError(error));
    } finally {
      setBusy(false);
    }
  }

  async function askTeacherAboutPassage(passage: string) {
    if (!courseId) return;
    const targetCourseId = courseId;
    setBusy(true);
    setStatus("Sending the selected passage to your teacher...");
    chatRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    try {
      await requestTeacherHelp(
        targetCourseId,
        `I need help understanding this selected passage:\n\n${passage}`,
      );
      await reload(targetCourseId);
      setStatus("Your teacher has been notified.");
    } catch (error) {
      showError(toError(error));
    } finally {
      setBusy(false);
    }
  }

  async function help(messageId: number) {
    try {
      await askTeacher(messageId);
      setTeacherSuggestion(null);
      await reload();
    } catch (error) {
      showError(toError(error));
    }
  }

  async function approveTeacherSuggestion() {
    if (!teacherSuggestion) return;
    setBusy(true);
    try {
      await askTeacher(teacherSuggestion.messageId);
      setTeacherSuggestion(null);
      await reload();
      setStatus("Your teacher has been notified.");
    } catch (error) {
      showError(toError(error));
    } finally {
      setBusy(false);
    }
  }

  function declineTeacherSuggestion() {
    setTeacherSuggestion(null);
    setStatus("Teacher suggestion declined.");
  }

  async function join(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const code = String(formData.get("code")).trim();
    if (!code) return;
    setStatus("Joining section...");
    try {
      const section = await joinSection(code);
      const list = await getCourses();
      setCourses(list);
      if (list[0]) setCourseId(list[0].id);
      form.reset();
      setStatus(`Joined ${section.major} / ${section.module} / ${section.section}.`);
    } catch (error) {
      showError(toError(error));
    }
  }

  return (
    <main className="mx-auto max-w-[1600px] p-4 md:p-6">
      <h1 className="text-2xl font-bold">Course reader</h1>
      <p className="mb-4 text-sm opacity-70">
        Select a passage in the PDF to ask AI or request help from your teacher.
      </p>

      <div className="mb-4 grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(280px,auto)]">
        <form onSubmit={join} className="flex gap-2">
          <input
            name="code"
            placeholder="Class join code"
            required
            className="min-w-0 flex-1 rounded border p-2"
          />
          <button type="submit" className="rounded border px-3">Join class</button>
        </form>

        {courses.length > 0 && (
          <div className="flex flex-col gap-2 sm:flex-row">
            <select
              value={askMode}
              onChange={(event) => {
                const mode = event.target.value as "course" | "sections";
                setAskMode(mode);
                if (mode === "course") setSearchMatch(null);
              }}
              aria-label="Question search mode"
              className="w-full rounded border p-2 sm:w-auto"
            >
              <option value="course">Ask about this course</option>
              <option value="sections">Search my joined sections</option>
            </select>
            {askMode === "course" && (
              <select
                value={courseId}
                onChange={(event) => {
                  setCourseId(Number(event.target.value));
                  setSearchMatch(null);
                }}
                aria-label="Course"
                className="min-w-0 flex-1 rounded border p-2"
              >
                {courses.map((course) => (
                  <option key={course.id} value={course.id}>
                    {course.major_name} / {course.module_name} / {course.title}
                  </option>
                ))}
              </select>
            )}
          </div>
        )}
        {courses.length === 0 && (
          <p className="rounded border p-2 text-sm">
            No courses are available yet. Join a class with your teacher&apos;s code.
          </p>
        )}
      </div>

      <p role="status" className="mb-3 min-h-6 text-sm">{status}</p>

      {courseId > 0 && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(360px,0.7fr)]">
          <section className="flex min-h-[65vh] flex-col gap-2 xl:h-[calc(100vh-18rem)] xl:min-h-[480px]">
            <h2 className="font-semibold">Course PDF</h2>
            {pdfUrl ? (
              <PdfReader
                fileUrl={pdfUrl}
                busy={busy}
                onAskAi={askAiAboutPassage}
                onAskTeacher={askTeacherAboutPassage}
              />
            ) : (
              <div className="flex min-h-[60vh] items-center justify-center rounded border p-6 text-center">
                {currentPdfError || "Loading course PDF..."}
              </div>
            )}
          </section>

          <section
            ref={chatRef}
            className="flex min-h-[65vh] flex-col gap-2 xl:h-[calc(100vh-18rem)] xl:min-h-[480px]"
          >
            <h2 className="font-semibold">Conversation</h2>
            {teacherSuggestion && (
              <div className="rounded border border-amber-500 bg-amber-950/20 p-3">
                <p className="font-semibold">I think a teacher could help</p>
                {teacherSuggestion.reason && (
                  <p className="mt-1 text-sm opacity-80">{teacherSuggestion.reason}</p>
                )}
                <p className="mt-2 text-sm opacity-80">
                  Would you like to send this question to your teacher?
                </p>
                <div className="mt-3 flex gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={approveTeacherSuggestion}
                    className="rounded bg-amber-600 px-3 py-1.5 text-sm text-white disabled:opacity-50"
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={declineTeacherSuggestion}
                    className="rounded border px-3 py-1.5 text-sm disabled:opacity-50"
                  >
                    Decline
                  </button>
                </div>
              </div>
            )}
            <div className="min-h-0 flex-1 space-y-3 overflow-y-auto rounded border p-3">
              {searchMatch && searchMatch.courseId === courseId && (
                <p className="rounded bg-blue-950/30 p-2 text-sm">
                  Answered from: {searchMatch.major} / {searchMatch.module} / {searchMatch.title}
                </p>
              )}
              {items.length === 0 && (
                <p className="text-sm opacity-70">
                  {askMode === "sections"
                    ? "Ask about a topic and AI will find the closest PDF in your joined sections."
                    : "Ask a question below, or select a passage in the PDF to get help."}
                </p>
              )}
              {items.map((item) => (
                <article key={item.id} className="rounded border p-3">
                  <p className="font-semibold">{item.question}</p>
                  <p className="my-2 whitespace-pre-wrap">{item.answer}</p>
                  {item.teacher_reply && (
                    <p className="mb-2 rounded border border-green-500 p-2">
                      Teacher: {item.teacher_reply}
                    </p>
                  )}
                  {!item.needs_help && (
                    <button
                      type="button"
                      onClick={() => help(item.id)}
                      className="rounded border px-3 py-1 text-sm"
                    >
                      I need my teacher
                    </button>
                  )}
                </article>
              ))}
            </div>
            <form onSubmit={send} className="flex flex-col gap-2">
              <textarea
                name="question"
                placeholder={
                  askMode === "sections"
                    ? "Ask about any topic in your joined sections"
                    : "Ask a question about this course"
                }
                required
                className="min-h-20 rounded border p-2"
              />
              <button
                type="submit"
                disabled={busy}
                className="rounded bg-blue-600 p-2 text-white disabled:opacity-50"
              >
                {askMode === "sections" ? "Search PDFs and ask AI" : "Ask AI"}
              </button>
            </form>
          </section>
        </div>
      )}
    </main>
  );
}
