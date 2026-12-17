const API = "http://localhost:8001";

function getErrorMessage(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.flatMap((issue: unknown) => {
      if (typeof issue !== "object" || issue === null || !("msg" in issue)) return [];
      const message = issue.msg;
      if (typeof message !== "string") return [];
      const locationParts: unknown[] =
        "loc" in issue && Array.isArray(issue.loc) ? issue.loc : [];
      const location = locationParts
        .filter((part): part is string | number =>
          typeof part === "string" || typeof part === "number")
        .join(".");
      return [location ? `${location}: ${message}` : message];
    });
    if (messages.length > 0) return messages.join("; ");
  }
  return `Request failed (${status})`;
}

export type Course = {
  id: number;
  title: string;
  level: number;
  pdf_status: "unknown" | "not_indexed" | "indexing" | "indexed" | "failed";
  indexed_chunks: number | null;
  module_id: number;
  module_name: string;
  major_id: number;
  major_name: string;
};
export type Major = {
  id: number;
  name: string;
  owner_teacher_id: number;
  is_owner: boolean;
};
export type Module = {
  id: number;
  major_id: number;
  name: string;
  is_owner: boolean;
};
export type Section = {
  id: number;
  module_id: number;
  major_id: number;
  name: string;
  is_owner: boolean;
};
export type SectionRoster = {
  section_id: number;
  is_owner: boolean;
  teachers: { id: number; email: string }[];
  students: { id: number; email: string; enrolled_at: string }[];
};
export type Answer = {
  id: number;
  answer: string;
  suggest_teacher: boolean;
  suggestion_reason: string;
  conversation_id: number;
  sources: AnswerSource[];
};
export type AnswerSource = {
  page_number: number;
  text: string;
  images: string[];
  image_captions?: Record<string, string>;
};
export type SectionSearchAnswer = Answer & {
  course_id: number;
  course_title: string;
  module_name: string;
  major_name: string;
};
export type SectionSearchCandidate = {
  course_id: number;
  course_title: string;
  module_name: string;
  major_name: string;
};
export type SectionSearchSelection = {
  selection_required: true;
  conversation_id: number | null;
  candidates: SectionSearchCandidate[];
};
export type SectionSearchResult = SectionSearchAnswer | SectionSearchSelection;
export type AuthResult = {
  token: string;
  role: "student" | "teacher" | "admin";
  must_change_password: boolean;
} | {
  requires_otp: true;
  challenge: string;
  delivery_address: string;
};
export type AdminStudent = {
  id: number;
  email: string;
  major_id: number | null;
  major_name: string | null;
};
export type Message = {
  id: number; question: string; answer: string; needs_help: boolean;
  teacher_reply: string | null; email?: string | null; approved?: boolean;
  conversation_id?: number | null; course_id?: number; course_title?: string;
  module_name?: string; major_name?: string;
  sources?: AnswerSource[];
};
export type Conversation = {
  id: number;
  title: string;
  updated_at: string;
  course_id: number | null;
  course_title: string | null;
  module_name: string | null;
  major_name: string | null;
};
export type Student = {
  id: number; email: string; majors: string[]; sections: string[];
  questions: number; help_requests: number; status: string;
};
export type StudentDetail = {
  email: string;
  majors: string[];
  sections: string[];
  modules: string[];
  messages: {
    id: number; course: string; module: string; question: string; answer: string;
    ai_answer: string | null; teacher_reply: string | null;
    events: { kind: string; detail: string | null; created_at: string }[];
  }[];
};

