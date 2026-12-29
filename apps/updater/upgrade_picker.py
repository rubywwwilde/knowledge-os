"""Bind a local first upgrade to what the operator saw, including interrupted attempts."""
from __future__ import annotations

import os
import plistlib
import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import care
import discovery
import legacy_upgrade as bridge
import store_copy
import updater
from legacy_upgrade import require

PROTECTED = ("KWIZ_PROFILE", "KWIZ_CONVERSION", "KWIZ_READBACK", "KWIZ_UPDATER_STATE",
             "KWIZ_RELEASE_COMMIT", "KWIZ_RELEASE_MANIFEST_DIGEST", "MEMORY_OS_PAUSE_FILE")
STATUS = {"running": "работает", "inactive": "остановлена", "unconfirmed": "не подтверждена"}
REASONS = {
    "already_managed": "уже под управлением Update",
    "already_managed_or_protected": "защищённая или управляемая установка",
    "unsupported_source": "версия не поддерживается",
    "unsupported_pilot_patch": "нет двух исправлений пилота",
    "inactive": "запустите старую службу",
    "unconfirmed": "не удалось проверить службу",
    "port_in_use": "порт занят другой программой",
    "launcher_waits": "новая версия ждёт, причину назовёт её страница",
    "invalid_launch": "неподходящие параметры запуска",
    "target_busy": "для этой библиотеки нужна отдельная новая папка программы",
    "ambiguous_identity": "повторяется имя службы или порт",
    "target_changed": "запустите команду из той же версии и папки программы",
    "selection_changed": "установка изменилась во время выбора",
    "invalid_choice": "недопустимый выбор",
    "busy": "обновление уже выполняется",
    "launch_agents_unreadable": "нет доступа к ~/Library/LaunchAgents",
    "unknown_journal": "не удалось проверить журнал обновления",
    "plist_changed": "изменились параметры службы",
    "saved_plist_changed": "не удалось проверить сохранённые параметры",
    "prepared_plist_changed": "изменились подготовленные параметры запуска",
    "source_changes": "в старой программе обнаружены местные изменения",
    "invalid_local_models_policy": "проверьте настройки локальных моделей",
    "unrecognized_model_policy": "проверьте настройки моделей в старой установке",
    "history_missing": "недоступна история библиотеки",
    "insufficient_space": "недостаточно места на диске",
    "migration_runtime_missing": "в новой папке не установлены все зависимости",
    "web_build_missing": "в новой папке отсутствует сборка веб-приложения",
    "node_or_dependencies_incompatible": "проверьте Node и зависимости в новой папке",
    "service_unreachable": "служба не ответила на проверку",
    "service_unhealthy": "служба не прошла проверку",
    "service_preparing": "новая версия ещё готовит библиотеку",
    "active_store_mismatch": "путь к выбранной библиотеке или её история не прошли проверку",
    "incomplete_backup": "не удалось подтвердить полноту резервной копии",
    "store_in_use": "другая программа использует файлы библиотеки",
    "store_changed": "файлы библиотеки изменились во время обновления",
    "service_mismatch": "служба отличается от сохранённых параметров запуска",
    "source_changed": "исходная версия изменилась",
    "git_missing": "на этом Mac не работает Git: выполните в Терминале xcode-select --install и дождитесь конца установки. "
                   "Если инструменты уже установлены, выполните git --version и передайте ответ тому, кто вам помогает",
    "git_checkout_required": "проверьте установку Git и папку программы",
    "uv_missing": "установите uv и проверьте путь к нему",
    "dialog_failed": "не удалось открыть окно выбора или подтверждения в macOS",
}


@dataclass(frozen=True)
class Choice:
    path: Path
    label: str
    port: int
    revision: str | None
    status: str
    issue: str | None
    phase: str
    attempt: str
    target: str
    binding: tuple

    @property
    def release(self):
        short = self.revision[:7] if self.revision else "версия неизвестна"
        if short == bridge.NOVEMBER[:7]:
            return f"Ноябрь {short}"
        if short == bridge.PILOT[:7]:
            return f"Пилот {short}"
        return short

    @property
    def title(self):
        return f"{self.release} · {self.port} · {self.label} · {STATUS[self.status]}"

    def row(self):
        if self.issue:
            return f"{self.title} — {REASONS.get(self.issue, REASONS['invalid_launch'])}"
        if self.attempt:
            return f"Продолжить {self.attempt[:8]} · {self.title}"
        return self.title


