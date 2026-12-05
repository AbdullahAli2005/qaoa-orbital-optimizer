/** Routes and providers (F-02). Pages are code-split so 3D/chart code loads on demand. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, useState, type ReactNode } from "react";
import { BrowserRouter, Route, Routes } from "react-router";

import { ApiError } from "@/api/client";
import { Layout } from "@/components/Layout";

const Dashboard = lazy(() => import("@/pages/Dashboard"));
const DataPage = lazy(() => import("@/pages/DataPage"));
const OrbitsPage = lazy(() => import("@/pages/OrbitsPage"));
const InstancesPage = lazy(() => import("@/pages/InstancesPage"));
const InstanceDetailPage = lazy(() => import("@/pages/InstanceDetailPage"));
const RunPage = lazy(() => import("@/pages/RunPage"));
const RunsPage = lazy(() => import("@/pages/RunsPage"));
const RunDetailPage = lazy(() => import("@/pages/RunDetailPage"));
const ComparePage = lazy(() => import("@/pages/ComparePage"));
const BenchmarksPage = lazy(() => import("@/pages/BenchmarksPage"));
const BenchmarkDetailPage = lazy(() => import("@/pages/BenchmarkDetailPage"));
const DockingPage = lazy(() => import("@/pages/DockingPage"));
const NotFound = lazy(() => import("@/pages/NotFound"));

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 10_000,
        refetchOnWindowFocus: false,
        // Do not retry client errors (404, 422, …): they will not fix themselves.
        retry: (count, error) =>
          !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 2,
      },
    },
  });
}

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="data" element={<DataPage />} />
        <Route path="orbits" element={<OrbitsPage />} />
        <Route path="instances" element={<InstancesPage />} />
        <Route path="instances/:id" element={<InstanceDetailPage />} />
        <Route path="run" element={<RunPage />} />
        <Route path="runs" element={<RunsPage />} />
        <Route path="runs/:id" element={<RunDetailPage />} />
        <Route path="compare" element={<ComparePage />} />
        <Route path="benchmarks" element={<BenchmarksPage />} />
        <Route path="benchmarks/:id" element={<BenchmarkDetailPage />} />
        <Route path="docking" element={<DockingPage />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}

export function Providers({ children, client }: { children: ReactNode; client?: QueryClient }) {
  const [qc] = useState(() => client ?? makeQueryClient());
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

export default function App() {
  return (
    <Providers>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </Providers>
  );
}
