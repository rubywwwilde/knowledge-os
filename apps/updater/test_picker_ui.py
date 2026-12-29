"""No live dialogs or services. Exercise the dialog boundary and Finder entry point."""
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import picker_ui


class Dialogs(unittest.TestCase):
    def setUp(self):
        process = patch.object(picker_ui.subprocess, "run")
        self.run = process.start()
        self.addCleanup(process.stop)
        self.identifiers = []
        self.run.side_effect = self.prepare

    def prepare(self, command, **options):
        if command[0] == "/usr/bin/osacompile":
            app = Path(command[4])
            self.assertEqual(app.parent.stat().st_mode & 0o777, 0o700)
            metadata = app / "Contents/Info.plist"
            metadata.parent.mkdir(parents=True)
            metadata.write_bytes(plistlib.dumps({"CFBundleExecutable": "applet", "CFBundleName": "KWIZ"}))
        elif command[0] == "/usr/bin/codesign":
            info = plistlib.loads((Path(command[-1]) / "Contents/Info.plist").read_bytes())
            identifier = info.pop("CFBundleIdentifier")
            self.assertEqual(info, {"CFBundleExecutable": "applet", "CFBundleName": "KWIZ"})
            self.assertRegex(identifier, r"^local\.kwiz\.upgrade\.[0-9a-f]{32}$")
            self.identifiers.append(identifier)
        return self.run.return_value

    def reply(self, output):
        self.run.return_value = subprocess.CompletedProcess([], 0, stdout=output)

    def payload(self):
        (build, build_options), (sign, sign_options), (launch, launch_options) = self.run.call_args_list
        options = dict(stdin=subprocess.DEVNULL, capture_output=True, check=True)
        self.assertEqual(build_options, dict(options, timeout=30))
        self.assertEqual(sign_options, build_options)
        self.assertEqual(launch_options, options)
        app = Path(build[0][4])
        self.assertEqual(app.name, "KWIZ.app")
        self.assertEqual(build[0], ["/usr/bin/osacompile", "-l", "JavaScript", "-o", str(app),
                                    "-e", picker_ui._DIALOG])
        self.assertEqual(sign[0], ["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", str(app)])
        command = launch[0]
        self.assertEqual(command[:-1], [str(app / "Contents/MacOS/applet")])
        self.assertFalse(app.parent.exists())
        return json.loads(command[-1])

    def test_fresh_identity_for_each_dialog(self):
        self.reply(b"cancel\n")
        picker_ui.choose(["Пример"], "Выбор")
        picker_ui.confirm("Пример")
        self.assertEqual(len(set(self.identifiers)), 2)

    def test_private_app_removed_even_on_sign_or_launch_failure(self):
        for fail_at in (2, 3):
            def fail(command, **options):
                if self.run.call_count == fail_at:
                    raise subprocess.CalledProcessError(1, command)
                return self.prepare(command, **options)

            with self.subTest(fail_at=fail_at):
                self.run.reset_mock()
                self.run.side_effect = fail
                with self.assertRaisesRegex(RuntimeError, "^dialog_unavailable$"):
                    picker_ui.confirm("private-marker")
                self.assertEqual(self.run.call_count, fail_at)
                build = self.run.call_args_list[0].args[0]
                self.assertNotIn("private-marker", " ".join(build))
                self.assertFalse(Path(build[4]).parent.exists())

    def test_choice_uses_position_even_for_identical_display_text(self):
        self.reply(b"row-1\n")
        row = 'Пример "папки" \\ $(echo text) \nещё строка'
        rows = [row, row, "Занята"]
        self.assertEqual(picker_ui.choose(rows, "Выбор", disabled={2}), 1)
        request = self.payload()
        self.assertEqual(request["rows"], rows)
        self.assertEqual(request["disabled"], [2])
        self.assertEqual((request["mode"], request["title"]), ("choose", "Какую установку обновить?"))

    def test_another_question_can_have_its_own_title(self):
        self.reply(b"row-0\n")
        self.assertEqual(picker_ui.choose(["Первая"], "Выбор", title="Другой вопрос"), 0)
        self.assertEqual(self.payload()["title"], "Другой вопрос")

    def test_no_implicit_choice_even_with_one_available_row(self):
        self.assertIsNone(picker_ui.choose([], "Нет вариантов"))
        self.run.assert_not_called()
        self.reply(b"cancel\n")
        self.assertIsNone(picker_ui.choose(["Одна"], "Выбор"))
        self.assertFalse(picker_ui.confirm("Установка"))

    def test_quitting_the_temporary_app_cancels(self):
        self.reply(b"")
        self.assertIsNone(picker_ui.choose(["Одна"], "Выбор"))
        self.assertFalse(picker_ui.confirm("Установка"))

    def test_disabled_malformed_or_unoffered_response_fails_closed(self):
        for reply in (b"dialog-error\n", b"row-1\n", b"row-2\n", b"row--1\n", b"row-00\n", b"row-0\nrow-0\n", b"confirmed\n"):
            with self.subTest(reply=reply):
                self.reply(reply)
                with self.assertRaisesRegex(RuntimeError, "^invalid_dialog_response$"):
                    picker_ui.choose(["Первая", "Вторая"], "Выбор", disabled={1})

    def test_only_exact_confirmation_proceeds(self):
        self.reply(b"confirmed\n")
        self.assertTrue(picker_ui.confirm("Обновить?"))
        self.assertEqual(self.payload()["mode"], "confirm")
        for reply in (b"dialog-error\n", b"confirmed\ncancel\n", b"row-0\n", b"closed\n", b"yes\n"):
            with self.subTest(reply=reply):
                self.reply(reply)
                with self.assertRaisesRegex(RuntimeError, "^invalid_dialog_response$"):
                    picker_ui.confirm("Обновить?")

    def test_graph_owner_preserves_each_form_and_keeps_names_off_the_command_line(self):
        name = "Д’Альфа-Ж. 測試"
        aliases = ['Δέλτα, "А"', "Д. А.", "$(echo Example)"]
        self.reply((json.dumps(["create", True, " " + name, [a + " " for a in aliases]],
                               ensure_ascii=False) + "\n").encode())
        address = "http://127.0.0.1:8111"
        self.assertEqual(picker_ui.graph_owner("local.synthetic", address), (name, aliases))
        request = self.payload()
        self.assertEqual(request["mode"], "graph")
        for text in ("local.synthetic", address, "свои типы", "совпадать", "модель", "плата"):
            self.assertIn(text, request["message"])
        for form in [name, *aliases]:
            self.assertNotIn(form, str(self.run.call_args_list))
            self.assertNotIn(form, str(request))

    def test_graph_owner_without_aliases_and_safe_dismissals(self):
        self.reply(b'["create",true," Owner ",[]]\n')
        self.assertEqual(picker_ui.graph_owner("service", "address"), ("Owner", []))
        for reply in (b"cancel\n", b""):
            self.reply(reply)
            self.assertIsNone(picker_ui.graph_owner("service", "address"))

    def test_graph_requires_explicit_action_consent_and_valid_forms(self):
        replies = [["create", 1, "Owner", []], ["create", False, "Owner", []],
                   ["other", True, "Owner", []], ["create", True, "Owner", "Alias"],
                   ["create", True, "Owner", [], True], ["Owner", []], {}]
        for invalid in (None, 3, ["A"], "", "  ", "—１２", "A\t", "\nA", "A\x00B", "A\u200b", "A\ud800", "A\u2028B"):
            replies.extend([["create", True, invalid, []], ["create", True, "Owner", ["Alias", invalid]]])
        for reply in [json.dumps(r).encode() for r in replies] + [
                b'["create",true,"Owner",[]]\ncancel\n', b"\xff", b"dialog-error\n", b"confirmed\n"]:
            with self.subTest(reply=reply):
                self.reply(reply)
                with self.assertRaisesRegex(RuntimeError, "^invalid_dialog_response$"):
                    picker_ui.graph_owner("service", "address")

    def test_result_preserves_long_paths_as_data(self):
        text = "Копия\n" + "a long folder/" * 45 + '\nКоманды\nпапка с "кавычками"'
        self.reply(b"closed\n")
        picker_ui.notify("Готово", text)
        self.assertEqual(self.payload(), {"title": "Готово", "message": text, "mode": "notify"})

    def test_dialog_failure_does_not_expose_input_or_diagnostics(self):
        errors = (OSError("private-marker"),
                  subprocess.CalledProcessError(1, ["private-marker"], stderr=b"private-marker"))
        for error in errors:
            with self.subTest(error=type(error)):
                self.run.side_effect = error
                with self.assertRaisesRegex(RuntimeError, "^dialog_unavailable$"):
                    picker_ui.confirm("private-marker")


class EntryPoint(unittest.TestCase):
    def test_finder_and_cli_from_another_folder_with_spaces(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            updater = root / "Новая версия" / "apps" / "updater"
            updater.mkdir(parents=True)
            command = updater / "Upgrade.command"
            shutil.copy2(Path(__file__).with_name(command.name), command)
            # This checkout only echoes arguments and stdin. It cannot reach a real installation.
            (updater / "legacy_upgrade.py").write_text(
                "import json, sys\nprint(json.dumps([sys.argv, sys.stdin.read()]))\n", encoding="utf-8")
            env = {"HOME": str(root), "KWIZ_PYTHON": sys.executable, "PATH": os.defpath}
            for args in ([], ["--list"], ["--mcp"], ["--plist", "Тест 1.plist"]):
                with self.subTest(args=args):
                    process = subprocess.run([str(command), *args], env=env, cwd=root, input="frame\n",
                                             encoding="utf-8", capture_output=True, check=True, timeout=10)
                    output = process.stdout.splitlines()
                    if not args:
                        self.assertIn("Поиск установок", output.pop(0))
                    self.assertEqual(len(output), 1)
                    self.assertEqual(json.loads(output[0]), [[str(updater / "legacy_upgrade.py"), *args], "frame\n"])
