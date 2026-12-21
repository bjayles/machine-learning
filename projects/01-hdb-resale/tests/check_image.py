"""Build the demo's image around a tiny model, start it, and check that it answers.

    uv run python tests/check_image.py          needs Docker, running

It works in a temporary folder, so the real model and data are left alone. CI runs it on
every PR that touches the project. It is not a pytest test: it needs Docker and takes
about a minute.
"""

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

from factories import renew_lease, write_tiny_project

PROJECT = Path(__file__).parent.parent
IMAGE = "resale-flat-check:ci"

# What the image needs, in dvc.yaml's order. No `log`: MLflow stays out of the image
STAGES = [
    "clean",
    "backtest-baseline",
    "backtest-model",
    "evaluate",
    "price-range",
    "places",
    "train",
]

# A flat of the tiny market, where such flats all sell for S$250,000
FLAT = {
    "block": "406",
    "street": "Bedok St 1",
    "flat_type": "2 ROOM",
    "flat_model": "Improved",
    "floor": 11,
    "floor_area_sqm": 44,
    "asking_price": 400_000,
}


def docker(*command: str) -> str:
    """Run a docker command, stop if it fails, and return what it printed."""
    return subprocess.run(
        ["docker", *command], check=True, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def wait_until_ready(client: httpx.Client, seconds: int = 60) -> None:
    """Ask for the page until the server is up."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            client.get("/").raise_for_status()
        except httpx.TransportError:
            time.sleep(1)
        else:
            return
    raise TimeoutError(f"The server didn't start within {seconds} s")


def check_answers(address: str) -> None:
    """The page loads, and a flat gets the expected estimate and verdict."""
    with httpx.Client(base_url=address, timeout=30) as client:
        wait_until_ready(client)
        assert "Resale Flat Check" in client.get("/").text
        reply = client.post("/estimate", json=FLAT)
        assert reply.status_code == 200, reply.text
        assert reply.json()["estimate"] == 250_000, reply.text
        assert reply.json()["verdict"] == "high", reply.text


def main() -> None:
    """Prepare the folder, build, run as Lambda would (read-only), check, clean up."""
    with tempfile.TemporaryDirectory() as temporary:
        # The project's code and settings, with a tiny model in place of the real one
        folder = Path(temporary) / "project"
        write_tiny_project(folder)
        for stage in STAGES:
            subprocess.run(["hdb-resale", stage], cwd=folder, check=True)
        renew_lease(folder)
        for name in [
            "Dockerfile",
            ".dockerignore",
            "pyproject.toml",
            "uv.lock",
            "README.md",
        ]:
            shutil.copy(PROJECT / name, folder)
        shutil.copytree(PROJECT / "src", folder / "src")

        docker("build", "--tag", IMAGE, os.fspath(folder))

    # Port 0: any free port on this machine
    container = docker(
        "run", "--detach", "--read-only", "-p", "127.0.0.1:0:8000", IMAGE
    )
    try:
        port = docker("port", container, "8000").rsplit(":", 1)[1]
        check_answers(f"http://127.0.0.1:{port}")
        assert docker("exec", container, "id", "-un") == "nobody"
    except BaseException:
        subprocess.run(["docker", "logs", container], check=False)
        raise
    finally:
        docker("rm", "--force", container)
    print("The image builds, starts and answers.")


if __name__ == "__main__":
    main()
