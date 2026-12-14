import type { ReactNode } from "react";
import RequireRole from "@/components/RequireRole";
import LogoutButton from "@/components/LogoutButton";

export default function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <RequireRole role="admin">
      <div className="mx-auto max-w-4xl p-8">
        <div className="mb-4 flex justify-end"><LogoutButton /></div>
        {children}
      </div>
    </RequireRole>
  );
}
