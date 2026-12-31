"""Start the external test MCP server as a subprocess on 127.0.0.1 and manage its files."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass
class ExternalServer:
    port: int
    process: subprocess.Popen[bytes]
    state_file: Path
    calls_log: Path

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"

    @property
    def authority(self) -> str:
        return f"127.0.0.1:{self.port}"

    def set_variant(self, variant: str) -> None:
        self.state_file.write_text(variant)

    def calls(self) -> list[dict[str, str]]:
        if not self.calls_log.exists():
            return []
        return [json.loads(line) for line in self.calls_log.read_text().splitlines() if line]

    def alive(self) -> bool:
        return self.process.poll() is None


def _wait_for_port(port: int, process: subprocess.Popen[bytes], timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("external MCP test server exited during startup")
        with socket.socket() as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise RuntimeError("external MCP test server did not start")


@contextmanager
def external_server(
    tmp_path: Path,
    *,
    mode: str = "stateful",
    require_header: str | None = None,
    redirect_to: str | None = None,
) -> Iterator[ExternalServer]:
    port = free_port()
    state_file = tmp_path / f"state-{port}.txt"
    calls_log = tmp_path / f"calls-{port}.jsonl"
    command = [
        sys.executable,
        "-m",
        "tests.mcp_support.external_server",
        "--port",
        str(port),
        "--state-file",
        str(state_file),
        "--calls-log",
        str(calls_log),
        "--mode",
        mode,
    ]
    if require_header:
        command += ["--require-header", require_header]
    if redirect_to:
        command += ["--redirect-to", redirect_to]
    process = subprocess.Popen(  # noqa: S603 - fixed argv, test helper
        command, cwd=API_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        _wait_for_port(port, process)
        yield ExternalServer(port, process, state_file, calls_log)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
