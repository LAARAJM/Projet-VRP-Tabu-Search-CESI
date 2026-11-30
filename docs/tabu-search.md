# Tabu search: how it works and what we found

Author: Mohamed · Part of the team comparison of three metaheuristics (tabu search, simulated annealing, genetic algorithm).

## In short

- **Method:** tabu search on the CVRP with exactly $k$ trucks.
- **Code:** [`solution/solvers/tabu.py`](../solution/solvers/tabu.py) · full analysis: [`notebooks/02-tabu-search.ipynb`](../notebooks/02-tabu-search.ipynb)
- **Result:** on 20 X instances (100 to 189 customers), 5 seeds, 30 s per run, **all 100 runs are valid** and the **median gap to the best known solution is 1.81 %**. Every instance is under the 7 % target.
- **Main limit:** too slow at 1,000 customers (27.6 % gap after 60 s, still improving).

The [comparison table](#comparison-table-for-the-three-methods) at the end is meant to be filled in by each of us with the same measures.

---

## 1. How the algorithm works

### The idea

A simple **local search** applies small changes (*moves*) that shorten the routes, and stops when no move helps: it is stuck in a **local optimum**, which is often far from the best solution.

**Tabu search** keeps going:

1. At each iteration, it applies the **best allowed move, even if it makes the solution worse**. This is how it climbs out of a local optimum.
2. To avoid undoing that move right away and going round in circles, it keeps a **tabu list**: the arcs a move just removed cannot be added back for a few iterations (the **tabu tenure**).
3. A tabu move is still allowed if it gives a new best valid solution (**aspiration criterion**).
4. It always keeps the **best valid solution** found so far and returns it at the end.

### Pseudo-code

```text
TABU-SEARCH(instance, time limit)
 1  S ← sweep start with exactly k routes
 2  best ← S if S is valid, otherwise none
 3  tabu ← empty
 4  while time is left do
 5      M ← best move of S, among the moves that are not tabu
 6          (a tabu move is allowed if it gives a new best valid solution)
 7      apply M to S
 8      for each arc (i, j) removed by M do
 9          tabu[(i, j)] ← now + random tenure in [25, 50]
10      if S is valid and distance(S) < distance(best) then best ← S
11      adapt the overload penalty α
12      if no new best for 500 iterations then
13          S ← best with 10 % of customers moved at random; tabu ← empty
14  return best
```

### Details of our version

| Part | What we do |
|---|---|
| **Start** | Sort customers by their angle around the depot ("sweep") and cut the circle into $k$ groups with about the same demand. The starting angle depends on the seed. |
| **Moves** | *Relocate* (move a customer before/after another one), *swap* (exchange two customers of two trucks), *2-opt\** (exchange the ends of two routes), *2-opt* (reverse part of a route, symmetric distances only). Every move keeps exactly $k$ nonempty routes. |
| **Fast evaluation** | The change in distance of a move is computed from the few arcs it changes, in $O(1)$. |
| **Granular neighborhood** | A customer is only combined with its 20 closest customers, so an iteration costs $O(20n)$ instead of $O(n^2)$. |
| **Overloaded trucks** | Allowed during the search, with a penalty: cost = distance + α × (load above $Q$). α × 1.5 after 10 overloaded iterations, ÷ 1.5 after 10 valid ones. Only valid solutions can become the best. |
| **Repair moves** | A customer of an overloaded truck may move to **any** truck, or swap with a lighter customer anywhere. Without them, our first version found no valid solution in 10 s on the tightest instances (X-n148-k46, X-n172-k51). |
| **Restart** | After 500 iterations without a new best: restart from the best with 10 % of customers moved at random, and empty the tabu list. |

### Code structure

| Function | Role |
|---|---|
| `solve()` | Entry point called by the team benchmark: checks the input, prepares, runs the search, returns the best routes. |
| `_neighbor_lists()` | The 20 closest customers of each customer. |
| `_sweep_start()` | Starting solution with exactly $k$ routes. |
| `run()` | Main loop; writes removed arcs into the tabu list and adapts α. |
| `_best_move()` / `consider()` | Try all moves; keep the best allowed one (tabu check + aspiration). |
| `_is_tabu()` | Is one of the arcs this move would add still tabu? |
| `_apply()` | Apply the chosen move; return the removed arcs. |
| `_record()` | Keep the solution if it is valid and shorter than the best. |
| `_perturb()` | Random moves for a restart. |

A visual explanation with 3 diagrams (in French) has been shared with the team.

---

## 2. How we tested it

We suggest using **the same protocol for the three methods**, so the conclusions can be compared directly.

| Item | Choice |
|---|---|
| Instances | The 20 smallest X instances (Uchoa et al., 2017): X-n101-k25 to X-n190-k8 |
| Trucks | $k$ = number of routes in the best known solution (team rule) |
| Measure | gap = 100 × (our distance − best known) / best known |
| Time limit | **30 s per run** |
| Seeds | 0, 1, 2, 3, 4 (5 runs per instance) |
| Checks | Team validator (independent from the solver) |
| Baseline | Team `simple` solver |
| Parameter tuning | On 5 **other** instances (X-n200 to X-n223), not on the test instances |
| Scale test | X-n303-k21, X-n502-k39, X-n1001-k43, 3 seeds, 60 s |

To run another solver with exactly this protocol, copy `solution/experiments/tabu-main-1.json` and `tabu-main-2.json` and replace the `tabu` experiment with your solver and parameters. Then:

```sh
python -m solution solution/experiments/tabu-main-1.json
python -m solution solution/experiments/tabu-main-2.json
```

**Important:** the limit is in seconds, so a faster computer does more iterations and gets better results. Our two computers differ by a factor of about 2.7. **For the final comparison, the three methods must run on the same computer.**

---

## 3. Results

### Parameter tuning (5 tuning instances, 2 seeds, 30 s)

| Setting | Mean gap | Median gap |
|---|---:|---:|
| tenure 25–50 + restart after 500 (**chosen**) | 4.10 % | 2.95 % |
| tenure 25–50 | 4.15 % | 3.03 % |
| restart after 500 | 4.17 % | 2.75 % |
| tenure 50–100 | 4.46 % | 3.26 % |
| default (tenure 10–25, restart 3000) | 4.65 % | 3.90 % |
| no restart | 4.65 % | 3.90 % |
| 10 neighbors | 4.89 % | 3.85 % |
| 40 neighbors | 5.09 % | 3.33 % |
| tenure 5–10 | 5.95 % | 5.56 % |

"Default" and "no restart" are identical: with `restart_after = 3000`, no restart happens in 30 s.

A tenure that is too short makes the search go round in circles; one that is too long forbids too many good moves. The differences between the best settings are smaller than the differences between seeds.

### Main results (20 instances × 5 seeds × 30 s)

| Measure | Tabu search | Simple baseline |
|---|---:|---:|
| Valid runs | 100 / 100 | 95 / 100 (none on X-n125-k30) |
| Median gap | **1.81 %** | 295.7 % |
| Mean gap | 2.05 % | 276.1 % |
| Instances with median gap ≤ 7 % | 20 / 20 | 0 / 20 |
| Worst run | 4.85 % | — |
| Largest best–worst spread over 5 seeds | 2.89 points | — |

![Gap per instance](img/tabu-gap-per-instance.png)

<details>
<summary>Per-instance results</summary>

| Instance | $n$ | $k$ | Best gap | Median gap | Worst gap | Simple baseline |
|---|---:|---:|---:|---:|---:|---:|
| X-n101-k25 | 100 | 26 | 0.45 % | 1.44 % | 2.15 % | 123.4 % |
| X-n106-k14 | 105 | 14 | 0.72 % | 1.03 % | 1.52 % | 124.9 % |
| X-n110-k13 | 109 | 13 | 0.91 % | 1.35 % | 1.79 % | 295.5 % |
| X-n115-k10 | 114 | 10 | 0.69 % | 0.93 % | 1.18 % | 339.7 % |
| X-n120-k6 | 119 | 6 | 0.88 % | 1.39 % | 1.99 % | 424.8 % |
| X-n125-k30 | 124 | 30 | 1.37 % | 1.61 % | 1.79 % | no valid solution |
| X-n129-k18 | 128 | 18 | 1.42 % | 2.41 % | 2.61 % | 166.6 % |
| X-n134-k13 | 133 | 13 | 2.16 % | 3.61 % | 4.19 % | 304.4 % |
| X-n139-k10 | 138 | 10 | 1.21 % | 1.60 % | 1.82 % | 411.0 % |
| X-n143-k7 | 142 | 7 | 0.78 % | 2.49 % | 3.66 % | 420.7 % |
| X-n148-k46 | 147 | 47 | 0.74 % | 1.28 % | 1.93 % | 110.1 % |
| X-n153-k22 | 152 | 23 | 1.14 % | 2.32 % | 3.29 % | 259.8 % |
| X-n157-k13 | 156 | 13 | 1.34 % | 1.38 % | 1.48 % | 334.9 % |
| X-n162-k11 | 161 | 11 | 2.04 % | 2.22 % | 2.65 % | 445.0 % |
| X-n167-k10 | 166 | 10 | 3.12 % | 3.84 % | 4.85 % | 380.3 % |
| X-n172-k51 | 171 | 53 | 1.80 % | 2.34 % | 2.69 % | 112.8 % |
| X-n176-k26 | 175 | 26 | 1.03 % | 2.23 % | 2.74 % | 154.7 % |
| X-n181-k23 | 180 | 23 | 1.11 % | 1.42 % | 1.55 % | 210.0 % |
| X-n186-k15 | 185 | 15 | 3.32 % | 3.53 % | 4.32 % | 332.5 % |
| X-n190-k8 | 189 | 8 | 2.84 % | 3.16 % | 3.47 % | 295.7 % |

</details>

### Quality over time

| After | 1 s | 5 s | 10 s | 30 s |
|---|---:|---:|---:|---:|
| Median gap | 6.8 % | 3.4 % | 2.6 % | 1.8 % |

Half of the runs have a valid solution after 0.2 s, and all of them after 3.3 s.

![Gap over time](img/tabu-gap-over-time.png)

### Larger instances (3 seeds, 60 s)

| Instance | Median gap | Iterations in 60 s |
|---|---:|---:|
| X-n303-k21 | 3.83 % | about 2,360 |
| X-n502-k39 | 1.73 % | about 1,340 |
| X-n1001-k43 | **27.6 %** | about 520 |

---

## 4. Conclusions

**Strengths**

1. **Good, valid solutions:** median gap 1.81 %, all 100 runs valid, every instance under 7 %.
2. **Reliable:** the seed changes the result by at most 2.9 points; the worst run stays under 5 %.
3. **Fast to a good answer:** 3.4 % after 5 s, 2.6 % after 10 s.
4. **Works on tight instances** (trucks 95–100 % full) thanks to the penalty and the repair moves.

**Weaknesses**

1. **Large instances:** at 1,000 customers, 60 s is not enough (27.6 %, still improving). Pure-Python move evaluation is the bottleneck.
2. **Size matters:** the gap grows with the number of customers (rank correlation +0.53), because fewer iterations fit in 30 s.
3. **Light tuning:** 9 settings on 5 instances with 2 seeds.

**What made the difference**

- The **tabu list** (a short tenure gives clearly worse results).
- **Accepting overloaded trucks with an adaptive penalty**, plus repair moves.
- **Restarts** after 500 iterations without progress.

---

## Comparison table for the three methods

Each of us fills in one column with the same protocol (20 instances, seeds 0–4, 30 s, same computer).

| Measure | Tabu search | Simulated annealing | Genetic algorithm |
|---|---:|---:|---:|
| Valid runs (out of 100) | 100 | | |
| Median gap | 1.81 % | | |
| Mean gap | 2.05 % | | |
| Worst run | 4.85 % | | |
| Instances with median gap ≤ 7 % | 20 / 20 | | |
| Largest spread over 5 seeds | 2.89 points | | |
| Median gap after 5 s | 3.4 % | | |
| Median gap after 10 s | 2.6 % | | |
| X-n1001-k43 median gap (60 s) | 27.6 % | | |
| Number of parameters tuned | 3 (tenure, restart, neighbors) | | |
| Main strength | reliable, fast to a good answer | | |
| Main weakness | slow on 1,000 customers | | |

*Our tabu numbers come from a different computer than the final comparison will use; we will rerun them on the shared computer.*

---

## Files

| File | Content |
|---|---|
| `solution/solvers/tabu.py` | The solver |
| `notebooks/02-tabu-search.ipynb` | Full analysis, demo and a cell to run your own test |
| `notebooks/data/tabu-*.csv`, `tabu-*.json` | Compact results used by the notebook |
| `solution/experiments/tabu-*.json` | Experiment configurations (tuning, main, scale) |