def _identity(path):
    # A directory's contents can change while its server is running.
    info = path.stat()
    return info.st_dev, info.st_ino


def _same_checkout(path):
    return path == bridge.APP or (path.exists() and path.samefile(bridge.APP))


def _journals():
    root = bridge.upgrade_root()
    require(root.resolve() == root, "unknown_journal")
    found = {}
    if root.exists():
        for home in root.iterdir():
            if not re.fullmatch("[0-9a-f]{64}", home.name):
                continue
            require(not home.is_symlink() and home.is_dir() and home.stat().st_uid == os.getuid()
                    and not home.stat().st_mode & 0o077, "unknown_journal")
            path = home / "bridge.json"
            if os.path.lexists(path):
                raw, tag = discovery._snapshot(path, owned=True)
                record = bridge.journal_record(raw, home)
                found[Path(record["plist"])] = record, (tag, bridge.digest(raw))
    return found


def _verify_commit(ctx, raw):
    """Check the durable decision before allowing the launcher to touch a committed generation."""
    info = ctx["record"]["info"]
    expected = {role: str(ctx["generation"] / role) for role in store_copy.ROLES}
    folder = Path(info["backup"])
    require(info["roots"] == expected and info["release"] == ctx["release"]
            and folder.resolve(strict=True) == folder and folder.parent == ctx["run"] / "legacy"
            and all(Path(root).resolve(strict=True) == Path(root) for root in expected.values()),
            "unknown_journal")
    config = bridge.read_plist(raw)
    args = config["ProgramArguments"]
    require(config["Label"] == ctx["label"] and config["WorkingDirectory"] == str(bridge.APP)
            and args[1:] == [str(ctx["state"] / "launcher.py"), "--state", str(ctx["state"]), "--",
                            ctx["old"]["ProgramArguments"][0], "apps/server/src/main.ts"]
            and config["EnvironmentVariables"].get("PORT") == str(ctx["port"])
            and all(config["EnvironmentVariables"].get(key) == expected[role]
                    for key, role in (("DATA_DIR", "data"), ("BLOB_DIR", "blob"), ("GRAPH_DATA_DIR", "graph"))),
            "prepared_plist_changed")
    manifest = bridge.legacy_launch._manifest(ctx, info)
    installed = store_copy.Context(ctx["state"], bridge.APP)
    require(discovery._read(ctx["state"] / "adoption.json") == manifest
            and installed.ready and installed.roots == expected
            and installed.pointer["install"] == installed.install
            and installed.setup["plist"] == str(ctx["plist"])
            and not store_copy.missing_store_files(installed.install, expected)
            and not store_copy.missing_active_histories(ctx["state"], installed.pointer), "active_store_mismatch")
    try:
        receipt = store_copy.read_copy(folder, info["digest"])
    except store_copy.CopyError:
        raise RuntimeError("incomplete_backup") from None
    require(receipt["install"] == ctx["id"] and receipt["release"] == ctx["release"]
            and receipt["roots"] == ctx["roots"] and store_copy.copy_complete(receipt)
            and receipt["history_heads"]["-"] == info["counts"]["history_head"], "incomplete_backup")


def _resume(path, snapshot, record, target, locked):
    home = bridge.operation_home(path)
    require(record["clone"] == str(bridge.APP) and record["target"] == target, "target_changed")
    ctx = dict(home=home, target=target, release=record["source"])
    bridge.attempt(ctx, record)
    original, tag = discovery._snapshot(ctx["run"] / "original.plist", owned=True)
    require(bridge.digest(original) == record["original"], "saved_plist_changed")
    old = bridge.read_plist(original)
    ctx.update(bridge.selection(path, old, home))
    idle = plistlib.dumps(bridge.idle(ctx["label"]))
    observed = snapshot[0]
    if record["phase"] in ("committed", "done"):
        prepared, prepared_tag = discovery._snapshot(ctx["run"] / "prepared.plist", owned=True)
        require(bridge.digest(prepared) == record["proposal"], "prepared_plist_changed")
        require(observed == prepared or (record["phase"] == "committed" and observed == idle), "plist_changed")
        if locked:
            _verify_commit(ctx, prepared)
        tag = (tag, prepared_tag)
    else:
        require(observed == original or (record["phase"] == "preparing" and observed == idle), "plist_changed")
    return ctx, tag, observed == idle


