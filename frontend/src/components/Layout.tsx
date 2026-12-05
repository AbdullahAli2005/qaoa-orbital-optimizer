/** App shell: sidebar navigation, API status, theme and API-key settings (F-02). */
import {
  Atom,
  BarChart3,
  Boxes,
  Database,
  Globe2,
  KeyRound,
  LayoutDashboard,
  ListChecks,
  Menu,
  Monitor,
  Moon,
  Play,
  Rocket,
  Scale,
  Sun,
} from "lucide-react";
import { Suspense, useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";

import { useHealth } from "@/api/hooks";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Spinner } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/form";
import { Dialog, DialogClose, DialogContent, DialogTrigger } from "@/components/ui/overlay";
import { cn } from "@/lib/utils";
import { applyTheme, useSettings, type Theme } from "@/store/settings";

const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/data", label: "Data", icon: Database },
  { to: "/orbits", label: "Orbits", icon: Globe2 },
  { to: "/instances", label: "Instances", icon: Boxes },
  { to: "/run", label: "New run", icon: Play },
  { to: "/runs", label: "Runs", icon: ListChecks },
  { to: "/compare", label: "Compare", icon: Scale },
  { to: "/benchmarks", label: "Benchmarks", icon: BarChart3 },
  { to: "/docking", label: "Docking", icon: Rocket },
];

function HealthIndicator() {
  const health = useHealth();
  const ok = health.data?.status === "ok";
  const label = health.isPending
    ? "Checking API…"
    : health.isError
      ? "API unreachable"
      : `API ${health.data.status} · v${health.data.version}`;
  return (
    <div className="flex items-center gap-2 px-3 text-xs" title={health.data ? `Qiskit ${health.data.versions.qiskit ?? "?"}` : undefined}>
      <span
        aria-hidden
        className={cn(
          "size-2 rounded-full",
          health.isPending ? "bg-muted-foreground" : ok ? "bg-emerald-500" : "bg-destructive",
        )}
      />
      <span className="text-muted-foreground truncate" data-testid="api-status">
        {label}
      </span>
      {health.data && health.data.active_runs + health.data.active_benchmarks > 0 ? (
        <span className="text-muted-foreground ml-auto tabular-nums">
          {health.data.active_runs + health.data.active_benchmarks} active
        </span>
      ) : null}
    </div>
  );
}

const THEMES: { value: Theme; icon: typeof Sun; label: string }[] = [
  { value: "light", icon: Sun, label: "Light" },
  { value: "dark", icon: Moon, label: "Dark" },
  { value: "system", icon: Monitor, label: "System" },
];

function ThemeSwitch() {
  const theme = useSettings((s) => s.theme);
  const setTheme = useSettings((s) => s.setTheme);
  return (
    <div className="bg-muted flex rounded-md p-0.5" role="radiogroup" aria-label="Theme">
      {THEMES.map(({ value, icon: Icon, label }) => (
        <button
          key={value}
          role="radio"
          aria-checked={theme === value}
          aria-label={label}
          title={label}
          onClick={() => setTheme(value)}
          className={cn("rounded px-2 py-1", theme === value && "bg-background shadow-sm")}
        >
          <Icon className="size-3.5" />
        </button>
      ))}
    </div>
  );
}

function ApiKeyDialog() {
  const apiKey = useSettings((s) => s.apiKey);
  const setApiKey = useSettings((s) => s.setApiKey);
  const [draft, setDraft] = useState(apiKey);
  return (
    <Dialog onOpenChange={(open) => open && setDraft(apiKey)}>
      <DialogTrigger asChild>
        <Button size="icon" variant="ghost" aria-label="API key" title={apiKey ? "API key set" : "Set API key"}>
          <KeyRound className={cn(apiKey && "text-emerald-500")} />
        </Button>
      </DialogTrigger>
      <DialogContent title="API key" description="Only needed when the backend sets API_KEY. Sent as X-API-Key on write requests; stored in this browser.">
        <Field label="Key" htmlFor="api-key">
          <Input id="api-key" type="password" value={draft} onChange={(e) => setDraft(e.target.value)} autoComplete="off" />
        </Field>
        <div className="flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="outline" onClick={() => setApiKey("")}>
              Clear
            </Button>
          </DialogClose>
          <DialogClose asChild>
            <Button onClick={() => setApiKey(draft)}>Save</Button>
          </DialogClose>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function NavItems({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav className="flex flex-col gap-0.5 px-2" aria-label="Main">
      {NAV.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors",
              isActive ? "bg-accent text-accent-foreground font-medium" : "text-muted-foreground hover:bg-accent/60 hover:text-foreground",
            )
          }
        >
          <Icon className="size-4" />
          {label}
        </NavLink>
      ))}
    </nav>
  );
}

export function Layout() {
  const theme = useSettings((s) => s.theme);
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const readOnly = useHealth().data?.read_only ?? false;

  useEffect(() => {
    applyTheme(theme);
    if (theme !== "system" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const listener = () => applyTheme("system");
    mq.addEventListener?.("change", listener);
    return () => mq.removeEventListener?.("change", listener);
  }, [theme]);

  const brand = (
    <div className="flex items-center gap-2 px-5 py-4">
      <Atom className="text-primary size-5" />
      <span className="font-semibold tracking-tight">QAOA Orbital</span>
    </div>
  );

  return (
    <div className="flex min-h-screen">
      <aside className="bg-card/40 sticky top-0 hidden h-screen w-56 shrink-0 flex-col border-r md:flex">
        {brand}
        <NavItems />
        <div className="mt-auto flex flex-col gap-3 border-t py-3">
          <HealthIndicator />
          <div className="flex items-center justify-between px-3">
            <ThemeSwitch />
            <ApiKeyDialog />
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="bg-background/95 sticky top-0 z-30 flex items-center gap-2 border-b px-4 py-2 md:hidden">
          <Button size="icon" variant="ghost" aria-label="Open menu" onClick={() => setMobileOpen((v) => !v)}>
            <Menu />
          </Button>
          <Atom className="text-primary size-5" />
          <span className="font-semibold">QAOA Orbital</span>
          <div className="ml-auto flex items-center gap-1">
            <ThemeSwitch />
            <ApiKeyDialog />
          </div>
        </header>
        {mobileOpen ? (
          <div className="bg-background border-b py-2 md:hidden">
            <NavItems onNavigate={() => setMobileOpen(false)} />
            <div className="mt-2">
              <HealthIndicator />
            </div>
          </div>
        ) : null}

        {readOnly ? (
          <div role="status" className="border-b bg-amber-500/10 px-4 py-2 text-center text-xs text-amber-800 dark:text-amber-300">
            Read-only demo: browsing precomputed results. Creating instances and launching runs is disabled.
          </div>
        ) : null}
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 md:px-8">
          <ErrorBoundary resetKey={location.pathname}>
            <Suspense fallback={<Spinner className="p-6" />}>
              <Outlet />
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}
