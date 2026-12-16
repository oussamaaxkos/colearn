"use client";

import dynamic from "next/dynamic";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  askAcrossSections,
  askQuestion,
  askTeacher,
  Answer,
  Course,
  Conversation,
  getConversationMessages,
  getCoursePdf,
  getCourses,
  getStudentConversations,
  joinSection,
  Message,
  requestTeacherHelp,
  SectionSearchAnswer,
  SectionSearchCandidate,
  SectionSearchResult,
  SectionSearchSelection,
} from "@/lib/api";
import AnswerSources from "./AnswerSources";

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

function isCourseSelection(
  result: SectionSearchResult,
): result is SectionSearchSelection {
  return "selection_required" in result && result.selection_required;
}

export default function StudentPage() {
  const [courses, setCourses] = useState<Course[]>([]);
  const [courseId, setCourseId] = useState(0);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<number | null>(null);
  const [askMode, setAskMode] = useState<"course" | "sections">("course");
  const [searchMatch, setSearchMatch] = useState<{
    courseId: number;
    title: string;
    module: string;
    major: string;
  } | null>(null);
  const [pendingCourseSelection, setPendingCourseSelection] = useState<{
    question: string;
    candidates: SectionSearchCandidate[];
  } | null>(null);
  const [messageState, setMessageState] = useState<{
    conversationId: number;
    items: Message[];
  } | null>(null);
  const [pdfDocument, setPdfDocument] = useState<{ courseId: number; url: string } | null>(null);
  const [pdfError, setPdfError] = useState<{ courseId: number; message: string } | null>(null);
  const [pageNavigation, setPageNavigation] = useState<{
    courseId: number;
    pageNumber: number;
  } | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [teacherSuggestion, setTeacherSuggestion] = useState<{
    messageId: number;
    reason: string;
  } | null>(null);
  const chatRef = useRef<HTMLElement>(null);
  const pdfUrls = useRef(new Map<number, string>());

  const items = messageState?.conversationId === activeConversationId
    ? messageState.items
    : [];
  const pdfUrl = pdfDocument?.courseId === courseId ? pdfDocument.url : null;
  const currentPdfError = pdfError?.courseId === courseId ? pdfError.message : "";

  const showError = useCallback((error: Error) => {
    setStatus(error.message);
    setBusy(false);
  }, []);
  const clearPageNavigation = useCallback(() => setPageNavigation(null), []);

  function navigateToPdfPage(targetCourseId: number, pageNumber: number) {
    setCourseId(targetCourseId);
    setPageNavigation({ courseId: targetCourseId, pageNumber });
    setStatus("");
  }

  const reload = async (targetConversationId = activeConversationId) => {
    if (targetConversationId === null) return;
    const [messages, threadList] = await Promise.all([
      getConversationMessages(targetConversationId),
      getStudentConversations(),
    ]);
    setMessageState({ conversationId: targetConversationId, items: messages });
    setConversations(threadList);
  };

  async function displayAnswer(result: Answer | SectionSearchAnswer) {
    setActiveConversationId(result.conversation_id);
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
    await reload(result.conversation_id);
    setStatus(
      isSectionSearchAnswer(result)
        ? `Best matching PDF: ${result.major_name} / ${result.module_name} / ${result.course_title}`
        : "",
    );
  }

  async function selectSearchCandidate(candidate: SectionSearchCandidate) {
    const pending = pendingCourseSelection;
    if (!pending) return;
    setBusy(true);
    setStatus(`Searching ${candidate.course_title}...`);
    try {
      const result = await askAcrossSections(
        pending.question,
        activeConversationId,
        candidate.course_id,
      );
      if (isCourseSelection(result)) {
        throw new Error("That PDF could not be selected. Choose another PDF and try again.");
      }
      setPendingCourseSelection(null);
      await displayAnswer(result);
    } catch (error) {
      showError(toError(error));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    getCourses().then((list) => {
      setCourses(list);
      setCourseId((current) => current || list[0]?.id || 0);
    }).catch(showError);
  }, [showError]);

  useEffect(() => {
    getStudentConversations().then((list) => {
      setConversations(list);
      if (list[0]) {
        setActiveConversationId(list[0].id);
        if (list[0].course_id) setCourseId(list[0].course_id);
      }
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
    if (activeConversationId === null) return;
    const refresh = () => {
      getConversationMessages(activeConversationId)
        .then((messages) => {
          setMessageState({ conversationId: activeConversationId, items: messages });
          return getStudentConversations();
        })
        .then(setConversations)
        .catch(showError);
    };
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [activeConversationId, showError]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const question = String(formData.get("question")).trim();
    const targetCourseId = courseId;
    if (!targetCourseId || !question) return;
    setPendingCourseSelection(null);
    setBusy(true);
    setStatus("Thinking...");
    try {
      if (askMode === "sections") {
        const result = await askAcrossSections(question, activeConversationId);
        if (isCourseSelection(result)) {
          setPendingCourseSelection({
            question,
            candidates: result.candidates,
          });
          form.reset();
          setStatus("Choose the PDF that best matches your question.");
          return;
        }
        await displayAnswer(result);
      } else {
        const result = await askQuestion(targetCourseId, question, activeConversationId);
        await displayAnswer(result);
      }
      form.reset();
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
        activeConversationId,
      );
      setActiveConversationId(result.conversation_id);
      setTeacherSuggestion(
        result.suggest_teacher
          ? { messageId: result.id, reason: result.suggestion_reason }
          : null,
      );
      await reload(result.conversation_id);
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
      const result = await requestTeacherHelp(
        targetCourseId,
        `I need help understanding this selected passage:\n\n${passage}`,
        activeConversationId,
      );
      setActiveConversationId(result.conversation_id);
      await reload(result.conversation_id);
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

  function startNewConversation() {
    setActiveConversationId(null);
    setPendingCourseSelection(null);
    setSearchMatch(null);
    setTeacherSuggestion(null);
    setStatus("New conversation started.");
  }

  function selectConversation(conversationId: number | null) {
    setActiveConversationId(conversationId);
    setPendingCourseSelection(null);
    setTeacherSuggestion(null);
    const conversation = conversations.find((item) => item.id === conversationId);
    if (conversation?.course_id) setCourseId(conversation.course_id);
    if (conversation?.course_title) {
      setSearchMatch({
        courseId: conversation.course_id ?? courseId,
        title: conversation.course_title,
        module: conversation.module_name ?? "",
        major: conversation.major_name ?? "",
      });
    } else {
      setSearchMatch(null);
    }
    setStatus("");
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
                key={courseId}
                fileUrl={pdfUrl}
                busy={busy}
                pageToNavigate={
                  pageNavigation?.courseId === courseId
                    ? pageNavigation.pageNumber
                    : null
                }
                onPageNavigationComplete={clearPageNavigation}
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
            <div className="flex items-center gap-2">
              <h2 className="font-semibold">Conversation</h2>
              <select
                value={activeConversationId ?? ""}
                onChange={(event) => {
                  const value = event.target.value;
                  selectConversation(value ? Number(value) : null);
                }}
                aria-label="Conversation history"
                className="min-w-0 flex-1 rounded border p-2 text-sm"
              >
                <option value="">New conversation</option>
                {conversations.map((conversation) => (
                  <option key={conversation.id} value={conversation.id}>
                    {conversation.title}
                    {conversation.course_title ? ` — ${conversation.course_title}` : ""}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={startNewConversation}
                className="shrink-0 rounded border px-3 py-2 text-sm"
              >
                New chat
              </button>
            </div>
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
              {pendingCourseSelection && (
                <section className="rounded border border-blue-500 p-3">
                  <p className="font-semibold">Which PDF matches your question?</p>
                  <p className="mt-1 text-sm opacity-80">
                    {pendingCourseSelection.question}
                  </p>
                  <ol className="mt-3 space-y-2">
                    {pendingCourseSelection.candidates.map((candidate, index) => (
                      <li key={candidate.course_id}>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => selectSearchCandidate(candidate)}
                          className="w-full rounded border p-2 text-left disabled:opacity-50"
                        >
                          <span className="block text-xs opacity-70">
                            Option {index + 1}
                          </span>
                          <span className="font-medium">{candidate.course_title}</span>
                          <span className="block text-xs opacity-70">
                            {candidate.major_name} / {candidate.module_name}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ol>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setPendingCourseSelection(null)}
                    className="mt-2 rounded border px-3 py-1 text-sm disabled:opacity-50"
                  >
                    Cancel
                  </button>
                </section>
              )}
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
                  {item.course_title && (
                    <p className="mb-1 text-xs opacity-60">
                      {item.major_name} / {item.module_name} / {item.course_title}
                    </p>
                  )}
                  <p className="font-semibold">{item.question}</p>
                  <AnswerSources
                    answer={item.answer}
                    courseId={item.course_id ?? courseId}
                    sources={item.sources ?? []}
                    onNavigatePage={navigateToPdfPage}
                  />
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
