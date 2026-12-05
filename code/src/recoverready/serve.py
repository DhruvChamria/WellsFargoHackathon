"""Run the submission UI and its loopback-only API in one container."""

import os
import signal
import subprocess
import sys
import time


def main():
    stopping = False

    def stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    children = []
    try:
        children.append(subprocess.Popen([
            sys.executable, "-m", "uvicorn", "recoverready.app:create_app",
            "--factory", "--host", "127.0.0.1", "--port", "8081",
        ]))
        children.append(subprocess.Popen(
            ["node", "server.js"], cwd="/app/field-report",
            env={**os.environ, "HOSTNAME": "0.0.0.0", "PORT": "8080", "NEXT_TELEMETRY_DISABLED": "1",
                 "RECOVERREADY_API_UPSTREAM": "http://127.0.0.1:8081"},
        ))
        while not stopping:
            for child in children:
                if child.poll() is not None:
                    return child.returncode or 1
            time.sleep(0.2)
        return 0
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        deadline = time.monotonic() + 5
        for child in children:
            try:
                child.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    sys.exit(main())
