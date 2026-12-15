import type { ReactNode } from "react";
import RequireRole from "@/components/RequireRole";
import LogoutButton from "@/components/LogoutButton";

export default function StudentLayout({ children }: { children: ReactNode }) {
  return (
    <RequireRole role="student">
      <div className="flex min-h-screen w-full flex-col">
        <header className="flex shrink-0 justify-end px-4 py-3 md:px-6">
          <LogoutButton />
        </header>
        <div className="min-h-0 flex-1">{children}</div>
      </div>
    </RequireRole>
  );
}
