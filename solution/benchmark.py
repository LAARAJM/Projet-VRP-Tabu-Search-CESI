"""Run configured solvers, verify their routes, and save the results."""

import csv
import hashlib
from importlib import import_module, metadata
import json
import math
import multiprocessing
import os
from pathlib import Path
import platform
import random
import tempfile
import time

import numpy as np

from .data import file_hash, load_instance, load_reference, prepare_files, validate
from .display import show_results


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def save_json(path, value):
    """Publish a complete file without overwriting a finished run."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(value, handle, indent=2, allow_nan=False)
        os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def worker(connection, instance, experiment, seed, seconds):
    try:
        module, function = experiment["solver"].split(":")
        if not module.startswith("solution.solvers."):
            raise ValueError("Put each solver in solution/solvers/ so its code is recorded")
        solve = getattr(import_module(module), function)
        connection.send({"ready": True})
        rng = random.Random(seed)
        started = time.perf_counter()
        result = solve(instance, rng=rng, deadline=started + seconds, params=experiment.get("params", {}))
        elapsed = time.perf_counter() - started
        if not isinstance(result, dict) or "routes" not in result:
            raise TypeError("A solver must return a dict containing routes")
        json.dumps(result, allow_nan=False)
        connection.send({"result": result, "solve_seconds": elapsed})
    except Exception as exc:
        connection.send({"status": "error", "message": f"{type(exc).__name__}: {exc}"})
    finally:
        connection.close()


def run_solver(instance, experiment, seed, seconds):
    """Enforce a hard stop; check returned routes outside the solve timer."""
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    process = context.Process(target=worker, args=(child, instance, experiment, seed, seconds))
    process.start()
    child.close()
    try:
        if not parent.poll(30):
            return {"status": "error", "message": "Solver did not start"}
        event = parent.recv()
        if event.get("ready"):
            if not parent.poll(seconds + 0.25):
                return {"status": "timeout", "message": "Solver did not return within its time budget"}
            event = parent.recv()
        if "result" not in event:
            return event
        result, elapsed = event["result"], event["solve_seconds"]
        routes = result["routes"]
        check = validate(instance, routes) if routes is not None else None
        if routes is None:
            status = "no_feasible_solution_found"
        elif check["valid"]:
            status = "feasible"
        else:
            status = "invalid"
        if elapsed > seconds + min(0.05, 0.05 * seconds):
            status = "over_budget"
        # Keep any extra statistics the solver returns (iterations, convergence trace, ...).
        details = {key: value for key, value in result.items() if key not in ("routes", "message")}
        return {"status": status, "routes": routes, "validation": check,
                "total_distance": check["total_distance"] if status == "feasible" else None,
                "solve_seconds": elapsed, "message": result.get("message", ""), "details": details}
    except EOFError:
        return {"status": "error", "message": "Solver stopped without returning a result"}
    finally:
        parent.close()
        process.join(timeout=0.1)
        if process.is_alive():
            process.terminate()
            process.join(timeout=2)
        if process.is_alive():
            process.kill()
            process.join()


def run(config_path, output, *, color=None, target=7.0):
    config_path = config_path.resolve()
    config = json.loads(config_path.read_text())
    manifest = (config_path.parent / config["instances"]).resolve()
    available = json.loads(manifest.read_text())["instances"]
    by_id = {spec["id"]: spec for spec in available}
    if len(by_id) != len(available):
        raise ValueError("Use a different ID for each dataset in the instance manifest")
    specs = [by_id[name] for name in config["instance_ids"]]
    seconds = config["budget"]["seconds"]
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("budget.seconds must be finite and positive")
    for values, label in ((config["seeds"], "seeds"), (config["instance_ids"], "instance IDs"),
                          ([experiment["id"] for experiment in config["experiments"]], "experiment IDs")):
        if not values or len(set(values)) != len(values):
            raise ValueError(f"Choose distinct, nonempty {label}")
    if any(type(seed) is not int for seed in config["seeds"]):
        raise ValueError("Seeds must be integers")
    prepare_files(specs, manifest.parent)
    inputs = [{"spec": spec, "instance_sha256": file_hash(manifest.parent / spec["path"]),
               "reference_sha256": file_hash(manifest.parent / spec["reference"]["path"])
               if spec.get("reference") and (manifest.parent / spec["reference"]["path"]).is_file() else None}
              for spec in specs]
    source = {str(path.relative_to(Path(__file__).parent)): file_hash(path)
              for path in sorted(Path(__file__).parent.rglob("*.py"))}
    campaign = {"config": config, "inputs": inputs, "source": source,
                "versions": {"python": platform.python_version(), "numpy": np.__version__,
                             "vrplib": metadata.version("vrplib"), "platform": platform.platform()}}
    campaign_id = fingerprint(campaign)
    folder = output / f"{config_path.stem}-{campaign_id[:12]}"
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "campaign.json").exists():
        save_json(folder / "campaign.json", campaign)
    records = []
    for spec in specs:
        print(f"Running {spec['id']} ...", flush=True)
        try:
            instance = load_instance(spec, manifest.parent)
            reference = load_reference(instance, spec, manifest.parent)
            loading_error = None
        except (ValueError, OSError, KeyError, TypeError) as exc:
            loading_error, reference = str(exc), None
        for experiment in config["experiments"]:
            for seed in config["seeds"]:
                run_id = fingerprint([campaign_id, spec["id"], experiment["id"], seed])
                path = folder / f"{run_id}.json"
                if path.exists():
                    record = json.loads(path.read_text())
                else:
                    result = ({"status": "error", "message": loading_error} if loading_error is not None
                              else run_solver(instance, experiment, seed, seconds))
                    record = {"instance_id": spec["id"], "experiment_id": experiment["id"],
                              "seed": seed, "reference": reference, **result}
                    save_json(path, record)
                records.append(record)
    fields = ["dataset", "experiment", "seed", "status", "distance", "reference_distance",
              "gap_percent", "checks_passed", "solve_seconds"]
    with (folder / "runs.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for record in records:
            distance = record.get("total_distance")
            ref = record.get("reference") or {}
            reference_cost = ref.get("total_distance") if ref.get("valid") else None
            gap = 100 * (distance - reference_cost) / reference_cost if distance is not None and reference_cost else None
            writer.writerow({
                "dataset": record["instance_id"],
                "experiment": record["experiment_id"],
                "seed": record["seed"],
                "status": record["status"],
                "distance": distance,
                "reference_distance": reference_cost,
                "gap_percent": gap,
                "checks_passed": (record.get("validation") or {}).get("valid"),
                "solve_seconds": record.get("solve_seconds"),
            })
    print("\n" + show_results(records, color=color, target=target))
    return folder
