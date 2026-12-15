"""Manage two manually started DoubleCheck loopback services on macOS."""

import asyncio
import fcntl
import http.client
import json
import os
import socket
import sqlite3
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

HOME = Path.home()
INSTALL = Path(__file__).resolve().parent
RUN = INSTALL / "run"
TIMEOUT = 8
PILOT_LISTING = (
    "https://www.abt.com/"
    "Dyson-Combi-360-Glass-HEPA-Carbon-Air-Purifier-Filter-96543201/p/164479.html"
)
PILOT_SOURCE = "https://www.dyson.co.uk/support/journey/spare-details.965432-01"
PILOT_MODEL = "HP09"


@dataclass(frozen=True)
class Service:
    mode: str
    port: int
    route: str
    project: Path
    module: str


SERVICES = (
    Service("v1", 8000, "/check", HOME / "Desktop/DoubleCheck", "app"),
    Service("v2", 8001, "/v2/check", INSTALL.parent / "v2-smoke/repo", "link_app"),
)


def private_directory(path: Path) -> None:
    path.mkdir(mode=0o700, exist_ok=True)
    metadata = path.lstat()
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or metadata.st_mode & 0o077
    ):
        raise PermissionError("DoubleCheck needs an owner-only runtime directory.")


def socket_path(service: Service) -> Path:
    return RUN / (service.mode + ".sock")


def control_reply(service: Service, command: bytes, timeout: float) -> bytes:
    path = socket_path(service)
    try:
        metadata = path.lstat()
        if not stat.S_ISSOCK(metadata.st_mode) or metadata.st_uid != os.getuid():
            return b""
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(timeout)
            client.connect(str(path))
            client.sendall(command)
            with client.makefile("rb") as response:
                return response.readline(81).strip()
    except OSError:
        return b""


def control(service: Service, command: bytes = b"status\n") -> int | None:
    try:
        prefix, identifier = control_reply(service, command, 0.5).split(b" ")
        if prefix == b"doublecheck-" + service.mode.encode() and identifier.isdigit():
            return int(identifier)
    except (OSError, ValueError):
        pass
    return None


def port_open(service: Service) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", service.port), timeout=0.25):
            return True
    except OSError:
        return False


def rejects_missing_token(service: Service) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", service.port, timeout=1)
    try:
        connection.request(
            "POST", service.route, "{}", {"Content-Type": "application/json"}
        )
        response = connection.getresponse()
        return response.status == 401
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def report(service: Service) -> bool:
    pid = control(service)
    if pid and rejects_missing_token(service):
        print(
            f"{service.mode}: running on 127.0.0.1:{service.port}, PID {pid}, auth required"
        )
        return True
    if port_open(service) or pid:
        print(
            f"{service.mode}: port {service.port} occupied without a verified managed backend"
        )
    else:
        print(f"{service.mode}: stopped")
    return False


def start(service: Service) -> bool:
    if control(service) or port_open(service):
        return report(service)
    interpreter = service.project / ".venv/bin/python"
    if not os.access(interpreter, os.X_OK):
        print(f"{service.mode}: existing project interpreter is unavailable")
        return False
    try:
        result = subprocess.run(
            [str(INSTALL / "keychain-helper"), "launch", service.mode],
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            check=False,
            timeout=45,
            env={"PATH": "/usr/bin:/bin", "HOME": str(HOME)},
        )
        if result.returncode:
            return False
    except subprocess.TimeoutExpired:
        print(f"{service.mode}: Keychain approval timed out. Retry from Mac Terminal.")
        return False
    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        if control(service):
            return report(service)
        time.sleep(0.1)
    print(f"{service.mode}: worker startup failed before it became ready")
    return False


def stop(service: Service) -> bool:
    if not control(service, b"stop\n"):
        if port_open(service):
            print(f"{service.mode}: left the unmanaged listener alone")
            return False
        print(f"{service.mode}: already stopped")
        return True
    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        if not control(service) and not port_open(service):
            print(f"{service.mode}: stopped")
            return True
        time.sleep(0.1)
    print(f"{service.mode}: graceful shutdown requested, still waiting")
    return False


def restart_v2(service: Service) -> bool:
    return stop(service) and start(service)


def smoke_v2(service: Service) -> bool:
    reply = control_reply(service, b"smoke-v2\n", timeout=12)
    if reply == b"200 fits":
        print(f"v2: HTTP 200 fits, evidence {PILOT_MODEL}, source {PILOT_SOURCE}")
        return True
    messages = {
        b"already-run": "the pilot was already requested during this worker run",
        b"cached": "an existing cache entry prevented a fresh lookup",
        b"configuration": "the one-search Tavily pilot policy could not be verified",
        b"200 cannot_verify": "HTTP 200 cannot_verify, no matching manufacturer evidence",
        b"200 needs_variant": "HTTP 200 needs_variant, product identity remains ambiguous",
        b"200 unexpected": "HTTP 200 returned different evidence than the pilot requires",
        b"401": "HTTP 401, the worker token was rejected",
        b"422": "HTTP 422, the pilot input was rejected",
        b"503": "HTTP 503, the provider or public evidence was unavailable",
        b"unavailable": "the local endpoint did not complete the pilot",
    }
    code = reply.decode("ascii", "replace").removeprefix("503 ")
    diagnostic = TAVILY_DIAGNOSTICS.get(code)
    print(
        "v2: "
        + (
            f"HTTP 503, {diagnostic}"
            if diagnostic
            else messages.get(
                reply, "a managed worker with the updated pilot is required"
            )
        )
    )
    return False


