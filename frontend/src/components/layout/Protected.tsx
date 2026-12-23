import { Suspense } from "react";
import { Navigate } from "react-router-dom";
import { Shell } from "./Shell";
import { useAuth } from "@/stores/auth";

export function Protected({ children }: { children: React.ReactNode }) {
  const token = useAuth((s) => s.token);
  if (!token) return <Navigate to="/login" replace />;
  return <Shell><Suspense fallback={<div className="p-10 text-center text-tx-dim">Loading…</div>}>{children}</Suspense></Shell>;
}
