"use client";

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { getAuthSession } from "@/lib/auth";

export default function RequireRole({
  role,
  children,
}: {
  role: "student" | "teacher";
  children: ReactNode;
}) {
  const [allowed, setAllowed] = useState(false);

  useEffect(() => {
    const session = getAuthSession();
    if (!session) {
      window.location.replace("/login");
    } else if (session.role !== role) {
      window.location.replace(session.role === "teacher" ? "/teacher" : "/student");
    } else {
      setAllowed(true);
    }
  }, [role]);

  if (!allowed) return <main className="p-8">Checking access...</main>;
  return children;
}
