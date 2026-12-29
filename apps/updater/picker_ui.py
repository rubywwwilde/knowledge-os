"""Local Mac dialogs for the first upgrade. AppKit is part of macOS."""
from __future__ import annotations

import json
import plistlib
import subprocess
import tempfile
import unicodedata
import uuid
from pathlib import Path


# A fixed JavaScript for Automation program. All display strings travel as data
# in a separate argument. A row's tag is its index, never its displayed text.
_DIALOG = r"""
ObjC.import("AppKit")

function fit(view, screen) {
    const size = view.frame.size
    const w = Math.min(920, screen.width - 120)
    const h = Math.max(100, screen.height - 380)
    if (size.width <= w && size.height <= h) return view
    const scroll = $.NSScrollView.alloc.initWithFrame($.NSMakeRect(
        0, 0, Math.min(w, size.width + 18), Math.min(h, size.height + 18)))
    scroll.drawsBackground = false
    scroll.hasVerticalScroller = size.height > h
    scroll.hasHorizontalScroller = size.width > w
    scroll.documentView = view
    if (!view.flipped) {
        scroll.contentView.scrollToPoint($.NSMakePoint(0, Math.max(0, size.height - scroll.contentSize.height)))
    }
    return scroll
}

function run() {
    let response
    try {
        const payload = ObjC.unwrap($.NSProcessInfo.processInfo.arguments.lastObject)
        response = dialog(JSON.parse(payload))
    } catch (error) {
        response = "dialog-error"
    }
    const output = $(response + "\n").dataUsingEncoding($.NSUTF8StringEncoding)
    $.NSFileHandle.fileHandleWithStandardOutput.writeData(output)
}

function graphForm(alert, screen, message) {
    const create = alert.addButtonWithTitle("Настроить граф")
    create.enabled = false
    const width = Math.min(540, screen.width - 150)
    const text = $.NSTextField.wrappingLabelWithString(message)
    text.preferredMaxLayoutWidth = width - 8
    const height = Math.ceil(text.fittingSize.height) + 6
    ObjC.registerSubclass({
        name: "KOSGraphForm",
        superclass: "NSView",
        methods: {
            "controlTextDidChange:": {types: ["void", ["id"]], implementation: validate},
            "changed:": {types: ["void", ["id"]], implementation: validate}
        }
    })
    const form = $.KOSGraphForm.alloc.initWithFrame($.NSMakeRect(0, 0, width, height + 190))
    text.frame = $.NSMakeRect(4, 190, width - 8, height)
    form.addSubview(text)
    function field(label, y) {
        const note = $.NSTextField.labelWithString(label)
        note.frame = $.NSMakeRect(4, y + 30, width - 8, 20)
        form.addSubview(note)
        const input = $.NSTextField.textFieldWithString("")
        input.frame = $.NSMakeRect(4, y, width - 8, 26)
        input.setAccessibilityLabel(label)
        input.delegate = form
        form.addSubview(input)
        return input
    }
    const owner = field("Полное имя владельца библиотеки", 128)
    const forms = field("Другие варианты имени (необязательно, разделяйте знаком «;»)", 66)
    const hint = $.NSTextField.labelWithString("В каждом имени нужна хотя бы одна буква.")
    hint.frame = $.NSMakeRect(4, 40, width - 8, 20)
    form.addSubview(hint)
    const fresh = $.NSButton.checkboxWithTitleTargetAction(
        "Подтверждаю, что в этой библиотеке раньше не было графа", form, "changed:")
    fresh.state = 0
    fresh.sizeToFit
    fresh.setFrameOrigin($.NSMakePoint(4, 8))
    form.addSubview(fresh)
    alert.accessoryView = fit(form, screen)
    function read() {
        const name = ObjC.unwrap(owner.stringValue)
        const other = ObjC.unwrap(forms.stringValue)
        if (Number(fresh.state) !== 1 || /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(name + other)) return null
        const aliases = other.trim() ? other.split(";").map(s => s.trim()) : []
        if (![name, ...aliases].every(s => /\p{L}/u.test(s))) return null
        return JSON.stringify(["create", true, name.trim(), aliases])
    }
    function validate() {
        create.enabled = read() !== null
    }
    return read
}

function dialog(data) {
    const app = $.NSApplication.sharedApplication
    if ($.NSScreen.mainScreen.isNil()) throw Error("no_display")
    const screen = $.NSScreen.mainScreen.visibleFrame.size
    const alert = $.NSAlert.alloc.init
    alert.messageText = data.title
    const notice = data.mode === "notify"
    // The first button gets Return. Never default to changing a library.
    alert.addButtonWithTitle(notice ? "Закрыть" : data.mode === "graph" ? "Позже" : "Отмена")
    let selected = null
    let graph = null
    if (data.mode === "graph") {
        graph = graphForm(alert, screen, data.message)
    } else if (data.mode === "choose") {
        alert.informativeText = data.message
        const next = alert.addButtonWithTitle("Далее")
        next.enabled = false
        ObjC.registerSubclass({
            name: "KOSUpgradeSelection",
            superclass: "NSView",
            methods: {"selectInstallation:": {
                types: ["void", ["id"]],
                implementation: function(sender) {
                    selected = Number(sender.tag)
                    next.enabled = true
                }
            }}
        })
        const step = 32
        const height = step * data.rows.length
        const list = $.KOSUpgradeSelection.alloc.initWithFrame($.NSMakeRect(0, 0, 0, height))
        let width = 440
        data.rows.forEach(function(row, index) {
            const button = $.NSButton.radioButtonWithTitleTargetAction(row, list, "selectInstallation:")
            button.tag = index
            button.state = 0
            button.enabled = data.disabled.indexOf(index) < 0
            button.sizeToFit
            width = Math.max(width, button.frame.size.width + 12)
            button.setFrameOrigin($.NSMakePoint(6, height - (index + 1) * step + 6))
            list.addSubview(button)
        })
        list.setFrameSize($.NSMakeSize(width, height))
        alert.accessoryView = fit(list, screen)
    } else {
        if (!notice) alert.addButtonWithTitle("Обновить")
        // Allow copying paths and wrapping even a single long folder name.
        const text = $.NSTextField.wrappingLabelWithString(data.message)
        text.selectable = true
        const width = Math.min(560, screen.width - 150)
        text.preferredMaxLayoutWidth = width - 8
        text.frame = $.NSMakeRect(0, 0, width, Math.ceil(text.fittingSize.height) + 6)
        alert.accessoryView = fit(text, screen)
    }
    app.activateIgnoringOtherApps(true)
    const result = Number(alert.runModal)
    if (notice) return "closed"
    if (result !== Number($.NSAlertSecondButtonReturn)) return "cancel"
    if (graph) return graph() || "cancel"
    if (data.mode === "confirm") return "confirmed"
    return selected === null ? "cancel" : "row-" + selected
}
"""


