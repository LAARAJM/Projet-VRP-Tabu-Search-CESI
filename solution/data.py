"""Download CVRP data and independently check routes and reference costs."""

from collections import Counter
import hashlib
from http.client import HTTPException
import math
from numbers import Integral
import os
from pathlib import Path
import tempfile
from urllib.parse import urlparse
from urllib.request import urlopen

import numpy as np
import vrplib

ROOT = Path(__file__).resolve().parent


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare_files(specs, base):
    """Fetch selected files only; reuse verified files without network access."""
    cache = (ROOT / "data/cache").resolve()
    entries = {}
    for spec in specs:
        for item in (spec, spec.get("reference")):
            if not item or "download" not in item:
                continue
            target = (base / item["path"]).resolve()
            url, checksum = item["download"]["url"], item["download"]["sha256"].lower()
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("Dataset URLs must use HTTPS without embedded credentials")
            if len(checksum) != 64 or any(c not in "0123456789abcdef" for c in checksum):
                raise ValueError("Each download needs its SHA-256 checksum")
            if target == cache or not target.is_relative_to(cache):
                raise ValueError(f"Downloaded files must be inside {cache}")
            if target in entries and entries[target][1] != checksum:
                raise ValueError(f"Conflicting checksums for {target.name}")
            entries[target] = (url, checksum)
    for target, (url, checksum) in entries.items():
        if target.is_file() and file_hash(target) == checksum:
            continue
        temporary = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as handle:
                temporary = Path(handle.name)
                with urlopen(url, timeout=30) as response:
                    if urlparse(response.geturl()).scheme != "https":
                        raise ValueError("Dataset download redirected away from HTTPS")
                    for chunk in iter(lambda: response.read(1024 * 1024), b""):
                        handle.write(chunk)
            if file_hash(temporary) != checksum:
                raise ValueError(f"Checksum mismatch for {target.name}")
            os.replace(temporary, target)
            print(f"Downloaded {target.name}", flush=True)
        except (OSError, HTTPException) as exc:
            raise ValueError(f"Could not download {target.name}: {exc}") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def load_instance(spec, base):
    """Use explicit fleet/distance rules and normalize the single depot to 0."""
    path = base / spec["path"]
    sections, current = {}, None
    for line in path.read_text(encoding="utf-8").splitlines():
        header = line.strip().rstrip(":").strip().upper()
        if header.endswith("_SECTION"):
            current = header.removesuffix("_SECTION")
            if current not in {"NODE_COORD", "DEMAND", "DEPOT", "EDGE_WEIGHT", "DISPLAY_DATA"} or current in sections:
                raise ValueError(f"Unsupported or repeated section: {header}")
            sections[current] = []
        elif header == "EOF":
            current = None
        elif current and line.strip():
            sections[current].append(line.split()[0])
    data = vrplib.read_instance(path, compute_edge_weights=False)
    allowed = {"name", "comment", "type", "dimension", "capacity", "edge_weight_type",
               "edge_weight_format", "display_data_type", "vehicles", "best_known", "optimal_value",
               "node_coord", "demand", "depot", "edge_weight", "display_data"}
    if set(data) - allowed or str(data.get("type", "CVRP")).upper() != "CVRP":
        raise ValueError("Only static CVRP fields are supported; extra constraints cannot be ignored")
    size = data.get("dimension")
    if isinstance(size, bool) or not isinstance(size, Integral) or size < 2:
        raise ValueError("DIMENSION must include a depot and customers")
    for section in ("NODE_COORD", "DEMAND", "DISPLAY_DATA"):
        if section in sections and list(map(int, sections[section])) != list(range(1, size + 1)):
            raise ValueError(f"{section}_SECTION must use IDs 1..{size} in order")
    depots = np.asarray(data.get("depot", []))
    if depots.shape != (1,) or not 0 <= int(depots[0]) < size:
        raise ValueError("Exactly one valid depot is required")
    depot = int(depots[0])
    demands = np.asarray(data.get("demand", []), dtype=float)
    if demands.shape != (size,) or not np.isfinite(demands).all() or (demands < 0).any() or demands[depot] != 0:
        raise ValueError("Demands must be finite and nonnegative, with depot demand 0")
    capacity, fleet = float(data.get("capacity", 0)), spec.get("vehicle_count")
    if not math.isfinite(capacity) or capacity <= 0 or type(fleet) is not int or fleet < 1:
        raise ValueError("Set positive capacity and an explicit integer vehicle_count")
    coordinates = data.get("node_coord")
    if coordinates is not None:
        coordinates = np.asarray(coordinates, dtype=float)
        if coordinates.shape != (size, 2) or not np.isfinite(coordinates).all():
            raise ValueError("Expected finite two-dimensional coordinates")
    convention, weight_type = spec.get("distance"), str(data.get("edge_weight_type", "")).upper()
    if convention == "explicit" and weight_type == "EXPLICIT":
        costs = np.asarray(data.get("edge_weight", []), dtype=float)
    elif convention in {"euclidean", "nearest_integer", "floor", "ceil"} and weight_type == "EUC_2D" and coordinates is not None:
        costs = np.hypot(coordinates[:, 0, None] - coordinates[None, :, 0],
                         coordinates[:, 1, None] - coordinates[None, :, 1])
        if convention == "nearest_integer":
            costs = np.floor(costs + 0.5)
        elif convention == "floor":
            costs = np.floor(costs)
        elif convention == "ceil":
            costs = np.ceil(costs)
    else:
        raise ValueError("Choose a distance convention compatible with the instance")
    if costs.shape != (size, size) or not np.isfinite(costs).all() or (costs < 0).any() or np.diag(costs).any():
        raise ValueError("Distances must be finite, nonnegative and square, with zero diagonal")
    order = [depot] + [i for i in range(size) if i != depot]
    costs = costs[np.ix_(order, order)].copy()
    costs.setflags(write=False)
    return {"name": spec["id"], "demands": tuple(float(demands[i]) for i in order),
            "capacity": capacity, "vehicle_count": fleet, "costs": costs,
            "original_ids": tuple(i + 1 for i in order),
            "coordinates": tuple(tuple(map(float, coordinates[i])) for i in order) if coordinates is not None else None}


