"""Put customers into the first truck with enough space, in input order."""

import time


def solve(instance, *, rng, deadline, params):
    """The shared interface accepts rng, but this solver is deterministic."""
    if params:
        raise ValueError(f"Unknown simple solver parameters: {sorted(params)}")

    customer_count = len(instance["demands"]) - 1
    truck_count = instance["vehicle_count"]
    if truck_count > customer_count:
        return {"routes": None, "message": "Infeasible: there are more trucks than customers."}

    routes, loads = [], []
    capacity = instance["capacity"]
    for customer in range(1, len(instance["demands"])):
        if time.perf_counter() >= deadline:
            return {"routes": None, "message": "No solution found before the time limit."}
        demand = instance["demands"][customer]
        if demand > capacity + 1e-9:
            return {"routes": None, "message": "Infeasible: a customer's demand exceeds truck capacity."}

        placed = False
        for truck, load in enumerate(loads):
            if time.perf_counter() >= deadline:
                return {"routes": None, "message": "No solution found before the time limit."}
            if load + demand <= capacity + 1e-9:
                routes[truck].insert(-1, customer)  # Keep the return to depot last.
                loads[truck] += demand
                placed = True
                break
        if not placed:
            if len(routes) >= truck_count:
                return {"routes": None, "message": "No solution found in input order with the available trucks."}
            routes.append([0, customer, 0])
            loads.append(demand)

    # Use every truck by splitting routes with more than one customer.
    while len(routes) < truck_count:
        if time.perf_counter() >= deadline:
            return {"routes": None, "message": "No solution found before the time limit."}
        for route in routes:
            if len(route) > 3:
                customer = route.pop(-2)
                routes.append([0, customer, 0])
                break

    return {"routes": routes}