def _idle_status(ctx):
    # After a kill the plist may be inert while launchd still owns the original server.
    job = discovery._run("/bin/launchctl", "print", f"{bridge.DOMAIN}/{ctx['label']}")
    if job.returncode:
        require(job.returncode == 113 or "Could not find service" in job.stderr, "service_query_failed")
        return "inactive", None
    out = job.stdout
    require(bridge.absolute(bridge.field(out, "path")) == ctx["plist"], "service_mismatch")
    if bridge.field(out, "program") == "/usr/bin/false":
        bridge.matches(out, bridge.idle(ctx["label"]))
        return "inactive", bridge.field(out, "pid")
    require(ctx["record"]["phase"] == "preparing", "service_mismatch")
    bridge.matches(out, ctx["old"])
    pid = bridge.field(out, "pid")
    if pid:
        bridge.verify_running(ctx, out)
    return ("running" if pid else "inactive"), pid


def _ordinary(row, path, raw):
    if row["launchForm"] != "direct":
        return "already_managed", ()
    if row["revision"] not in (bridge.NOVEMBER, bridge.PILOT):
        return "unsupported_source", ()
    if row["revision"] == bridge.PILOT and row["pilotPatch"] is not True:
        return "unsupported_pilot_patch", ()
    if row["status"] != "running":
        return row["status"], ()
    config = bridge.read_plist(raw)
    if any(key in config["EnvironmentVariables"] for key in PROTECTED):
        return "already_managed_or_protected", ()
    ctx = bridge.selection(path, config, bridge.operation_home(path))
    require(str(ctx["source"]) == row["checkout"], "service_mismatch")
    if any((Path(root) / marker).exists() for root in ctx["roots"].values()
           for marker in (*bridge.legacy_store._PROTECTED, store_copy.STORE_FILE)):
        return "already_managed_or_protected", ()
    return None, _binding(ctx)


def _binding(ctx):
    # Switching a directory behind the same path must invalidate the observation, too.
    paths = [ctx["source"], ctx["source"] / discovery.ENTRY, *map(Path, ctx["roots"].values()),
             Path(ctx["roots"]["data"]) / "sync.sqlite"]
    return tuple((str(p), _identity(p) if p.exists() else None) for p in paths)