TAVILY_DIAGNOSTICS = {
    "tavily_free_eligible": "the API key is accepted and free credits are available",
    "tavily_credentials_rejected": "Tavily rejected the credential or access",
    "tavily_free_plan_unverified": "the free plan with pay-as-you-go off could not be verified",
    "tavily_quota_exhausted": "the free account or key allowance is exhausted",
    "tavily_quota_or_billing": "Tavily rejected the request for quota or billing",
    "tavily_local_budget_exhausted": "this worker has used its local search allowance",
    "tavily_rate_limited": "Tavily rate-limited the request",
    "tavily_provider_unavailable": "the Tavily API was unavailable",
    "tavily_response_unverified": "the Tavily response could not be verified",
    "retailer_fetch_unavailable": "the approved retailer page could not be fetched",
    "manufacturer_fetch_unavailable": "the approved manufacturer page could not be fetched",
}


def usage_v2(service: Service) -> bool:
    reply = control_reply(service, b"usage-v2\n", timeout=6).decode("ascii", "replace")
    print(
        "v2 usage: "
        + TAVILY_DIAGNOSTICS.get(reply, "an updated managed v2 worker is required")
    )
    return reply == "tavily_free_eligible"


def pilot_check(service: Service, token: str) -> bytes:
    # Only the v2 worker enters this function. Reuse the API's service instance
    # to check its actual policy and skip cached data without altering the cache.
    # The owner's pilot can be on either side of the package layout migration.
    link_app = import_module("link_app")
    tavily = import_module("tavily_discovery")

    policy_path = os.getenv("DOUBLECHECK_TAVILY_POLICY")
    cache_path = os.getenv("DOUBLECHECK_RESEARCH_CACHE")
    if not policy_path or not cache_path or os.getenv("DOUBLECHECK_SOURCE_MANIFEST"):
        return b"configuration"
    try:
        policy = tavily.read_policy(Path(policy_path))
        if policy.max_searches != 1:
            return b"configuration"
        research = link_app.configured_service(None, cache_path, policy_path)
        if research.cache and research.cache.get(PILOT_LISTING) is not None:
            return b"cached"
    except (OSError, ValueError, sqlite3.Error):
        return b"configuration"

    connection = http.client.HTTPConnection("127.0.0.1", service.port, timeout=10)
    try:
        connection.request(
            "POST",
            service.route,
            json.dumps({"listing_url": PILOT_LISTING, "device_model": PILOT_MODEL}),
            {"Content-Type": "application/json", "Authorization": "Bearer " + token},
        )
        response = connection.getresponse()
        if response.status == 503:
            # Surface only an enumerated server diagnostic, never arbitrary response text.
            error = json.loads(response.read(512))
            code = error.get("detail") if isinstance(error, dict) else None
            if isinstance(code, str) and code in TAVILY_DIAGNOSTICS:
                return ("503 " + code).encode()
            return b"503"
        if response.status != 200:
            return str(response.status).encode()
        raw = response.read(8193)
        if len(raw) > 8192:
            return b"200 unexpected"
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return b"200 unexpected"
        evidence = payload.get("evidence")
        if (
            payload.get("verdict") == "fits"
            and isinstance(evidence, dict)
            and evidence.get("quote") == PILOT_MODEL
            and evidence.get("source_url") == PILOT_SOURCE
        ):
            return b"200 fits"
        if payload.get("verdict") == "cannot_verify":
            return b"200 cannot_verify"
        if payload.get("state") == "needs_variant":
            return b"200 needs_variant"
        return b"200 unexpected"
    except (OSError, http.client.HTTPException, ValueError):
        return b"unavailable"
    finally:
        connection.close()


def valid_runtime_inputs(mode: str, payload: bytes) -> tuple[str, str]:
    data = json.loads(payload)
    if not isinstance(data, dict) or set(data) != {"app_token", "provider_key"}:
        raise ValueError
    token, provider = data["app_token"], data["provider_key"]
    prefix = "sk-or-" if mode == "v1" else "tvly-"
    if (
        not isinstance(token, str)
        or not isinstance(provider, str)
        or not 32 <= len(token) <= 128
        or not 12 <= len(provider) <= 512
        or not provider.startswith(prefix)
        or token == provider
        or any(
            not (character.isascii() and (character.isalnum() or character in "-_"))
            for character in token + provider
        )
    ):
        raise ValueError
    return token, provider


