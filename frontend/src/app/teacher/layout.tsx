import type { ReactNode } from "react";
import RequireRole from "@/components/RequireRole";
import LogoutButton from "@/components/LogoutButton";

export default function TeacherLayout({ children }: { children: ReactNode }) {
  return (
    <RequireRole role="teacher">
      <div className="mx-auto max-w-xl p-8">
        <div className="mb-4 flex justify-end"><LogoutButton /></div>
        {children}
      </div>
    </RequireRole>
  );
}
