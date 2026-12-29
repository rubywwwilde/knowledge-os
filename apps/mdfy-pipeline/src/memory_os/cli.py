"""Start the standalone loopback door."""

import argparse
import errno
import fcntl
import json
import logging
import os
import signal
import sys
import threading
from pathlib import Path
from uuid import uuid7

from .door import CONTRACT, Door, DoorHooks, parse_fault
from .door_http import DoorServer
from .door_store import DATABASE_NAME, SCHEMA_VERSION, DoorStore
from . import model_config, model_versions
from .model_roles import ModelConfigRefused, ModelError, ModelRoles

logger = logging.getLogger(__name__)


ABORTED_STATUS = 4
MIGRATION_FAILED_STATUS = 5
INVALID_MODEL_CONFIG_STATUS = 6   # a refusal of `serve` for its model configuration (SPEC-064); `config check` uses 2


class StartupRefused(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default errors may echo arbitrary request arguments.
        raise StartupRefused(2, "usage")


def _port(value: str) -> int:
    if value.isascii() and value.isdecimal() and len(value.lstrip("0")) <= 5:
        port = int(value.lstrip("0") or "0")
        if port <= 65535:
            return port
    raise argparse.ArgumentTypeError("invalid port")


def _token() -> str:
    token = os.environ.get("MEMORY_OS_DOOR_TOKEN", "")
    if not 32 <= len(token) <= 256 or not all("!" <= char <= "~" for char in token):
        raise StartupRefused(2, "invalid_token")
    return token


def _instance_lock(instance: Path) -> int:
    try:
        descriptor = os.open(instance, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        raise StartupRefused(2, "invalid_instance") from None
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        os.close(descriptor)
        occupied = error.errno in (errno.EACCES, errno.EAGAIN)
        raise StartupRefused(3 if occupied else 1, "instance_in_use" if occupied else "lock_failed") from None
    return descriptor


def _watch_host(stop) -> None:
    """With `MEMORY_OS_EXIT_WITH_HOST=1`, end the service when its stdin closes, as the host's death closes it.

    The host keeps a pipe on this stdin, never writes to it and never closes it while it lives; the end of that pipe ends the
    service like SIGTERM, but is not a request: the start in hand stays counted. Without the variable nothing is read, so a run from a terminal is not affected.
    """
    if os.environ.get("MEMORY_OS_EXIT_WITH_HOST") != "1":
        return

    def wait() -> None:
        # The descriptor, not `sys.stdin.buffer`: a read of the buffered stream holds its lock while it blocks, and at any
        # exit while the host's pipe is open (a SIGTERM, a refusal, an abort of the worker) the close of stdin at
        # interpreter shutdown cannot take that lock, so Python aborts with status 134 (T-153).
        try:
            descriptor = sys.stdin.fileno()
            while os.read(descriptor, 4096):
                pass
        except (OSError, ValueError, AttributeError):
            pass
        logger.info("[IMP:9][serve][HOST_GONE]")
        stop(None, None)

    threading.Thread(target=wait, name="host-watch", daemon=True).start()


def serve(instance: Path, port: int, operation: str, *, hooks: DoorHooks | None = None) -> int:
    """Serve until a signal or an abort of the worker; the return value is the process status.

    0 after a requested stop, 4 after the worker aborted (`WORK_ABORTED`), a status no refusal uses.
    """
    token = _token()
    try:
        roles = ModelRoles.from_env()
    except ModelConfigRefused as error:
        model_config.log_refused(error.reasons, operation, "serve")
        raise StartupRefused(INVALID_MODEL_CONFIG_STATUS, "invalid_model_config") from None
    except ModelError as error:
        raise StartupRefused(INVALID_MODEL_CONFIG_STATUS, str(error)) from None
    try:
        fault = parse_fault()
    except ValueError:
        raise StartupRefused(2, "invalid_fault_config") from None
    logging.getLogger("memory_os.reader").setLevel(logging.DEBUG)
    instance = instance.resolve()
    lock = _instance_lock(instance)
    stop_requested = False
    logger.info("[IMP:9][serve][INSTANCE_LOCKED] operation=%s", operation)
    previous_signals = {}

    asked = False
    asked_event = threading.Event()

    def request_stop(_signal, _frame):
        # A signal can interrupt the main thread at any time, including while it owns a lock. Only SIGINT and SIGTERM are a request:
        # the host sends SIGTERM to the worker's group before its own end closes the pipe, so an orderly stop is always asked first.
        nonlocal stop_requested, asked
        stop_requested = True
        asked = True
        asked_event.set()

    def host_gone(_signal, _frame):
        # The host's death closes the pipe without a signal. The service ends, but the start in hand stays counted: a unit that
        # brings the host down must not be given back for ever (SPEC-324, Amendment 1, rule 7).
        nonlocal stop_requested
        stop_requested = True

    def stopping() -> bool:
        return stop_requested

    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous_signals[signum] = signal.signal(signum, request_stop)
        _watch_host(host_gone)
        if not (instance / DATABASE_NAME).is_file() and any(instance.iterdir()):
            raise StartupRefused(2, "invalid_instance")
        try:
            labels = model_versions.record(roles.effective, instance)
            logger.info("[IMP:9][serve][MODEL_VERSIONS_RECORDED] operation=%s roles=%s reported=%s", operation, len(labels),
                        sum(1 for v in labels.values() if v["version"]))
        except OSError:
            logger.warning("[IMP:9][serve][MODEL_VERSIONS_RECORDED] operation=%s roles=0 reported=0 reason=write_failed", operation)
        door = Door(instance, hooks, roles=roles, fault=fault)
        logger.info("[IMP:8][serve][WORKER_CREATED] operation=%s worker_operation=%s",
                    operation, door.service_operation)
        try:
            server = DoorServer(port, token, door, stopping)
        except OSError:
            raise StartupRefused(1, "bind_failed") from None
        with server:
            door.start()
            try:
                logger.info("[IMP:9][serve][LISTENING] operation=%s address=loopback port=%s",
                            operation, server.server_port)
                print(json.dumps({"ready": True, "url": f"http://127.0.0.1:{server.server_port}",
                                  "pid": os.getpid(), "contract": CONTRACT}), flush=True)
                while not stopping() and not door.aborted:
                    server.handle_request()
                if not door.aborted and asked:
                    # Recorded before the drain, so that a kill after the grace cannot turn it into an attempt.
                    door.request_stop()
            finally:
                stop_requested = True
                logger.info("[IMP:8][serve][STOPPING] operation=%s", operation)
                closed = threading.Event()
                if not asked and not door.aborted:
                    # The pipe closed first and a SIGTERM may still come during the drain: that order is a request too (C1). A thread
                    # records it, never the signal handler, which may have interrupted the owner of a lock.
                    def late() -> None:
                        if asked_event.wait() and not closed.is_set():
                            try:
                                door.request_stop()
                            except Exception:   # noqa: BLE001  the store may be closed already: the drain was over
                                pass
                    threading.Thread(target=late, name="late-stop", daemon=True).start()
                door.stop()
                server.drain()
                door.close()
                closed.set()
    finally:
        for signum, handler in previous_signals.items():
            signal.signal(signum, handler)
        os.close(lock)
    return ABORTED_STATUS if door.aborted else 0


def migrate(instance: Path, operation: str) -> int:
    """Bring the instance's store to `SCHEMA_VERSION` and return: 0 when it is current (also when nothing was to do),
    5 when the migration failed (`MIGRATION_FAILED`); an instance in use is refused with status 3 like `serve`.

    The host runs it before `serve`, under a limit of its own, so that a long migration stays outside the ready window.
    """
    instance = instance.resolve()
    text_only = model_config.TEXT_POLICY in os.environ
    if text_only:
        effective = model_config.load(os.environ, keys="defer")
        if effective.errors or os.environ.get("KOS_MODELS_CONFIG") != str(instance / "models.toml"):
            raise StartupRefused(INVALID_MODEL_CONFIG_STATUS, "invalid_model_config")
    lock = _instance_lock(instance)
    try:
        allowed = {"models.toml"} if text_only else set()
        if not (instance / DATABASE_NAME).is_file() and {entry.name for entry in instance.iterdir()} != allowed:
            raise StartupRefused(2, "invalid_instance")
        try:
            store = DoorStore(instance, operation)
        except Exception:
            # The store has logged `MIGRATION_FAILED` with its reason and error class.
            return MIGRATION_FAILED_STATUS
        try:
            if not store.migrated:
                logger.info("[IMP:9][migrate][MIGRATION_NOT_NEEDED] operation=%s version=%s", operation, SCHEMA_VERSION)
        finally:
            store.close()
    finally:
        os.close(lock)
    return 0


def config_check(arguments, operation: str) -> int:
    """Say which model does each job and what leaves this Mac, exactly as `serve` would load it; sends nothing.

    Exit 0 when valid, 2 when not. A key that is not there is no fault of the file: the answer says where it is waited for and by
    which jobs. The words or the JSON go to standard output, the log to standard error.
    """
    environment = dict(os.environ)
    mode = "defer" if arguments.defer_env_keys else "check"
    effective = model_config.load(environment, config_path=arguments.config, keys=mode)
    answer = model_config.report(effective, environ=environment)
    if effective.errors:
        model_config.log_refused(effective.errors, operation, "config")
    else:
        model_config.log_loaded(effective, operation, "config")
        model_config.log_waiting(effective, operation, "config")
    if arguments.json:
        print(json.dumps(answer, ensure_ascii=False, sort_keys=False))
    else:
        print("\n".join(model_config.render_words(effective, answer)))
    return 0 if effective.valid else 2


def main(argv: list[str] | None = None, *, hooks: DoorHooks | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    operation = str(uuid7())
    logger.info("[IMP:8][main][STARTED] operation=%s", operation)
    parser = ArgumentParser(prog="memory-os")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("serve", help="Serve a local pipeline instance")
    command.add_argument("--instance", required=True, type=Path)
    command.add_argument("--port", type=_port, default=0)
    migration = commands.add_parser("migrate", help="Bring a local instance's store to the current schema")
    migration.add_argument("--instance", required=True, type=Path)
    configuration = commands.add_parser("config", help="Inspect the models configuration")
    config_commands = configuration.add_subparsers(dest="config_command", required=True)
    check = config_commands.add_parser("check", help="Say which model does each job and what leaves this Mac")
    check.add_argument("--config", type=str, default=None)
    check.add_argument("--json", action="store_true")
    check.add_argument("--defer-env-keys", action="store_true")
    try:
        arguments = parser.parse_args(argv)
        if arguments.command == "config":
            return config_check(arguments, operation)
        if arguments.command == "migrate":
            status = migrate(arguments.instance, operation)
            if status == 0:
                return 0
            logger.error("[IMP:10][main][STOPPED] operation=%s status=%s reason=migration_failed", operation, status)
            return status
        status = serve(arguments.instance, arguments.port, operation, hooks=hooks)
    except StartupRefused as refusal:
        logger.error("[IMP:10][main][START_REFUSED] operation=%s reason=%s error_class=%s status=%s",
                     operation, refusal.code, type(refusal).__name__, refusal.status)
        return refusal.status
    except Exception as error:
        logger.error("[IMP:10][main][SERVICE_FAILED] operation=%s reason=unexpected error_class=%s",
                     operation, type(error).__name__)
        return 1
    if status != 0:
        logger.error("[IMP:10][main][STOPPED] operation=%s status=%s reason=work_aborted", operation, status)
        return status
    logger.info("[IMP:9][main][STOPPED] operation=%s status=0", operation)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