def choices(operation, *, explicit=None, locked=False, verified=None):
    definitions = {}
    external = explicit is not None and explicit.parent != Path.home().resolve() / "Library/LaunchAgents"
    inventory = discovery.inventory(definitions=definitions, allow_absent=external)
    discovery.log(operation, "PICKER_INVENTORY", discovery=inventory["operationId"],
                  skipped=inventory["skippedErrors"], locked=locked)
    rows = {Path(row["plist"]): row for row in inventory["installations"]}
    journals = _journals()
    target = bridge.revision(bridge.APP)
    destination = _identity(bridge.APP)
    # Keep explicit automation for installations outside the default discovery folder.
    if explicit is not None and explicit not in definitions:
        definitions[explicit] = discovery._snapshot(explicit, owned=True)
        config = bridge.read_plist(definitions[explicit][0])
        row = discovery._recognize(config)
        if row:
            row["plist"] = str(explicit)
            row["status"], row["reason"] = discovery._status(row, config)
            rows[explicit] = row
    occupied = {path for path, row in rows.items() if _same_checkout(Path(row["checkout"]))}
    identities = {path: (row["label"], row["port"]) for path, row in rows.items()}
    pending = {}
    for path, (record, _) in journals.items():
        if path not in rows and record["phase"] in ("preparing", "committed"):
            saved = bridge.operation_home(path) / record["id"] / "original.plist"
            raw, _ = discovery._snapshot(saved, owned=True)
            require(bridge.digest(raw) == record["original"], "saved_plist_changed")
            old = bridge.read_plist(raw)
            identities[path] = (old["Label"], int(old["EnvironmentVariables"].get("PORT", "8100")))
        if _same_checkout(Path(record["clone"])) and not bridge.released(record, target):
            occupied.add(path)
            if record["phase"] != "done" or path == explicit:
                require(path in definitions, "plist_changed")
                rows.setdefault(path, None)
                pending[path] = journals[path]
    result = {}
    for path, row in rows.items():
        raw, tag = definitions[path]
        binding = (tag, bridge.digest(raw), destination)
        phase, attempt = "", ""
        if path in pending:
            record, receipt = pending[path]
            phase, attempt = record["phase"], record["id"]
            ctx, original_tag, inert = _resume(path, definitions[path], record, target, locked and path == explicit)
            if verified is not None and locked and path == explicit and phase == "done":
                verified.update(ctx)
            label, port, revision = ctx["label"], ctx["port"], record["source"]
            if inert:
                status, pid = _idle_status(ctx)
            else:
                require(row and row["label"] == label and row["port"] == port, "service_mismatch")
                status, pid = row["status"], row["pid"]
            # A committed launcher that lives, with nobody on its port yet, may still be preparing the library: `check` waits for it again.
            preparing = phase == "committed" and not inert and pid and row["reason"] == "listener_unconfirmed"
            issue = "unconfirmed" if status == "unconfirmed" and not preparing else None
            if issue and phase == "committed" and not inert:        # one process has the port: not the launcher's, or the launcher itself
                issue = {"server_child_mismatch": "port_in_use", "launcher_waits": "launcher_waits"}.get(row["reason"], issue)
            if phase == "returned" and status != "running":
                issue = status
            binding += (receipt, original_tag, pid, _binding(ctx))
        else:
            label, port, revision, status = (row[k] for k in ("label", "port", "revision", "status"))
            try:
                issue, source = _ordinary(row, path, raw)
                binding += (source,)
            except (OSError, RuntimeError, ValueError):
                issue = "invalid_launch"
            if not issue and path in journals:
                record, receipt = journals[path]
                binding += (receipt,)
                if not bridge.released(record, target):
                    issue = "target_changed"
        if row:
            binding += (row["checkout"], row["revision"], row["pilotPatch"], row["pid"], row["listenerPid"])
        if not issue and occupied - {path}:
            issue = "target_busy"
        if not issue and any(other != path and (other_port == port or other_label == label)
                             for other, (other_label, other_port) in identities.items()):
            issue = "ambiguous_identity"
        result[path] = Choice(path, label, port, revision, status, issue, phase, attempt, target, binding)
    return result


def admit(ctx, path, expected):
    """Called with both locks held, from the explicit command and from a confirmed picker."""
    operation = ctx["operation_id"]
    choice = choices(operation, explicit=path, locked=True).get(path)
    require(choice is not None, "selection_changed" if expected else "unsupported_source")
    if expected is not None:
        require(choice == expected, "selection_changed")
    require(not choice.issue, choice.issue)
    require(expected is None or choice.phase != "done", "already_managed")

    def recheck(*, restored=False):
        nonlocal choice
        fresh = choices(operation, explicit=path, locked=True).get(path)
        if restored:
            # restore() just restarted the old writer and durably marked it returned.
            require(fresh and not fresh.issue and fresh.phase == "returned" and fresh.attempt == choice.attempt
                    and fresh.label == choice.label and fresh.port == choice.port and fresh.target == choice.target,
                    "selection_changed")
            choice = fresh
        else:
            require(choice == fresh, "selection_changed")
        require(bridge.identify(ctx["source"]) == ctx["release"], "source_changed")
        bridge.verify_running(ctx, bridge.loaded(ctx))

    ctx.update(admitted=choice, recheck=recheck)
    if ctx.get("on_confirm"):
        # The standalone downloader saves its retry address under both bridge locks,
        # after the choice has been rechecked and before any service can be stopped.
        ctx["on_confirm"](choice)
    discovery.log(operation, "UPGRADE_ADMITTED", port=choice.port, service=choice.label,
                  source=choice.revision, target=choice.target, attempt=choice.attempt or "new")