async def serve(service: Service, token: str) -> None:
    import uvicorn

    configuration = uvicorn.Config(
        service.module + ":app",
        host="127.0.0.1",
        port=service.port,
        access_log=False,
        proxy_headers=False,
        log_config=None,
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(configuration)
    pilot_requested = False

    async def handle(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        nonlocal pilot_requested
        try:
            command = await asyncio.wait_for(reader.readline(), timeout=0.5)
            if command == b"smoke-v2\n" and service.mode == "v2":
                if pilot_requested:
                    result = b"already-run"
                else:
                    pilot_requested = True
                    result = await asyncio.to_thread(pilot_check, service, token)
                writer.write(result + b"\n")
                await writer.drain()
            if command == b"usage-v2\n" and service.mode == "v2":
                tavily = import_module("tavily_discovery")
                category = await asyncio.to_thread(
                    tavily.check_tavily_usage, os.environ.get("TAVILY_API_KEY", "")
                )
                writer.write(category.encode() + b"\n")
                await writer.drain()
            if command in {b"status\n", b"stop\n"}:
                writer.write(f"doublecheck-{service.mode} {os.getpid()}\n".encode())
                await writer.drain()
                if command == b"stop\n":
                    server.should_exit = True
        except (OSError, ValueError, TimeoutError):
            pass
        finally:
            writer.close()

    backend = asyncio.create_task(server.serve())
    deadline = time.monotonic() + TIMEOUT - 1
    command_server = None
    path = socket_path(service)
    try:
        while not server.started and not backend.done() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        if not server.started:
            server.should_exit = True
            await asyncio.wait_for(backend, 1)
            return
        command_server = await asyncio.start_unix_server(handle, path=path, limit=80)
        async with command_server:
            await backend
    finally:
        if command_server is not None:
            path.unlink(missing_ok=True)


def worker(service: Service) -> None:
    os.umask(0o077)
    private_directory(RUN)
    with sys.stdin.buffer as pipe:
        payload = pipe.read(4097)
    token, provider = valid_runtime_inputs(service.mode, payload)
    del payload
    os.environ["DOUBLECHECK_APP_TOKEN"] = token
    os.environ["DOUBLECHECK_REQUIRE_TOKEN"] = "1"
    if service.mode == "v1":
        os.environ["DOUBLECHECK_API_KEY"] = provider
        os.environ["DOUBLECHECK_BASE_URL"] = "https://openrouter.ai/api/v1"
        os.environ["DOUBLECHECK_MODEL"] = "openai/gpt-5.4-nano"
    else:
        config = service.project.parent / "config"
        os.environ["TAVILY_API_KEY"] = provider
        os.environ["DOUBLECHECK_TAVILY_FREE_PLAN"] = "1"
        os.environ["DOUBLECHECK_TAVILY_POLICY"] = str(
            config / "abt-dyson-discovery.json"
        )
        os.environ["DOUBLECHECK_RESEARCH_CACHE"] = str(config / "abt-dyson.sqlite3")
    del provider
    os.chdir(service.project)
    sys.path.insert(0, str(service.project))
    if control(service) or port_open(service):
        return
    path = socket_path(service)
    if path.exists() and stat.S_ISSOCK(path.lstat().st_mode):
        path.unlink()
    asyncio.run(serve(service, token))


def main(args: list[str]) -> int:
    os.umask(0o077)
    if args == ["enroll"]:
        completed = subprocess.run(
            [str(INSTALL / "keychain-helper"), "enroll"],
            check=False,
            env={"PATH": "/usr/bin:/bin", "HOME": str(HOME)},
        )
        return completed.returncode
    if len(args) == 2 and args[0] == "worker":
        matches = [service for service in SERVICES if service.mode == args[1]]
        if len(matches) != 1:
            return 2
        worker(matches[0])
        return 0
    actions = {
        "start": start,
        "status": report,
        "stop": stop,
        "restart-v2": restart_v2,
        "smoke-v2": smoke_v2,
        "usage-v2": usage_v2,
    }
    if len(args) != 1 or args[0] not in actions:
        print(
            "Usage: doublecheck {enroll|start|status|stop|restart-v2|smoke-v2|usage-v2}",
            file=sys.stderr,
        )
        return 2
    private_directory(RUN)
    lock_fd = os.open(
        RUN / "manager.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(lock_fd, "r") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        targets = (
            SERVICES[1:]
            if args[0] in {"restart-v2", "smoke-v2", "usage-v2"}
            else SERVICES
        )
        results = [actions[args[0]](service) for service in targets]
    return 0 if all(results) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (OSError, ValueError):
        print("DoubleCheck could not complete the local operation.", file=sys.stderr)
        raise SystemExit(1) from None
