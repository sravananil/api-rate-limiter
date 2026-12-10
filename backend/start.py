import os
from pathlib import Path
import subprocess
import sys


def main() -> None:
    metrics_directory = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    if metrics_directory:
        directory = Path(metrics_directory)
        directory.mkdir(parents=True, exist_ok=True)
        for entry in directory.iterdir():
            if entry.is_file() and entry.name.startswith(
                ("counter_", "gauge_", "histogram_", "summary_")
            ):
                entry.unlink()

    subprocess.run(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
            "--workers",
            "2",
            "--no-access-log",
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
