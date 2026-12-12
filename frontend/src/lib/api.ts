const API = "http://localhost:8001";
export type Course = { id: number; title: string };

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