def _confirmation(choice):
    action = ("Служба временно остановится. Программа проверит резервную копию "
              "и переключит службу на новую копию библиотеки.")
    if choice.attempt:
        action = f"Продолжить обновление {choice.attempt[:8]}. " + (
            "Переключение уже подтверждено. Программа завершит запуск новой копии и проверит её. "
            "Резервная копия прежней библиотеки сохранена." if choice.phase == "committed" else
            "Программа может сначала запустить прежнюю службу. " + action)
    return (f"{choice.release} · {choice.label}\nhttp://127.0.0.1:{choice.port}\n\n"
            f"Новая версия {choice.target[:12]}\n{bridge.APP}\n\n"
            f"{action}\n\n"
            "Ставьте Knowledge OS только на Mac, которым пользуетесь вы один. Пароля у программы нет: любой, кто войдёт в этот Mac под любой "
            "учётной записью, сможет прочитать и изменить всю библиотеку.\n\n"
            "Адрес останется прежним.\n\n"
            "Дождитесь окончания синхронизации. Закройте вкладки приложения и клиенты MCP. "
            "Не меняйте файлы в подключённых папках до завершения обновления.")


def _progress(event):
    messages = {
        "SOURCE_RESTORED": "Прежняя служба снова работает. Проверяем готовность к обновлению…",
        "UPGRADE_PLANNED": "Останавливаем выбранную службу…",
        "LEGACY_COPY_STARTED": "Сохраняем библиотеку и проверяем оригиналы…",
        "LEGACY_COPY_VERIFIED": "Резервная копия проверена. Готовим новую библиотеку…",
        "LEGACY_STORE_VERIFIED": "Библиотека проверена. Настраиваем запуск…",
        "ACTIVATION_COMMITTED": "Переключаем службу на новую библиотеку…",
        "SERVICE_STARTED": "Проверяем службу и библиотеку по прежнему адресу…",
        "SERVICE_START_PENDING": "Новая версия ещё готовит библиотеку. При длинной истории это занимает несколько минут…",
    }
    if event in messages:
        print(messages[event], flush=True)


def lost_files(losses, limit=None):
    """The files whose originals kept the backup from being complete, as the person knows them. With a `limit`, for a window, the first of them."""
    def line(loss):
        name, place = (store_copy.on_one_line(loss[key] or "") for key in ("name", "place"))
        state = {"missing": "пропал", "damaged": "повреждён"}[loss["state"]]
        if not name:
            return f"{state}: файл, имени которого нет в истории ({loss['original']})"
        return (f"{state}: {'более ранняя версия файла ' if loss['earlier'] else ''}«{name}», {place or 'загружен в программе'}"
                f"{', в корзине' if loss['trashed'] else ''}")
    lines = [line(loss) for loss in losses[:limit]]
    if len(losses) > len(lines):
        lines.append(f"и ещё {len(losses) - len(lines)}: все названы в окне Терминала")
    return "Программа хранит свою копию каждого файла, а этих копий на месте нет или они изменились:\n\n" + "\n".join(lines)


def failure_text(reason, command, ctx=None, limit=None):
    """What went wrong and what to do. Only a backup that was not complete, after which the former service runs again, is put right on that
    service. Both former builds put the bytes of every upload into the store and record another file: they ask nothing (`BlobStore.put` there)."""
    losses = (ctx or {}).get("losses")
    if losses and reason == "incomplete_backup" and ctx["record"].get("phase") == "returned":
        return (f"Не удалось подтвердить полноту резервной копии (incomplete_backup). {lost_files(losses, limit)}\n\n"
                f"Прежняя служба снова работает, её библиотека не изменилась. Откройте http://127.0.0.1:{ctx['port']} и загрузите каждый названный файл ещё раз "
                "кнопкой «Upload file». Если названа более ранняя версия, загрузите именно её. Вопросов не будет: содержимое вернётся на место, а в списке появится "
                "ещё один файл с тем же содержимым. Его можно убрать в корзину. Файлы с одинаковым содержимым возвращает одна загрузка.\n\n"
                f"Затем снова откройте этот же {command}. Если файла больше нигде нет, обратитесь за помощью: без него обновление не пройдёт.")
    description = REASONS.get(reason, "не удалось подтвердить готовность программы или библиотеки")
    action = (f"Проверьте указанную причину и снова откройте этот же {command}. "
              "Сохраните обе библиотеки и папку обновления. Не запускайте старую версию вручную.")
    if reason == "target_busy" and command == "Upgrade.command":
        action = "Подготовьте отдельную постоянную копию новой программы и откройте Upgrade.command в ней."
    elif reason == "service_preparing":
        action = (f"При длинной истории это занимает много времени и продолжается само. Подождите и откройте этот же {command} ещё раз. "
                  "Сохраните обе библиотеки и папку обновления. Не запускайте старую версию вручную.")
    elif reason == "dialog_failed":
        action = f"Запустите {command} из Finder в своей учётной записи на Mac."
    return f"{description[0].upper() + description[1:]} ({reason}).\n\n{action}" + (f"\n\n{lost_files(losses, limit)}" if losses else "")


