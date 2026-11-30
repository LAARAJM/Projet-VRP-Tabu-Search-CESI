"""Tabu search for the CVRP with exactly k trucks.

How it works, in short:

1. Build a first solution with exactly k routes: sort customers by angle around
   the depot ("sweep") and cut the circle into k parts with similar demand.
2. Repeat until the time limit:
   - look at many small changes ("moves") of the current solution;
   - apply the best move that is not tabu, even if it makes the solution worse;
   - make the arcs that this move removed tabu for a few iterations, so the
     search cannot undo the move right away and go round in circles.
3. Return the best valid solution found.

Overloaded trucks are allowed during the search, with a penalty added to the
distance. The penalty weight goes up while solutions stay overloaded and down
while they stay valid. This lets the search cross invalid solutions to reach
better valid ones.

Moves (all keep exactly k nonempty routes):
- relocate: move customer u just before or after customer v;
- swap: exchange customers u and v;
- 2-opt*: cut two routes and exchange their ends;
- 2-opt: reverse a part of one route (only when distances are symmetric).

To stay fast, a move is only tried between a customer and one of its
`neighbors` closest customers (a "granular" neighborhood).
"""

import math
import time

DEFAULTS = {
    "neighbors": 20,          # closest customers tried for each customer
    "tenure_min": 10,         # a removed arc stays tabu for a random number of
    "tenure_max": 25,         # iterations between tenure_min and tenure_max
    "restart_after": 3000,    # iterations without a new best before a restart
    "perturbation": 0.10,     # share of customers moved at random on restart
    "penalty_start": 1.0,     # first penalty weight, times average arc cost / average demand
}

EPS = 1e-9


def solve(instance, *, rng, deadline, params):
    unknown = set(params) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"Unknown tabu solver parameters: {sorted(unknown)}")
    p = {**DEFAULTS, **params}
    if not 1 <= p["tenure_min"] <= p["tenure_max"]:
        raise ValueError("Need 1 <= tenure_min <= tenure_max")

    started = time.perf_counter()
    stop = deadline - 0.03  # leave time to return the result
    demand = list(instance["demands"])
    n = len(demand) - 1
    k = instance["vehicle_count"]
    Q = instance["capacity"]
    if k > n:
        return {"routes": None, "message": "Infeasible: there are more trucks than customers."}
    if max(demand) > Q + EPS:
        return {"routes": None, "message": "Infeasible: a customer's demand exceeds truck capacity."}
    if sum(demand) > k * Q + EPS:
        return {"routes": None, "message": "Infeasible: total demand exceeds the capacity of k trucks."}

    c = [list(map(float, row)) for row in instance["costs"]]
    symmetric = all(c[i][j] == c[j][i] for i in range(n + 1) for j in range(i + 1, n + 1))
    near = _neighbor_lists(c, n, p["neighbors"])

    search = _Search(c, demand, Q, k, near, symmetric, rng, p, started)
    search.load_routes(_sweep_start(instance, demand, k, rng))
    stats = search.run(stop)
    if search.best_routes is None:
        return {"routes": None, "message": "No valid solution found before the time limit.", **stats}
    return {"routes": [[0, *r, 0] for r in search.best_routes], **stats}


def _neighbor_lists(c, n, size):
    size = min(size, n - 1)
    return [[]] + [sorted((v for v in range(1, n + 1) if v != u),
                          key=lambda v: c[u][v] + c[v][u])[:size] for u in range(1, n + 1)]


def _sweep_start(instance, demand, k, rng):
    """Exactly k nonempty routes; similar total demand in each."""
    n = len(demand) - 1
    customers = list(range(1, n + 1))
    coords = instance.get("coordinates")
    if coords:
        x0, y0 = coords[0]
        shift = rng.uniform(0, 2 * math.pi)
        customers.sort(key=lambda i: (math.atan2(coords[i][1] - y0, coords[i][0] - x0) + shift) % (2 * math.pi))
    else:
        rng.shuffle(customers)
    total = sum(demand)
    routes, current, cumulative = [], [], 0.0
    for index, u in enumerate(customers):
        current.append(u)
        cumulative += demand[u]
        left_customers = n - index - 1
        left_routes = k - len(routes) - 1
        if left_routes > 0 and (cumulative >= total * (len(routes) + 1) / k - EPS or left_customers == left_routes):
            routes.append(current)
            current = []
    routes.append(current)
    return routes


