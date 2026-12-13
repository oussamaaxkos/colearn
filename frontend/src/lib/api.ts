const API = "http://localhost:8001";

export type Course = {
  id: number;
  title: string;
  level: number;
  pdf_status: "unknown" | "not_indexed" | "indexing" | "indexed" | "failed";
  indexed_chunks: number | null;
};
export type Answer = { id: number; answer: string };
export type Message = {
  id: number; question: string; answer: string; needs_help: boolean;
  teacher_reply: string | null; email?: string | null; approved?: boolean;
};
export type Student = {
  id: number; email: string; questions: number; help_requests: number; status: string;
};
export type StudentDetail = {
  email: string;
  messages: {
    id: number; course: string; question: string; answer: string;
    ai_answer: string | null; teacher_reply: string | null;
    events: { kind: string; detail: string | null; created_at: string }[];
  }[];
};

// every request goes through here, with the login token
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = localStorage.getItem("token");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(`${API}${path}`, { ...init, headers });
  if (!res.ok) {
    if (res.status === 401 && token) {
      localStorage.removeItem("token");
      localStorage.removeItem("role");
      window.location.replace("/login");
    }
    const data = await res.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${res.status})`);
  }
  return res.json();
}

const post = (body: object): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const auth = (path: "login" | "register", email: string, password: string) =>
  request<{ token: string; role: string }>(`/${path}`, post({ email, password }));

// courses
export const getCourses = () => request<Course[]>("/courses");
export const createCourse = (title: string) => request<Course>("/courses", post({ title }));
export const updateCourse = (courseId: number, title: string) =>
  request<Course>(`/courses/${courseId}`, { ...post({ title }), method: "PUT" });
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

// student
export const askQuestion = (courseId: number, question: string) =>
  request<Answer>(`/courses/${courseId}/ask`, post({ question }));
export const askTeacher = (messageId: number) =>
  request(`/messages/${messageId}/help`, { method: "POST" });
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