def _notify(operation, title, message, printed=None):
    import picker_ui

    print(f"{title}\n{printed or message}", flush=True)
    try:
        picker_ui.notify(title, message)
    except (RuntimeError, OSError):
        discovery.log(operation, "PICKER_FAILED", reason="dialog_failed", stage="result")


def _failed(operation, reason, command="Upgrade.command", ctx=None):
    discovery.log(operation, "PICKER_FAILED", reason=reason)
    _notify(operation, "Обновление не завершено", failure_text(reason, command, ctx, store_copy.SHOWN), failure_text(reason, command, ctx))
    return 1


@contextmanager
def _graph_context(operation, selected, record, previous=None):
    # The original upgrade selection describes the old writer. Bind the dialog to
    # its verified successor, then compare both the receipt and the live service
    # on return. Never hold the installation locks while waiting for the user.
    path = selected.path
    with bridge.upgrade_locks(path) as locks:
        ctx = {}
        live = choices(operation, explicit=path, locked=True, verified=ctx).get(path)
        require(live and not live.issue and live.status == "running" and live.phase == "done"
                and live.label == selected.label and live.port == selected.port
                and live.attempt == record["id"] and live.target == record["target"] == selected.target
                and ctx.get("record") == record, "graph_target_changed")
        roots = record["info"]["roots"]
        identity = (live, tuple(_identity(Path(roots[role])) for role in store_copy.ROLES),
                    _identity(Path(roots["data"]) / "sync.sqlite"), _identity(Path(roots["graph"]) / "graph.sqlite"))
        require(previous is None or previous == identity, "graph_target_changed")
        ctx.update(operation_id=operation, graph_locks=locks, lock_fd=locks[0])
        yield ctx, identity


_GRAPH_HELP = {
    "existing": "Граф уже есть. Его настройки сохранены.",
    "graph_existing": "Обнаружен существующий граф. Его настройки сохранены.",
    "incomplete_backup": "Для настройки графа нужна проверенная копия текущей библиотеки. Обратитесь за помощью с резервным копированием.",
    "graph_busy": "Библиотека занята. Дождитесь завершения другой операции.",
    "graph_target_changed": "Не удалось подтвердить выбранную службу и библиотеку. Проверьте адрес и обратитесь за помощью.",
    "owner_invalid": "Проверьте имя и варианты написания.",
    "dialog_failed": "Окно настройки графа не открылось или ответ не удалось прочитать.",
    "mention_conflict": "Уже есть отдельное описание типов или изменён путь к нему. Попросите проверить настройки графа.",
    "graph_scheduled": "Включена обработка по расписанию. Попросите проверить настройки перед созданием графа.",
    "assertion_conflict": "В библиотеке есть тип Assertion, нужный истории графа. Сохраните свой тип и обратитесь за помощью.",
    "graph_unavailable": "Не удалось проверить готовность графа. Обратитесь за помощью.",
}
_GRAPH_RECOVERY = ("Возможна незавершённая настройка или прежний граф. Сохраните библиотеку и резервные копии. "
                   "Попросите проверить библиотеку и граф вместе до повторной настройки или восстановления.")