class _Search:
    def __init__(self, c, demand, Q, k, near, symmetric, rng, p, started):
        self.c, self.q, self.Q, self.k = c, demand, Q, k
        self.near, self.symmetric, self.rng, self.p = near, symmetric, rng, p
        n = len(demand) - 1
        average_arc = sum(map(sum, c)) / max(1, (n + 1) * n)
        average_demand = sum(demand) / n
        self.alpha_base = average_arc / max(average_demand, EPS)
        self.alpha = p["penalty_start"] * self.alpha_base
        self.best_routes, self.best_cost = None, math.inf
        self.tabu = {}
        self.started = started
        self.trace = []  # [seconds since start, best valid distance] at each new best

    # ---------- solution bookkeeping ----------
    def load_routes(self, routes):
        self.routes = [[0, *r, 0] for r in routes]
        n = len(self.q) - 1
        self.route_of = [0] * (n + 1)
        self.pos = [0] * (n + 1)
        self.load = [0.0] * len(self.routes)
        self.prefix = [None] * len(self.routes)
        self.dist = [0.0] * len(self.routes)
        for r in range(len(self.routes)):
            self._refresh(r)

    def _refresh(self, r):
        route, c, q = self.routes[r], self.c, self.q
        prefix, total, d = [0.0], 0.0, 0.0
        for i in range(1, len(route)):
            node = route[i]
            if node:
                self.route_of[node] = r
                self.pos[node] = i
            total += q[node]
            prefix.append(total)
            d += c[route[i - 1]][node]
        self.prefix[r], self.load[r], self.dist[r] = prefix, total, d

    def excess(self, load):
        return load - self.Q if load > self.Q + EPS else 0.0

    def total_excess(self):
        return sum(self.excess(l) for l in self.load)

    def penalized(self):
        return sum(self.dist) + self.alpha * self.total_excess()

    # ---------- main loop ----------
    def run(self, stop):
        p, rng = self.p, self.rng
        iteration = last_best = 0
        feasible_streak = infeasible_streak = 0
        restarts = 0
        self._record()
        while time.perf_counter() < stop:
            iteration += 1
            move = self._best_move(iteration, stop)
            if move is None and self.tabu:
                self.tabu.clear()  # every move is tabu: forget the list and try again
                move = self._best_move(iteration, stop)
            if move is None:
                break  # no move exists (tiny instance) or time is up
            removed = self._apply(move)
            tenure = lambda: rng.randint(p["tenure_min"], p["tenure_max"])
            for arc in removed:
                self.tabu[arc] = iteration + tenure()
            if self._record():
                last_best = iteration
            # adapt the penalty weight
            if self.total_excess() > EPS:
                infeasible_streak, feasible_streak = infeasible_streak + 1, 0
                if infeasible_streak >= 10:
                    self.alpha = min(self.alpha * 1.5, 1000 * self.alpha_base)
                    infeasible_streak = 0
            else:
                feasible_streak, infeasible_streak = feasible_streak + 1, 0
                if feasible_streak >= 10:
                    self.alpha = max(self.alpha / 1.5, self.alpha_base / 100)
                    feasible_streak = 0
            # diversify: restart near the best solution
            if iteration - last_best >= p["restart_after"] and self.best_routes is not None:
                self.load_routes(self.best_routes)
                self._perturb()
                self.tabu.clear()
                last_best = iteration
                restarts += 1
        return {"iterations": iteration, "restarts": restarts, "trace": self.trace}

    def _record(self):
        if self.total_excess() <= EPS:
            cost = sum(self.dist)
            if cost < self.best_cost - EPS:
                self.best_cost = cost
                self.best_routes = [r[1:-1] for r in self.routes]
                self.trace.append([round(time.perf_counter() - self.started, 3), cost])
                return True
        return False

    def _perturb(self):
        n = len(self.q) - 1
        count = max(1, int(self.p["perturbation"] * n))
        for u in self.rng.sample(range(1, n + 1), count):
            r = self.route_of[u]
            if len(self.routes[r]) <= 3:
                continue  # keep every route nonempty
            self.routes[r].pop(self.pos[u])
            self._refresh(r)
            target = self.rng.randrange(len(self.routes))
            self.routes[target].insert(self.rng.randint(1, len(self.routes[target]) - 1), u)
            self._refresh(target)

    # ---------- neighborhood ----------
    def _is_tabu(self, added, iteration):
        tabu = self.tabu
        for a, b in added:
            if tabu.get((a, b), 0) > iteration or tabu.get((b, a), 0) > iteration:
                return True
        return False

    def _best_move(self, iteration, stop):
        c, q, alpha, Q = self.c, self.q, self.alpha, self.Q
        routes, route_of, pos, load, prefix = self.routes, self.route_of, self.pos, self.load, self.prefix
        excess = self.excess
        current_total = sum(self.dist)
        current_excess = self.total_excess()
        best_delta, best_move = math.inf, None
        best_feasible = self.best_cost

        def consider(delta_dist, new_loads, added, move):
            """new_loads: {route: new load}. Keep the move if it is the best allowed one."""
            nonlocal best_delta, best_move
            delta_excess = sum(excess(l) - excess(load[r]) for r, l in new_loads.items())
            delta = delta_dist + alpha * delta_excess
            if delta >= best_delta - EPS:
                return
            if self._is_tabu(added, iteration):
                # aspiration: allow a tabu move that gives a new best valid solution
                if not (current_excess + delta_excess <= EPS and current_total + delta_dist < best_feasible - EPS):
                    return
            best_delta, best_move = delta, move

        for u in range(1, len(q)):
            if time.perf_counter() >= stop:
                break
            ru = route_of[u]
            A = routes[ru]
            iu = pos[u]
            pu, su = A[iu - 1], A[iu + 1]
            remove_gain = c[pu][su] - c[pu][u] - c[u][su]
            for v in self.near[u]:
                rv = route_of[v]
                B = routes[rv]
                iv = pos[v]
                pv, sv = B[iv - 1], B[iv + 1]
                if ru != rv:
                    if len(A) > 3:
                        # relocate u after v
                        d = remove_gain + c[v][u] + c[u][sv] - c[v][sv]
                        consider(d, {ru: load[ru] - q[u], rv: load[rv] + q[u]},
                                 ((v, u), (u, sv), (pu, su)), ("move", u, rv, iv + 1))
                        # relocate u before v
                        d = remove_gain + c[pv][u] + c[u][v] - c[pv][v]
                        consider(d, {ru: load[ru] - q[u], rv: load[rv] + q[u]},
                                 ((pv, u), (u, v), (pu, su)), ("move", u, rv, iv))
                    # swap u and v
                    d = (c[pu][v] + c[v][su] - c[pu][u] - c[u][su]
                         + c[pv][u] + c[u][sv] - c[pv][v] - c[v][sv])
                    consider(d, {ru: load[ru] - q[u] + q[v], rv: load[rv] - q[v] + q[u]},
                             ((pu, v), (v, su), (pv, u), (u, sv)), ("swap", u, v))
                    # 2-opt*: A = [..u | su..], B = [..pv | v..]  ->  [..u, v..] and [..pv, su..]
                    if not (pv == 0 and su == 0):
                        d = c[u][v] + c[pv][su] - c[u][su] - c[pv][v]
                        head_a, head_b = prefix[ru][iu], prefix[rv][iv - 1]
                        consider(d, {ru: head_a + load[rv] - head_b, rv: head_b + load[ru] - head_a},
                                 ((u, v), (pv, su)), ("cross", ru, iu, rv, iv))
                else:
                    if iu == iv:
                        continue
                    # relocate inside the route
                    if v != su:
                        d = remove_gain + c[pv][u] + c[u][v] - c[pv][v]
                        consider(d, {}, ((pv, u), (u, v), (pu, su)), ("move", u, rv, iv))
                    if v != pu:
                        d = remove_gain + c[v][u] + c[u][sv] - c[v][sv]
                        consider(d, {}, ((v, u), (u, sv), (pu, su)), ("move", u, rv, iv + 1))
                    # 2-opt: [..u, su .. v, sv..] -> [..u, v .. su, sv..]
                    if self.symmetric and iu < iv and v != su:
                        d = c[u][v] + c[su][sv] - c[u][su] - c[v][sv]
                        consider(d, {}, ((u, v), (su, sv)), ("reverse", ru, iu + 1, iv))

        # Repair: a customer of an overloaded truck may go to ANY other truck,
        # not only to its close neighbors. Needed when capacity is tight.
        for ru in range(len(routes)):
            if load[ru] <= Q + EPS or time.perf_counter() >= stop:
                continue
            A = routes[ru]
            for iu in range(1, len(A) - 1):
                u, pu, su = A[iu], A[iu - 1], A[iu + 1]
                remove_gain = c[pu][su] - c[pu][u] - c[u][su]
                for rv in range(len(routes)):
                    if rv == ru:
                        continue
                    B = routes[rv]
                    if len(A) > 3 and load[rv] + q[u] < load[ru] - EPS:
                        # cheapest place for u in truck rv
                        best_i, best_d = 1, math.inf
                        for i in range(1, len(B)):
                            d = c[B[i - 1]][u] + c[u][B[i]] - c[B[i - 1]][B[i]]
                            if d < best_d:
                                best_i, best_d = i, d
                        consider(remove_gain + best_d, {ru: load[ru] - q[u], rv: load[rv] + q[u]},
                                 ((B[best_i - 1], u), (u, B[best_i]), (pu, su)), ("move", u, rv, best_i))
                    for iv in range(1, len(B) - 1):
                        v = B[iv]
                        if q[v] >= q[u] - EPS:
                            continue  # only swaps that lighten the overloaded truck
                        pv, sv = B[iv - 1], B[iv + 1]
                        d = (c[pu][v] + c[v][su] - c[pu][u] - c[u][su]
                             + c[pv][u] + c[u][sv] - c[pv][v] - c[v][sv])
                        consider(d, {ru: load[ru] - q[u] + q[v], rv: load[rv] - q[v] + q[u]},
                                 ((pu, v), (v, su), (pv, u), (u, sv)), ("swap", u, v))
        return best_move

    def _apply(self, move):
        """Apply a move and return the arcs it removed."""
        routes = self.routes
        kind = move[0]
        if kind == "move":
            _, u, rv, index = move
            ru, iu = self.route_of[u], self.pos[u]
            A = routes[ru]
            removed = [(A[iu - 1], u), (u, A[iu + 1])]
            B = routes[rv]
            removed.append((B[index - 1], B[index]) if not (ru == rv and index in (iu, iu + 1)) else (A[iu - 1], A[iu + 1]))
            if ru == rv:
                A.insert(index, u)
                A.pop(iu + 1 if index <= iu else iu)
                self._refresh(ru)
            else:
                A.pop(iu)
                B.insert(index, u)
                self._refresh(ru)
                self._refresh(rv)
            return removed
        if kind == "swap":
            _, u, v = move
            ru, iu, rv, iv = self.route_of[u], self.pos[u], self.route_of[v], self.pos[v]
            A, B = routes[ru], routes[rv]
            removed = [(A[iu - 1], u), (u, A[iu + 1]), (B[iv - 1], v), (v, B[iv + 1])]
            A[iu], B[iv] = v, u
            self._refresh(ru)
            self._refresh(rv)
            return removed
        if kind == "cross":
            _, ru, iu, rv, iv = move
            A, B = routes[ru], routes[rv]
            removed = [(A[iu], A[iu + 1]), (B[iv - 1], B[iv])]
            routes[ru], routes[rv] = A[:iu + 1] + B[iv:], B[:iv] + A[iu + 1:]
            self._refresh(ru)
            self._refresh(rv)
            return removed
        if kind == "reverse":
            _, r, i, j = move
            A = routes[r]
            removed = [(A[i - 1], A[i]), (A[j], A[j + 1])]
            A[i:j + 1] = A[i:j + 1][::-1]
            self._refresh(r)
            return removed
        raise ValueError(kind)
