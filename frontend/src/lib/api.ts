const API = "http://localhost:8001";
export type Course = { id: number; title: string };
export type Answer = {id: number; answer: string};


export async function getCourses(): Promise<Course[]> {
    const res = await fetch(`${API}/courses`);
    if (!res.ok) throw new Error("Could not load courses");
    return res.json();
}

export async function createCourse(title: string): Promise<Course> {
    const res = await fetch(`${API}/courses`,{
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
    });
    if (!res.ok) throw new Error("Could not create course");
    return res.json();
}

export async function askQuestion(courseId: number, question: string): Promise<Answer> {
  const res = await fetch(`${API}/courses/${courseId}/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  if (!res.ok) throw new Error("Could not get an answer");
  return res.json();
}

export async function askTeacher(messageId: number): Promise<void> {
  const res = await fetch(`${API}/messages/${messageId}/help`, { method: "POST" });
  if (!res.ok) throw new Error("Could not notify the teacher");
}