def _first_graph(operation, selected, record):
    import picker_ui

    def log(event, **fields):
        discovery.log(operation, event, attempt=record["id"], **fields)

    reason = "graph_unavailable"
    stage = "inspect"
    try:
        import graph_setup

        with _graph_context(operation, selected, record) as (ctx, identity):
            status = graph_setup.eligibility(ctx)
        if status == "fresh":
            stage = "dialog"
            log("GRAPH_SETUP_OFFERED", port=selected.port)
            forms = picker_ui.graph_owner(selected.label, f"http://127.0.0.1:{selected.port}")
            if forms is None:
                reason = "deferred"
            else:
                stage = "confirm"
                log("GRAPH_SETUP_ACCEPTED")
                with _graph_context(operation, selected, record, identity) as (ctx, _):
                    stage = "write"
                    print("Проверяем резервную копию и настраиваем граф…", flush=True)
                    graph_setup.setup(ctx, *forms)
                log("GRAPH_SETUP_RESULT", outcome="done")
                return ("Граф настроен. Обработка документов не запускалась. Когда модель будет настроена, "
                        "нажмите «Update graph» в библиотеке. Обработка может быть платной.")
        elif status == "existing":
            reason = "existing"
        else:
            reason = ctx.get("graph_reason", "graph_unavailable")
    except Exception as error:
        # Never let a post-commit error undo an upgrade, print identity inputs
        # or turn a possibly acknowledged write into an automatic retry.
        if stage == "dialog":
            reason = "dialog_failed"
        elif str(error) == "busy":
            reason = "graph_busy"
        elif str(error) in _GRAPH_HELP:
            reason = str(error)
        else:
            reason = "setup_incomplete" if stage == "write" else "graph_target_changed"
    log("GRAPH_SETUP_RESULT", outcome="skipped" if reason in ("existing", "deferred") else "blocked",
        reason=reason, stage=stage)
    if reason == "existing":
        return _GRAPH_HELP[reason]
    if reason == "deferred":
        text = "Настройка графа отложена."
    else:
        text = "Настройка графа не завершена. " + _GRAPH_HELP.get(reason, _GRAPH_RECOVERY)
    if reason in ("deferred", "owner_invalid", "graph_busy", "dialog_failed"):
        text += ("\nПока библиотека не изменилась, для настройки откройте двойным щелчком\n"
                 + str(bridge.APP / "apps/updater/Upgrade.command"))
    return text


def _daily_copies(operation, config):
    """The next step, and the folder it is taken in, to be opened: nothing is copied by itself before the person has chosen a disk. Neither
    when that is done."""
    if care.chosen(care.read(config.state, care.OWN)):
        return "", None
    try:
        folder = care.refresh_visible(config)
    except Exception as error:      # noqa: BLE001 - the upgrade itself is done
        discovery.log(operation, "VISIBLE_FAILED", reason=type(error).__name__)
        folder = None
    if folder is None:
        return ("Сами копии пока не делаются. Папка Knowledge OS с файлом «Копия на диск» не создана: возможно, в вашей домашней папке уже есть что-то с таким "
                "именем. Переименуйте это и откройте Status в папке с командами, она указана ниже.\n\n"), None
    return ("Чтобы библиотека копировалась сама, подключите внешний диск и откройте «Копия на диск» в папке "
            f"{folder.name}.\n\n"), folder


def completed(operation, selected, record, *, returning=False):
    graph = _first_graph(operation, selected, record)
    run = bridge.operation_home(selected.path) / record["id"]
    config = updater.Config(bridge.APP, run / "state", selected.path)
    copies, folder = _daily_copies(operation, config)
    commands = run / "state" / "commands"
    key = record["info"].get("whole_store_copy", {}).get("id")
    migrated = f"Копия обновлённой библиотеки до настройки графа\n{run / 'backups' / key}\n\n" if key else ""
    title = "Настройка графа Knowledge OS" if returning else "Knowledge OS обновлена"
    # A page of the former release advises clearing the site's data, which deletes that browser's copy.
    tabs = "" if returning else (
        "Если осталась открытой вкладка прежней версии, скопируйте из неё то, что не успело сохраниться, и обновите "
        "страницу. Она посоветует очистить данные сайта: не делайте этого, очистка удалит такие правки.\n\n")
    _notify(operation, title,
            f"{selected.label} · версия {record['target'][:12]}\nОткройте http://127.0.0.1:{selected.port}\n\n"
            f"{tabs}{graph}\n\n{copies}Резервная копия прежней библиотеки\n{record['info']['backup']}\n\n"
            f"{migrated}Команды Status, Update и store\n{commands}")
    if folder:
        updater.MacPlatform(config).open_folder(folder)


