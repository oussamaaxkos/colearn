"use client";

import { useEffect } from "react";
import { getAuthSession } from "@/lib/auth";

export default function Home() {
  useEffect(() => {
    const session = getAuthSession();
    if (!session) {
      window.location.replace("/login");
    } else if (session.role === "teacher") {
      window.location.replace("/teacher");
    } else {
      window.location.replace("/student");
    }
  }, []);

  return <main className="p-8">Redirecting...</main>;
}