// every request goes through here, with the login token
async function requestResponse(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = localStorage.getItem("token");
  if (token && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(`${API}${path}`, { ...init, headers });
  if (!res.ok) {
    if (res.status === 401 && token) {
      localStorage.removeItem("token");
      localStorage.removeItem("role");
      window.location.replace("/login");
    }
    const data: unknown = await res.json().catch(() => null);
    const detail = typeof data === "object" && data !== null && "detail" in data
      ? data.detail
      : undefined;
    throw new Error(getErrorMessage(detail, res.status));
  }
  return res;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await requestResponse(path, init);
  return res.json();
}

const post = (body: object): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const auth = (email: string, password: string) =>
  request<AuthResult>("/login", post({ email, password }));
export const verifyFirstLogin = (challenge: string, code: string) =>
  request<Extract<AuthResult, { token: string }>>(
    "/verify-first-login",
    post({ challenge, code }),
  );
export const changeTemporaryPassword = (password: string, token: string) =>
  request<Extract<AuthResult, { token: string }>>(
    "/change-temporary-password",
    {
      ...post({ password }),
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
    },
  );

// academic organization
export const getMajors = () => request<Major[]>("/majors");
export const createMajor = (name: string) => request<Major>("/majors", post({ name }));
export const getModules = (majorId: number) => request<Module[]>(`/majors/${majorId}/modules`);
export const createModule = (majorId: number, name: string) =>
  request<Module>(`/majors/${majorId}/modules`, post({ name }));
export const getSections = (moduleId: number) =>
  request<Section[]>(`/modules/${moduleId}/sections`);
export const createSection = (moduleId: number, name: string) =>
  request<Section>(`/modules/${moduleId}/sections`, post({ name }));
export const getSectionRoster = (sectionId: number) =>
  request<SectionRoster>(`/sections/${sectionId}/roster`);
export const assignSectionTeacher = (sectionId: number, email: string) =>
  request(`/sections/${sectionId}/teachers`, post({ email }));
export const assignSectionStudent = (sectionId: number, email: string) =>
  request(`/sections/${sectionId}/students`, post({ email }));
export const enrollMajorInSection = (sectionId: number, majorId: number) =>
  request<{ section_id: number; added: number }>(
    `/sections/${sectionId}/students/bulk`,
    post({ major_id: majorId }),
  );
export const createJoinCode = (sectionId: number) =>
  request<{ code: string; expires_at: string }>(`/sections/${sectionId}/join-code`, { method: "POST" });
export const joinSection = (code: string) =>
  request<{ id: number; section: string; module: string; major: string }>(
    "/section-enrollments/join",
    post({ code }),
  );
export const getAdminMajors = () => request<{ id: number; name: string }[]>("/admin/majors");
export const getAdminStudents = () => request<AdminStudent[]>("/admin/students");
export const changeStudentMajor = (studentId: number, majorId: number) =>
  request<{
    student_id: number;
    major_id: number;
    previous_major_id: number | null;
    changed: boolean;
    removed_section_enrollments: number;
  }>(`/admin/students/${studentId}/major`, {
    ...post({ major_id: majorId }),
    method: "PUT",
  });
export const provisionAccounts = (
  role: "student" | "teacher",
  accounts: { email: string; personal_email: string }[],
  majorId?: number,
) => request<{
  role: "student" | "teacher";
  accounts: { email: string; temporary_password: string }[];
}>("/admin/accounts", post({ role, accounts, ...(majorId ? { major_id: majorId } : {}) }));

// courses
export const getCourses = () => request<Course[]>("/courses");
export const createCourse = (moduleId: number, title: string) =>
  request<Course>("/courses", post({ title, module_id: moduleId }));
export const updateCourse = (courseId: number, title: string, moduleId: number) =>
  request<Course>(`/courses/${courseId}`, { ...post({ title, module_id: moduleId }), method: "PUT" });
export const deleteCourse = (courseId: number) =>
  request<{ id: number }>(`/courses/${courseId}`, { method: "DELETE" });
export const setLevel = (courseId: number, level: number) =>
  request(`/courses/${courseId}/level`, post({ level }));

export function uploadPdf(courseId: number, file: File) {
  const body = new FormData();
  body.append("file", file);
  return request<{ chunks: number; pdf_status: Course["pdf_status"] }>(
    `/courses/${courseId}/pdf`,
    { method: "POST", body },
  );
}
export async function getCoursePdf(courseId: number): Promise<Blob> {
  const response = await requestResponse(`/courses/${courseId}/pdf`);
  return response.blob();
}
export async function getCoursePdfImage(courseId: number, imagePath: string): Promise<Blob> {
  const response = await requestResponse(
    `/courses/${courseId}/pdf/image?path=${encodeURIComponent(imagePath)}`,
  );
  return response.blob();
}

// student
export const askQuestion = (
  courseId: number,
  question: string,
  conversationId?: number | null,
) =>
  request<Answer>(
    `/courses/${courseId}/ask`,
    post({ question, ...(conversationId ? { conversation_id: conversationId } : {}) }),
  );
export const askAcrossSections = (
  question: string,
  conversationId?: number | null,
  selectedCourseId?: number,
) =>
  request<SectionSearchResult>(
    "/student/ask",
    post({
      question,
      ...(conversationId ? { conversation_id: conversationId } : {}),
      ...(selectedCourseId ? { selected_course_id: selectedCourseId } : {}),
    }),
  );
export const requestTeacherHelp = (
  courseId: number,
  question: string,
  conversationId?: number | null,
) =>
  request<{
    id: number;
    answer: string;
    needs_help: boolean;
    conversation_id: number;
  }>(
    `/courses/${courseId}/help`,
    post({ question, ...(conversationId ? { conversation_id: conversationId } : {}) }),
  );
export const askTeacher = (messageId: number) =>
  request(`/messages/${messageId}/help`, { method: "POST" });
export const getStudentConversations = () =>
  request<Conversation[]>("/student/conversations");
export const getConversationMessages = (conversationId: number) =>
  request<Message[]>(`/student/conversations/${conversationId}/messages`);
export const getMyMessages = (courseId: number) =>
  request<Message[]>(`/courses/${courseId}/my-messages`);

// teacher
export const getMessages = (courseId: number) =>
  request<Message[]>(`/courses/${courseId}/messages`);
export const replyToMessage = (messageId: number, reply: string) =>
  request(`/messages/${messageId}/reply`, post({ reply }));
export const sendHint = (messageId: number, answer: string) =>
  request(`/messages/${messageId}/hint`, post({ answer }));
export const getNotifications = () =>
  request<{ course_id: number; pending: number }[]>("/notifications");
export const getStudents = () => request<Student[]>("/students");
export const getStudent = (id: string) => request<StudentDetail>(`/students/${id}`);