def _installed_graph(operation):
    # Only the installed clone's no-argument Upgrade.command can re-open the
    # optional step. Do not redirect a new download, --plist or MCP discovery.
    matches = [(path, record) for path, (record, _) in _journals().items()
               if record["phase"] == "done" and record["clone"] == str(bridge.APP)
               and record["info"].get("whole_store_copy")]
    if not matches:
        return False
    require(len(matches) == 1, "ambiguous_identity")
    path, record = matches[0]
    live = choices(operation, explicit=path).get(path)
    require(live and live.phase == "done" and live.attempt == record["id"], "selection_changed")
    completed(operation, live, record, returning=True)
    return True


def run(*, operation=None, recovery=None, on_confirm=None, tools_bin=None):
    import picker_ui

    operation = operation or uuid.uuid4().hex
    command = "KWIZ.command" if on_confirm else "Upgrade.command"
    try:
        if not on_confirm and recovery is None and _installed_graph(operation):
            return 0
        rows = choices(operation)
        if recovery is not None:
            require(recovery in rows, "plist_changed")
            options = [rows[recovery]]
        else:
            options = list(rows.values())
    except Exception as error:
        if isinstance(error, discovery.DiscoveryError):
            discovery.log(operation, "PICKER_INVENTORY", discovery=error.operation_id, outcome="failed")
        return _failed(operation, bridge.failure_reason(error), command)
    disabled = {index for index, option in enumerate(options) if option.issue}
    discovery.log(operation, "PICKER_OFFERED", total=len(options), available=len(options) - len(disabled))
    if not options:
        _notify(operation, "Установки Knowledge OS не найдены",
                "Проверьте, что служба установлена в ~/Library/LaunchAgents для этой учётной записи. "
                f"Запустите службу и снова откройте {command}.")
        return 0
    prompt = "Выберите службу по версии, порту и имени. На следующем шаге вы сможете проверить выбор."
    if len(disabled) == len(options):
        prompt = ("Нет доступных установок. Для первого обновления запустите ноябрьскую версию "
                  "или исправленный пилот. Для следующих обновлений используйте Update.")
    if command == "Upgrade.command" and len(disabled) == len(options) and any(option.issue == "target_busy" for option in options):
        prompt = ("Папка программы уже занята. Для другой библиотеки откройте Upgrade.command "
                  "из отдельной подготовленной копии программы.")
    held = next((option for option in options if option.phase == "committed" and option.issue in ("port_in_use", "launcher_waits", "unconfirmed")), None)
    if held and len(disabled) == len(options):
        prompt = ("Переключение на новую версию уже подтверждено, старую версию не запускайте. " + {
            "port_in_use": f"Порт {held.port} занят другой программой, и новая версия не может на нём работать. Закройте ту программу или перезагрузите Mac",
            "launcher_waits": "Новая версия включена, но ждёт: обычно папку библиотеки, доступ к ней или место на диске. "
                              f"Откройте http://127.0.0.1:{held.port}: страница скажет, чего не хватает. Исправьте это",
            "unconfirmed": "Причина названа в списке. Проверьте её"}[held.issue] + f" и снова откройте этот же {command}.")
    try:
        index = picker_ui.choose([option.row() for option in options], prompt, disabled=disabled)
        if index is None:
            discovery.log(operation, "PICKER_CANCELLED", stage="selection")
            return 0
        if type(index) is not int or not (0 <= index < len(options)) or index in disabled:
            return _failed(operation, "invalid_choice", command)
        selected = options[index]
        discovery.log(operation, "PICKER_SELECTED", service=selected.label, port=selected.port,
                      source=selected.revision, attempt=selected.attempt or "new")
        confirmed = picker_ui.confirm(_confirmation(selected))
        if confirmed is not True:
            discovery.log(operation, "PICKER_CANCELLED", stage="confirmation")
            return 0
    except (RuntimeError, OSError):
        return _failed(operation, "dialog_failed", command)
    discovery.log(operation, "PICKER_CONFIRMED", target=selected.target)
    print("Проверяем выбранную установку. Оставьте окно открытым до окончания обновления.", flush=True)
    ctx = dict(id=uuid.uuid4().hex, operation_id=operation, progress=_progress,
               on_confirm=on_confirm, tools_bin=tools_bin)
    reason = bridge.execute(ctx, selected.path, selected)
    if reason:
        return _failed(operation, reason, command, ctx)
    completed(operation, selected, ctx["record"])
    return 0