def validate(instance, routes):
    """Recompute full distance and check every delivery and truck constraint."""
    errors, details, visits = [], [], []
    demands, capacity = instance["demands"], instance["capacity"]
    if not isinstance(routes, (list, tuple)):
        return {"valid": False, "total_distance": None, "errors": ["Routes must be a list"],
                "route_details": [], "vehicles_used": 0}
    for index, route in enumerate(routes, 1):
        if not isinstance(route, (list, tuple)) or len(route) < 3:
            errors.append(f"Route {index}: needs a customer and both depot endpoints")
            continue
        if not all(isinstance(i, Integral) and not isinstance(i, (bool, np.bool_)) and 0 <= i < len(demands) for i in route):
            errors.append(f"Route {index}: invalid node ID")
            continue
        if route[0] != 0 or route[-1] != 0 or 0 in route[1:-1]:
            errors.append(f"Route {index}: depot must occur only at both endpoints")
        customers = [int(i) for i in route[1:-1] if i != 0]
        visits.extend(customers)
        load = math.fsum(demands[i] for i in customers)
        if load > capacity + 1e-9:
            errors.append(f"Route {index}: load {load:g} exceeds capacity {capacity:g}")
        distance = math.fsum(float(instance["costs"][a, b]) for a, b in zip(route, route[1:]))
        if not math.isfinite(distance) or distance < 0:
            errors.append(f"Route {index}: invalid distance")
        details.append({"stops": list(map(int, route)), "load": load, "distance": distance})
    counts = Counter(visits)
    missing = [i for i in range(1, len(demands)) if not counts[i]]
    duplicates = [i for i, count in counts.items() if count > 1]
    if missing:
        errors.append(f"Missing customers: {missing}")
    if duplicates:
        errors.append(f"Repeated customers: {duplicates}")
    vehicles = sum(bool(row["stops"][1:-1]) for row in details)
    if vehicles != instance["vehicle_count"]:
        errors.append(f"Uses {vehicles} trucks; exactly {instance['vehicle_count']} are required")
    return {"valid": not errors, "total_distance": math.fsum(row["distance"] for row in details) if not errors else None,
            "errors": errors, "route_details": details, "vehicles_used": vehicles}


def load_reference(instance, spec, base):
    reference = spec.get("reference")
    if not reference:
        return None
    result = {"valid": False, "total_distance": None, "errors": [], "kind": reference.get("kind"),
              "source": reference.get("source") or reference.get("download", {}).get("url")}
    try:
        if reference.get("kind") not in {"best_known", "optimal"} or reference.get("node_ids") not in {"original", "zero_based"}:
            raise ValueError("Declare reference kind and node-ID convention")
        path = base / reference["path"]
        raw = vrplib.read_solution(path)
        published = float(raw["cost"])
        if not math.isfinite(published) or published < 0:
            raise ValueError("Reference cost must be finite and nonnegative")
        mapping = {original: internal for internal, original in enumerate(instance["original_ids"])}
        offset = int(reference["node_ids"] == "zero_based")
        routes = [[0] + [mapping[int(node) + offset] for node in route] + [0] for route in raw["routes"]]
        result.update(validate(instance, routes), routes=routes, published_distance=published, sha256=file_hash(path))
        if result["valid"] and not math.isclose(result["total_distance"], published, rel_tol=1e-9, abs_tol=1e-7):
            result.update(valid=False, total_distance=None)
            result["errors"].append("Reference cost mismatch; check distance rounding and node IDs")
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        result["errors"].append(f"Could not verify reference: {exc}")
    return result
