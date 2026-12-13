"use client";

import { logout } from "@/lib/auth";

export default function LogoutButton() {
  return (
    <button type="button" onClick={logout} className="text-sm underline">
      Log out
    </button>
  );
}
