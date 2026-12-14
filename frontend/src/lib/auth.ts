export type AuthSession = {
  role: "student" | "teacher" | "admin";
};

export function clearAuthSession() {
  localStorage.removeItem("token");
  localStorage.removeItem("role");
}

export function getAuthSession(): AuthSession | null {
  const token = localStorage.getItem("token");
  if (!token) return null;

  try {
    const encodedPayload = token.split(".")[1];
    const base64 = encodedPayload.replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64.padEnd(base64.length + ((4 - base64.length % 4) % 4), "=");
    const payload = JSON.parse(atob(padded)) as { role?: string; exp?: number };

    if (!payload.exp || payload.exp * 1000 <= Date.now()) {
      clearAuthSession();
      return null;
    }
    if (payload.role !== "student" && payload.role !== "teacher" && payload.role !== "admin") {
      clearAuthSession();
      return null;
    }
    return { role: payload.role };
  } catch {
    clearAuthSession();
    return null;
  }
}

export function logout() {
  clearAuthSession();
  window.location.replace("/login");
}
