# Problem formulations and QUBO construction

This note covers `backend/core/problems/` (Phase 3): how real orbital data becomes small
binary optimization problems, how those become QUBO and Ising Hamiltonians, and how
correctness is checked.

## Conventions

- One binary variable per graph node; nodes are always `0..n-1`. The NORAD id, vehicle,
  port and slot live in node attributes.
- **Bitstrings are written in variable order**: character `i` is `x_i`. Qiskit prints
  counts the other way round (qubit 0 rightmost); use `from_qiskit_bitstring`.
- **Basis-state index** `k` has `x_i = (k >> i) & 1`, the same ordering as Qiskit
  statevectors.
- **Spins:** `x = (1 − z)/2`, so `z = +1 ↔ x = 0` (Qiskit's `Z|0⟩ = +|0⟩`).

## The two QUBOs (no slack variables)

| Problem | Constrained form | Penalty QUBO (minimize) |
|---|---|---|
| P1 weighted vertex cover | min Σ c_i x_i, x_i + x_j ≥ 1 per edge | Σ c_i x_i + P Σ (1−x_i)(1−x_j) |
| P2 weighted max independent set | max Σ w_a x_a, x_a + x_b ≤ 1 per edge | −Σ w_a x_a + P Σ x_a x_b |

Qubits = nodes. The construction is verified term by term against qiskit-optimization's
own `QuadraticProgramToQubo`, which yields the identical operator (also slack-free for
these constraint shapes).

### Penalty (P-08)

For both problems, **P > max weight guarantees every QUBO minimizer is feasible**:

- **Vertex cover:** covering an uncovered edge by setting `x_i = 1` costs `c_i` but removes
  at least `P` of penalty.
- **Independent set:** clearing one endpoint of a violated edge loses `w_a` but removes at
  least `P`.

So the QUBO optimum equals the constrained optimum. The default is `P = 2 × max weight`;
experiment E8 sweeps the multiplier. `validate_penalty` re-checks the guarantee by full
enumeration for n ≤ 22 qubits, and a test shows a penalty below the bound really does
produce infeasible minimizers.

## P1 — collision-avoidance maneuver selection

**Pipeline:** conjunction screening (Phase 2) → conjunction graph → costs → forced
variables → optional extraction → `VertexCoverProblem`.

1. **Conjunction graph.** Nodes are objects; one edge per conjunction pair. Repeated
   encounters are aggregated on the edge: event count, closest miss, max Pc, first TCA.
2. **Cost model `mass_altitude_v1`.** `cost = class_weight × (n / n_ref) × fuel_factor`.
   - class weights: station 20, visiting vehicle 8, payload 3, constellation smallsat 1;
   - mean-motion ratio as the altitude/Δv proxy;
   - seeded ±20 % fuel factor per NORAD id, standing in for unknown propellant reserves.

   All of this is illustrative: TLEs carry no mass, propellant or maneuverability data.
3. **Non-maneuverable objects** (debris, rocket bodies, unknown) get infinite cost. They are
   *pre-solved* rather than given qubits:
   - pairs of two non-maneuverable objects are recorded as unresolvable;
   - their maneuverable partners are forced to `x = 1`, with the cost added to `constant`;
   - nodes left without edges are forced to `x = 0`.

   `full_assignment` maps a solution back to a complete maneuver plan by NORAD id.

On the fixtures, the 120-satellite Starlink shell over 72 h gives a 105-qubit, 119-edge,
6-component instance. On the bright-object catalog, every payload conjunction involves a
rocket body, so all decisions are forced and the builder reports that instead of
producing an empty problem.

## P2 — docking port / time-slot scheduling

**The port model is illustrative** (`configs/docking_ports.yaml`), not a real ISS
operations model. The vehicles are synthetic (seeded), since manifests aren't open data.

- **Slots:** 90 min over a 48 h horizon (32 slots). Four ports: fwd, zenith, nadir, aft.
  Crew vehicles may only use fwd and zenith.
- **Real-data input:** the ISS element set gives, for each slot's 15-minute **arrival
  window**, the sunlit fraction and ground-station contact (Phase 2 windows).
  - Why a window rather than the whole slot: a whole 90-min slot always contains about 62 %
    daylight, so a rule over whole slots never rejects anything.
  - A 90-min slot is about 3 minutes shorter than an orbit, so the lit arrival phase drifts.
    About 20 of 32 slots pass the default `min_sunlit_fraction = 0.5`.
- **Candidates** are `(vehicle, port, start slot)` triples that are port-compatible, inside
  the vehicle's window, fit within the horizon, and pass the arrival rules.
  `weight = priority × (1 + 0.1 × earliness)`.
- **Conflicts:**
  - the same vehicle twice;
  - the same port with overlapping occupancy (dwell + 1 turnaround slot);
  - arrivals of different vehicles on a shared approach corridor fewer than 2 slots apart.
    Zenith and nadir share the radial corridor in this model.

## Size control (P-09)

`select_nodes` picks an **induced subgraph**, which is always a valid instance of the same
problem. Dropped edges are recorded in `metadata.extraction`.

- `bfs`: a connected region grown from the highest-degree node, or from a seeded random node.
- `dense`: greedy minimum-degree peeling, which keeps the most interconnected core.
- `component`: the largest whole component that fits; falls back to `bfs` when none does.

## Synthetic controls (§6.3)

`synthetic_problem` builds seeded Erdős–Rényi, random-regular or Barabási–Albert graphs with
integer, uniform or unit weights, for either problem type. They are used for the real vs
random comparison (E5).

## Validation (P-10 and others)

| Check | Result |
|---|---|
| QUBO optimum = constrained optimum (hypothesis: random graphs n ≤ 12, both problems, P multiplier 1.01-5) | Holds in all 150 generated cases |
| Ising diagonal = QUBO energies; `SparsePauliOp` diagonal = QUBO energies (qubit ordering) | Exact to 1e-8 |
| Our Ising vs qiskit-optimization `QuadraticProgramToQubo(...).to_ising()` | Identical operator and offset |
| Penalty below the bound | Produces infeasible minimizers (shows the bound matters) |
| P2 optimal schedules | Re-checked pairwise against every conflict rule |
| P1 forced-variable logic | Every resolvable event has at least one maneuvering object in the decoded plan |

## Instance files

`save_instance` writes `data/instances/<id>.json`. The id is a hash of
`(kind, edges, weights, penalty, constant)`, and `load_instance` refuses files whose
content no longer matches their id.

CLI: `python -m cli problem p1|p2|synthetic|show|check|list` (see README).
