"use client"; // runs in the browser

import { useEffect, useState } from "react";
import { Course, createCourse, getCourses } from "@/lib/api";

export default function TeacherPage() {
  const [courses, setCourses] = useState<Course[]>([]);

  // load the courses when the page opens
  useEffect(() => {
    getCourses().then(setCourses).catch(console.error);
  }, []);

  // send the new course, then add it to the list
  async function addCourse(formData: FormData) {
    const title = String(formData.get("title")).trim();
    if (!title) return;
    const course = await createCourse(title);
    setCourses((current) => [...current, course]);
  }

  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="mb-4 text-2xl font-bold">My courses</h1>
      <form action={addCourse} className="mb-6 flex gap-2">
        <input name="title" placeholder="Course title" required
          className="flex-1 rounded border p-2" />
        <button className="rounded bg-blue-600 px-4 text-white">Add</button>
      </form>
      <ul className="space-y-2">
        {courses.map((c) => (
          <li key={c.id} className="rounded border p-3">{c.title}</li>
        ))}
      </ul>
    </main>
  );
}