def _build_app(app: Path) -> None:
    """Give each dialog its own identity in the Dock and Accessibility."""
    subprocess.run(
        ["/usr/bin/osacompile", "-l", "JavaScript", "-o", str(app), "-e", _DIALOG],
        stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=30,
    )
    # osacompile can omit the identifier. Changing Info.plist requires a new
    # local signature on this temporary app. Ad hoc signing uses no certificate.
    metadata = app / "Contents/Info.plist"
    info = plistlib.loads(metadata.read_bytes())
    info["CFBundleIdentifier"] = "local.kwiz.upgrade." + uuid.uuid4().hex
    metadata.write_bytes(plistlib.dumps(info))
    subprocess.run(
        ["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", str(app)],
        stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=30,
    )


def _ask(mode: str, title: str, message: str, **details) -> bytes:
    payload = json.dumps(dict(mode=mode, title=title, message=message, **details))
    try:
        # Only the fixed script goes into the app. Run it directly to keep the reply on our pipe.
        with tempfile.TemporaryDirectory(prefix="kwiz-dialog-") as folder:
            app = Path(folder) / "KWIZ.app"
            _build_app(app)
            result = subprocess.run(
                [str(app / "Contents/MacOS/applet"), payload],
                stdin=subprocess.DEVNULL, capture_output=True, check=True,
            )
    except (OSError, plistlib.InvalidFileException, subprocess.SubprocessError):
        raise RuntimeError("dialog_unavailable") from None
    # Quitting the app before a button sends its reply is a cancellation.
    return result.stdout or (b"closed\n" if mode == "notify" else b"cancel\n")


def choose(rows: list[str], prompt: str, *, disabled: set[int] | None = None,
           title: str = "Какую установку обновить?") -> int | None:
    if not rows:
        return None
    disabled = disabled or set()
    response = _ask("choose", title, prompt, rows=rows, disabled=sorted(disabled))
    if response == b"cancel\n":
        return None
    for index in range(len(rows)):
        if response == f"row-{index}\n".encode() and index not in disabled:
            return index
    raise RuntimeError("invalid_dialog_response")


def confirm(message: str) -> bool:
    response = _ask("confirm", "Обновить Knowledge OS?", message)
    if response not in (b"confirmed\n", b"cancel\n"):
        raise RuntimeError("invalid_dialog_response")
    return response == b"confirmed\n"


def _valid_form(value: object) -> bool:
    return (isinstance(value, str) and any(c.isalpha() for c in value)
            and not any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value))


def graph_owner(service: str, address: str) -> tuple[str, list[str]] | None:
    """Only the private reply pipe carries the entered names."""
    response = _ask("graph", "Настроить первый граф?", (
        f"Основная библиотека · {service}\n{address}\n\n"
        "Граф свяжет людей и другие объекты из заметок. У него будут свои типы. "
        "Их названия могут совпадать с вашими.\n\n"
        "Для обработки заметок нужно отдельно настроить модель и запустить обработку. "
        "За неё может взиматься плата. Если не уверены в истории библиотеки, выберите «Позже»."
    ))
    if response == b"cancel\n":
        return None
    try:
        reply = json.loads(response.decode("utf-8"))
    except (ValueError, RecursionError):
        raise RuntimeError("invalid_dialog_response") from None
    if (not isinstance(reply, list) or len(reply) != 4 or reply[0] != "create" or reply[1] is not True
            or not _valid_form(reply[2]) or not isinstance(reply[3], list)
            or not all(_valid_form(form) for form in reply[3])):
        raise RuntimeError("invalid_dialog_response")
    return reply[2].strip(), [form.strip() for form in reply[3]]


def notify(title: str, message: str) -> None:
    if _ask("notify", title, message) != b"closed\n":
        raise RuntimeError("invalid_dialog_response")
