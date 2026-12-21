"""Start the four services together locally; Ctrl+C stops only these processes.

Data lives in PostgreSQL. Start the local database first with: docker compose up -d postgres
"""
import argparse
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
# The database started by `docker compose up -d postgres`. Set DATABASE_URL to use another one.
LOCAL_DATABASE = "postgresql://table_route:table_route@127.0.0.1:5432/table_route"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--base-port", type=int, default=5101)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "runtime", help="Folder for the service logs")
    args = parser.parse_args()
    ports = {"restaurant": args.base_port, "order": args.base_port + 1,
             "delivery": args.base_port + 2, "gateway": args.port}
    if len(set(ports.values())) != 4:
        raise SystemExit("Service ports must be distinct.")
    for port in ports.values():
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                raise SystemExit(f"Port {port} is occupied. Stop the existing app or choose different ports.")
    env = os.environ.copy()
    env["SERVICE_TOKEN"] = env.get("SERVICE_TOKEN") or secrets.token_urlsafe(32)
    env["HOST"] = "127.0.0.1"
    env["PYTHONUNBUFFERED"] = "1"
    env.setdefault("DATABASE_URL", LOCAL_DATABASE)
    for service in ("restaurant", "order", "delivery"):
        env[f"{service.upper()}_URL"] = f"http://127.0.0.1:{ports[service]}"
    logs = args.data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    processes, handles = [], []
    try:
        for name, port in ports.items():
            handle = (logs / f"{name}.log").open("a", encoding="utf-8")
            handles.append(handle)
            processes.append(subprocess.Popen(
                [sys.executable, str(ROOT / "service.py"), name, "--port", str(port)],
                cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT))
        deadline = time.monotonic() + 20
        for name, port in ports.items():
            while True:
                if any(process.poll() is not None for process in processes):
                    raise RuntimeError(f"A service exited. Is PostgreSQL running (docker compose up -d postgres)? Inspect {logs}.")
                try:
                    with urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError(f"{name} did not start. Inspect {logs}.")
                time.sleep(0.1)
        print(f"\nTable & Route is ready: http://127.0.0.1:{args.port}", flush=True)
        print("Four independent processes. Three separate PostgreSQL schemas. Ctrl+C to stop.", flush=True)
        print(f"Logs: {logs}", flush=True)
        reported = set()
        while True:
            for name, process in zip(ports, processes):
                if process.poll() is not None and name not in reported:
                    print(f"{name} stopped. Other services remain running. Inspect {logs}.", flush=True)
                    reported.add(name)
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nStopping services...")
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for handle in handles:
            handle.close()


if __name__ == "__main__":
    main()
