/** /instances: list + creation form (F-05). */
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { useInstances, type InstanceFilters } from "@/api/hooks";
import { CsvButton, PageHeader, Pager } from "@/components/common";
import { EmptyState, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/form";
import { Badge, Table, TBody, Td, Th, THead, Tr } from "@/components/ui/misc";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/overlay";
import { InstanceForm } from "@/features/instances/InstanceForm";
import { fmtNum, fmtRelative, KIND_LABEL, SOURCE_LABEL } from "@/lib/format";

export default function InstancesPage() {
  const navigate = useNavigate();
  const [filters, setFilters] = useState<InstanceFilters>({ limit: 25, offset: 0 });
  const [open, setOpen] = useState(false);
  const instances = useInstances(filters);
  const update = (patch: Partial<InstanceFilters>) => setFilters((f) => ({ ...f, ...patch, offset: 0 }));

  return (
    <>
      <PageHeader
        title="Instances"
        description="Problem instances: P1 collision avoidance (vertex cover), P2 docking (independent set), synthetic graphs."
        actions={
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogTrigger asChild>
              <Button>
                <Plus /> New instance
              </Button>
            </DialogTrigger>
            <DialogContent title="New instance" className="max-w-2xl">
              <InstanceForm
                onCreated={(inst) => {
                  setOpen(false);
                  navigate(`/instances/${inst.id}`);
                }}
              />
            </DialogContent>
          </Dialog>
        }
      />
      <Card>
        <CardHeader>
          <div className="flex flex-wrap gap-2">
            <Select aria-label="Problem kind" className="w-48" value={filters.kind ?? ""} onChange={(e) => update({ kind: (e.target.value || undefined) as InstanceFilters["kind"] })}>
              <option value="">All problems</option>
              <option value="vertex_cover">Vertex cover</option>
              <option value="max_independent_set">Max independent set</option>
            </Select>
            <Select aria-label="Source" className="w-48" value={filters.source ?? ""} onChange={(e) => update({ source: e.target.value || undefined })}>
              <option value="">All sources</option>
              <option value="real">P1 · real</option>
              <option value="docking">P2 · docking</option>
              <option value="synthetic">Synthetic</option>
              <option value="upload">Uploaded</option>
            </Select>
            <Input aria-label="Max qubits" type="number" min={1} placeholder="max qubits" className="w-32" value={filters.max_qubits ?? ""} onChange={(e) => update({ max_qubits: e.target.value ? Number(e.target.value) : undefined })} />
          </div>
          <CsvButton rows={(instances.data?.items ?? []) as unknown as Record<string, unknown>[]} filename="instances" />
        </CardHeader>
        <CardContent>
          <QueryState
            query={instances}
            isEmpty={(d) => d.items.length === 0}
            empty={
              <EmptyState
                title="No instances"
                description="Generate one from real conjunctions, a docking scenario, or a synthetic graph."
                action={<Button onClick={() => setOpen(true)}>New instance</Button>}
              />
            }
          >
            {(d) => (
              <>
                <Table>
                  <THead>
                    <Tr>
                      <Th>Name</Th>
                      <Th>Problem</Th>
                      <Th>Source</Th>
                      <Th className="text-right">Qubits</Th>
                      <Th className="text-right">Edges</Th>
                      <Th className="text-right">Penalty</Th>
                      <Th>Created</Th>
                    </Tr>
                  </THead>
                  <TBody>
                    {d.items.map((i) => (
                      <Tr key={i.id}>
                        <Td>
                          <Link to={`/instances/${i.id}`} className="font-medium hover:underline">
                            {i.name}
                          </Link>
                          <p className="text-muted-foreground font-mono text-xs">{i.id}</p>
                        </Td>
                        <Td>{KIND_LABEL[i.kind] ?? i.kind}</Td>
                        <Td>
                          <Badge variant={i.source === "real" ? "info" : i.source === "docking" ? "warning" : "secondary"}>{SOURCE_LABEL[i.source] ?? i.source}</Badge>
                        </Td>
                        <Td className="text-right tabular-nums">{i.n_qubits}</Td>
                        <Td className="text-right tabular-nums">{i.n_edges}</Td>
                        <Td className="text-right tabular-nums">{fmtNum(i.penalty)}</Td>
                        <Td className="text-muted-foreground text-xs">{fmtRelative(i.created_at)}</Td>
                      </Tr>
                    ))}
                  </TBody>
                </Table>
                <Pager offset={d.offset} limit={d.limit} total={d.total} onChange={(offset) => setFilters((f) => ({ ...f, offset }))} />
              </>
            )}
          </QueryState>
        </CardContent>
      </Card>
    </>
  );
}
