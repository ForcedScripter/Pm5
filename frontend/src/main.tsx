import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, lazy } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Protected } from "@/components/layout/Protected";
import Login from "@/pages/Login";
import Terminal from "@/pages/Terminal";
import "./index.css";

const Settings = lazy(() => import("@/pages/Settings"));
const Logs = lazy(() => import("@/pages/Logs"));
const Signals = lazy(() => import("@/pages/Signals"));
const History = lazy(() => import("@/pages/History"));
const Backtest = lazy(() => import("@/pages/Backtest"));

const qc = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/" element={<Protected><Terminal /></Protected>} />
          <Route path="/settings" element={<Protected><Settings /></Protected>} />
          <Route path="/history" element={<Protected><History /></Protected>} />
          <Route path="/backtest" element={<Protected><Backtest /></Protected>} />
          <Route path="/logs" element={<Protected><Logs /></Protected>} />
          <Route path="/signals" element={<Protected><Signals /></Protected>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
