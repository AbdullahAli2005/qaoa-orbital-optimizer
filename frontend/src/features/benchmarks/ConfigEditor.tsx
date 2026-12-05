/** YAML experiment editor with live client-side validation and task estimate (F-11). */
import { CheckCircle2, FileUp, XCircle } from "lucide-react";
import { useMemo } from "react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/form";
import { cn } from "@/lib/utils";

import { EXAMPLE_CONFIG, summarizeConfig } from "./transforms";

export function ConfigEditor({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const summary = useMemo(() => summarizeConfig(value), [value]);
  const lines = value.split("\n").length;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="outline" onClick={() => onChange(EXAMPLE_CONFIG)}>
          Load example
        </Button>
        <label className="hover:bg-accent inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border px-3 text-sm">
          <FileUp className="size-4" /> Open .yaml
          <input
            type="file"
            accept=".yaml,.yml,text/yaml"
            className="sr-only"
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (file) onChange(await file.text());
              e.target.value = "";
            }}
          />
        </label>
        <span className="text-muted-foreground ml-auto text-xs">{lines} lines</span>
      </div>
      <div className="flex rounded-md border font-mono text-xs">
        <div aria-hidden className="text-muted-foreground bg-muted/40 select-none border-r px-2 py-2 text-right leading-5">
          {Array.from({ length: lines }, (_, i) => (
            <div key={i}>{i + 1}</div>
          ))}
        </div>
        <Textarea
          aria-label="Experiment YAML"
          spellCheck={false}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Tab") {
              e.preventDefault();
              const el = e.currentTarget;
              const { selectionStart: s, selectionEnd: end } = el;
              onChange(value.slice(0, s) + "  " + value.slice(end));
              requestAnimationFrame(() => el.setSelectionRange(s + 2, s + 2));
            }
          }}
          className="min-h-80 resize-y rounded-none border-0 py-2 text-xs leading-5 shadow-none focus-visible:ring-0"
          wrap="off"
        />
      </div>
      <p
        className={cn("flex items-center gap-1.5 text-xs", summary.ok ? "text-emerald-600 dark:text-emerald-400" : "text-destructive")}
        data-testid="config-summary"
      >
        {summary.ok ? <CheckCircle2 className="size-3.5" /> : <XCircle className="size-3.5" />}
        {summary.ok
          ? `${summary.name}: ${summary.nInstanceSpecs} instances × ${summary.nSolvers} solver entries ≈ ${summary.estimate} runs`
          : summary.error}
      </p>
    </div>
  );
}
