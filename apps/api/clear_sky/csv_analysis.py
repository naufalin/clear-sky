import asyncio
import csv
import io
import json
import logging
import os
from base64 import b64encode
from contextlib import suppress
from dataclasses import dataclass
from typing import Annotated
from uuid import uuid4

from anyio import CancelScope
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

MAX_CSV_BYTES = 256 * 1024
MAX_PYTHON_OUTPUT = 16 * 1024
CSV_TIMEOUT_SECONDS = 12
CSV_TOOL_NAME = "analyze_csv"
SANDBOX_IMAGE = "python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"
SANDBOX_UNAVAILABLE = (
    "The Python sandbox is unavailable. Start local Docker and install the sandbox image."
)
logger = logging.getLogger("uvicorn.error").getChild("clear_sky.csv")

# PID 1 owns the files and enforces the deadline even if the Docker client disconnects.
BOOTSTRAP = """
import base64
import json
import subprocess
import sys
import time
from pathlib import Path

payload = json.load(sys.stdin.buffer)
if payload["csv"] is not None:
    Path("/tmp/input.csv").write_bytes(payload["csv"].encode("utf-8"))
    Path("/tmp/input.csv").chmod(0o444)
if payload["source"] is not None:
    source_path, source_base64 = payload["source"]
    source = Path(source_path)
    source.write_bytes(base64.b64decode(source_base64))
    source.chmod(0o444)
Path("/tmp/analysis.py").write_text(payload["code"], encoding="utf-8")
Path("/tmp/analysis.py").chmod(0o444)
file_limit = int(sys.argv[2])
deadline = time.monotonic() + float(sys.argv[1])
identity = {"user": 65534, "group": 65534, "extra_groups": []}
try:
    result = subprocess.run(
        [sys.executable, "-I", "-B", "/tmp/analysis.py"], stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL if file_limit else None,
        timeout=float(sys.argv[1]), **identity,
    )
except subprocess.TimeoutExpired:
    sys.exit(124)
if file_limit and result.returncode == 0:
    import os
    import stat

    # Read only the regular file at the assigned output path.
    try:
        fd = os.open(sys.argv[3], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as exported:
            if not stat.S_ISREG(os.fstat(exported.fileno()).st_mode):
                sys.exit(125)
            data = exported.read(file_limit + 1)
    except OSError:
        sys.exit(125)
    renderer = sys.argv[4]
    if renderer and len(data) <= file_limit:
        # Check or render the captured input without reopening the generated path.
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-B", renderer], input=data,
                timeout=max(0.0, deadline - time.monotonic()), **identity,
            )
        except subprocess.TimeoutExpired:
            sys.exit(124)
    else:
        sys.stdout.buffer.write(data)
sys.exit(result.returncode)
"""


class CsvAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=180)]
    content: Annotated[str, Field(min_length=1, max_length=MAX_CSV_BYTES)]

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        if not value.casefold().endswith(".csv") or any(c in "/\\" or ord(c) < 32 for c in value):
            raise ValueError("Select a CSV file.")
        return value

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_CSV_BYTES or "\x00" in value:
            raise ValueError("Use a UTF-8 CSV file up to 256 KiB.")
        try:
            rows = csv.reader(io.StringIO(value.removeprefix("\ufeff"), newline=""), strict=True)
            if not any(column.strip() for column in next(rows, [])):
                raise ValueError("The CSV needs a header row.")
            for _ in rows:
                pass
        except csv.Error:
            raise ValueError("The CSV could not be read.") from None
        return value

    @property
    def size_bytes(self) -> int:
        return len(self.content.encode("utf-8"))


class CsvProgram(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8_000)]

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Python code contains an invalid character.")
        return value


class CsvAnalysisDetails(BaseModel):
    code: str
    result_json: str | None = None


class CsvAnalysisError(Exception):
    pass


class CsvSandboxUnavailable(CsvAnalysisError):
    pass


@dataclass(frozen=True)
class SandboxFile:
    path: str
    label: str
    max_bytes: int
    image: str = SANDBOX_IMAGE
    setup_error: str = SANDBOX_UNAVAILABLE
    python: str = "python"
    renderer: str = ""
    render_errors: dict[int, str] | None = None
    timeout_seconds: int = CSV_TIMEOUT_SECONDS
    memory: str = "128m"
    pids_limit: int = 16
    scratch_size: str = "8m"


def validate_json_result(output: str) -> None:
    def reject_constant(value: str) -> None:
        raise ValueError(f"Invalid JSON number: {value}.")

    # Check the syntax without converting numbers or changing the text sent to the artifact.
    json.loads(output, parse_int=str, parse_float=str, parse_constant=reject_constant)


async def docker_command(
    *args: str,
    env: dict[str, str],
    payload: bytes | None = None,
    output_limit: int = MAX_PYTHON_OUTPUT,
    limit_error: str = "Python output exceeded 16 KiB. Ask for a shorter result.",
) -> tuple[int, bytes]:
    process = await asyncio.create_subprocess_exec(
        "docker",
        *args,
        env=env,
        stdin=asyncio.subprocess.PIPE if payload is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=output_limit + 1,
    )
    assert process.stdout is not None

    async def write_input() -> None:
        assert payload is not None and process.stdin is not None
        try:
            process.stdin.write(payload)
            await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            process.stdin.close()

    writer = asyncio.create_task(write_input()) if payload is not None else None
    try:
        try:
            await process.stdout.readexactly(output_limit + 1)
        except asyncio.IncompleteReadError as eof:
            output = eof.partial
        else:
            raise CsvAnalysisError(limit_error)
        if writer is not None:
            await writer
        return await process.wait(), output
    finally:
        with CancelScope(shield=True):
            if writer is not None and not writer.done():
                writer.cancel()
                with suppress(asyncio.CancelledError):
                    await writer
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
            await process.stdout.read()
            await process.wait()


async def local_docker_socket(env: dict[str, str]) -> str:
    if "DOCKER_HOST" in os.environ and "DOCKER_CONTEXT" not in os.environ:
        host = os.environ["DOCKER_HOST"]
    else:
        args = ["context", "inspect", "--format", '{{ (index .Endpoints "docker").Host }}']
        if context := os.environ.get("DOCKER_CONTEXT"):
            args.insert(2, context)
        status, output = await docker_command(*args, env=env, output_limit=1024)
        if status:
            raise CsvSandboxUnavailable(SANDBOX_UNAVAILABLE)
        host = output.decode("utf-8", errors="replace").strip()
    if not host.startswith("unix:///") or not host[8:].strip():
        raise CsvSandboxUnavailable("The Python sandbox requires a local Docker socket.")
    return host


async def analyze_csv(file: CsvAttachment, program: CsvProgram) -> str:
    output = await run_python_program(file, program)
    result = output.decode("utf-8", errors="replace").strip()
    if not result:
        raise CsvAnalysisError("Python returned no result. Try again.")
    return result


async def run_python_program(
    file: CsvAttachment | None,
    program: CsvProgram,
    *,
    export: SandboxFile | None = None,
    source: tuple[str, bytes] | None = None,
) -> bytes:
    action = f"{export.label} generation" if export else "CSV analysis"
    limit_seconds = export.timeout_seconds if export else CSV_TIMEOUT_SECONDS
    memory = export.memory if export else "128m"
    env = {key: os.environ[key] for key in ("PATH", "HOME", "DOCKER_CONFIG") if key in os.environ}
    name = f"clear-sky-csv-{uuid4().hex}"
    docker: tuple[str, ...] = ()
    created = False
    try:
        async with asyncio.timeout(limit_seconds):
            docker = ("--host", await local_docker_socket(env))
            status, _ = await docker_command(
                *docker,
                "container",
                "create",
                "--interactive",
                "--name",
                name,
                "--pull",
                "never",
                "--network",
                "none",
                "--ipc",
                "none",
                "--read-only",
                "--user",
                "0:0",
                "--cap-drop",
                "ALL",
                "--cap-add",
                "SETUID",
                "--cap-add",
                "SETGID",
                "--cap-add",
                "KILL",
                "--security-opt",
                "no-new-privileges",
                "--pids-limit",
                str(export.pids_limit if export else 16),
                "--memory",
                memory,
                "--memory-swap",
                memory,
                "--cpus",
                "0.5",
                "--log-driver",
                "none",
                "--tmpfs",
                f"/tmp:rw,noexec,nosuid,nodev,size={export.scratch_size if export else '8m'},mode=1777",
                export.image if export else SANDBOX_IMAGE,
                export.python if export else "python",
                "-I",
                "-B",
                "-c",
                BOOTSTRAP,
                str(limit_seconds),
                str(export.max_bytes if export else 0),
                export.path if export else "",
                export.renderer if export else "",
                env=env,
            )
            if status:
                raise CsvSandboxUnavailable(export.setup_error if export else SANDBOX_UNAVAILABLE)
            created = True
            payload = json.dumps(
                {
                    "csv": file.content if file is not None else None,
                    "code": program.code,
                    "source": (source[0], b64encode(source[1]).decode("ascii")) if source else None,
                },
                ensure_ascii=False,
            ).encode("utf-8")
            status, output = await docker_command(
                *docker,
                "container",
                "start",
                "--attach",
                "--interactive",
                name,
                env=env,
                payload=payload,
                output_limit=export.max_bytes if export else MAX_PYTHON_OUTPUT,
                limit_error=(
                    f"The {export.label} exceeds {export.max_bytes // 1024} KiB."
                    if export
                    else "Python output exceeded 16 KiB. Ask for a shorter result."
                ),
            )
            if status == 124:
                raise CsvAnalysisError(f"{action} timed out. Try a simpler request.")
            if status == 125 and export:
                raise CsvAnalysisError(f"Write the output to {export.path}.")
            if export and export.render_errors and status in export.render_errors:
                raise CsvAnalysisError(export.render_errors[status])
            if status:
                raise CsvAnalysisError(
                    f"Python could not complete {action}. Try a simpler request."
                )
            return output
    except TimeoutError:
        raise CsvAnalysisError(f"{action} timed out. Try a simpler request.") from None
    except OSError:
        raise CsvSandboxUnavailable(SANDBOX_UNAVAILABLE) from None
    finally:
        if docker:
            with CancelScope(shield=True):
                try:
                    async with asyncio.timeout(5):
                        status, _ = await docker_command(
                            *docker, "container", "remove", "--force", name, env=env
                        )
                        if status and created:
                            logger.warning("Could not clean up CSV sandbox %s", name)
                except (OSError, TimeoutError):
                    logger.warning("Could not clean up CSV sandbox %s", name)
