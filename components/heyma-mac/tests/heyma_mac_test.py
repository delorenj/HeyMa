"""Source contract for the Mac app. Swift is only compiled on a Mac (build-app.sh),
so these tests pin the behaviour that has broken before and the release invariants."""
import plistlib
import re
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
SOURCE = (HERE / "main.swift").read_text()


class AppSourceTest(unittest.TestCase):
    def test_settings_window_retained_after_close(self):
        self.assertIn("window.isReleasedWhenClosed = false", SOURCE)

    def test_login_checkbox_repairs_a_stale_agent(self):
        self.assertIn("toggleAgent.prepareCheckbox(loginCheckbox)", SOURCE)
        self.assertIn("!FileManager.default.fileExists(atPath: executable)", SOURCE)
        self.assertIn("executable != current.path", SOURCE)

    def test_section_model_matches_the_linux_tray(self):
        # Top toggle, then Wax seam, Vinyl, Phonograph, Settings, Quit.
        order = [SOURCE.index(text) for text in (
            'dictationItem.target = self', "waxSectionItems()", 'NSMenu(title: "Vinyl")',
            'NSMenu(title: "Phonograph")', 'withTitle: "Settings…"', 'withTitle: "Quit HeyMa"')]
        self.assertEqual(order, sorted(order))

    def test_wax_seam_adds_no_dead_item(self):
        self.assertIn("private func waxSectionItems() -> [NSMenuItem] { [] }", SOURCE)
        self.assertIn("if !wax.isEmpty", SOURCE)

    def test_vinyl_endpoint_comes_from_status_with_client_json_fallback(self):
        self.assertIn('object["server"] as? String', SOURCE)
        self.assertIn("self.runningServer = endpoint()", SOURCE)
        self.assertIn('"Connected: \\(running)"', SOURCE)
        self.assertIn('"Restart the client to use \\(configured)"', SOURCE)
        self.assertIn('"kickstart", "-k", "gui/\\(getuid())/\\(clientLabel)"', SOURCE)

    def test_restart_never_kills_a_live_dictation(self):
        restart = SOURCE[SOURCE.index("@objc private func restartClient"):]
        self.assertIn("guard reachable, !listening, !busy", restart.split("cli.work")[0])

    def test_dropped_hotkey_press_gets_feedback(self):
        toggle = SOURCE[SOURCE.index("private func toggleDictation()"):]
        self.assertIn("pressFeedback(", toggle.split("private func pressFeedback")[0])
        self.assertIn("NSSound.beep()", SOURCE)

    def test_phonograph_health_probe(self):
        self.assertIn('"/healthz"', SOURCE)
        self.assertIn("https://phonograph.intellifornia.com", SOURCE)

    def test_server_down_needs_a_connect_error_not_just_the_prefix(self):
        # The client prefixes busy, token and microphone failures with
        # "client start HOST:PORT:" too; those are not a server outage.
        down = SOURCE[SOURCE.index("private var serverDown: Bool"):]
        down = down[:down.index("private var hotkeyRef")]
        self.assertNotIn('hasPrefix("client start ")', down)
        self.assertIn("isConnectFailure(lastError)", down)
        markers = SOURCE[SOURCE.index("connectFailureMarkers = ["):]
        markers = markers[:markers.index("]")]
        for err in ("server busy — another client is dictating", "invalid token",
                    "Error opening InputStream: Internal PortAudio error"):
            self.assertFalse(any(m.strip(' "\n') in err.lower()
                                 for m in markers.split("[", 1)[1].split(",") if m.strip(' "\n')), err)
        self.assertIn('"connection refused"', markers)

    def test_menus_do_not_autoenable(self):
        # AppKit would otherwise re-enable every targeted item and ignore isEnabled.
        menus = re.findall(r"let (\w+) = NSMenu\(", SOURCE)
        self.assertGreaterEqual(len(menus), 4)
        for name in menus:
            self.assertIn(f"{name}.autoenablesItems = false", SOURCE, name)

    def test_connected_row_never_contradicts_server_down(self):
        self.assertIn('down ? "Server: \\(running)" : "Connected: \\(running)"', SOURCE)

    def test_status_poll_does_not_refuse_presses(self):
        refresh = SOURCE[SOURCE.index("private func refresh()"):]
        refresh = refresh[:refresh.index("cli.submit")]
        self.assertIn("polling = true", refresh)
        self.assertNotIn("busy = true", refresh)


class ReleaseContractTest(unittest.TestCase):
    def test_version_is_its_own_and_valid(self):
        version = (HERE / "VERSION").read_text().strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")

    def test_info_plist_identity(self):
        info = plistlib.loads((HERE / "Info.plist").read_bytes())
        self.assertEqual(info["CFBundleIdentifier"], "sh.delo.heyma")
        self.assertEqual(info["CFBundleExecutable"], "HeyMa")

    def test_signing_is_hardened_and_timestamped_with_developer_id(self):
        build = (HERE / "build-app.sh").read_text()
        self.assertIn("--options runtime --timestamp", build)
        self.assertIn("Developer ID Application: Jarad DeLorenzo (YJ7W7Z36FP)", build)

    def test_no_secret_values_in_scripts(self):
        for name in ("build-app.sh", "release.sh", "mac-sign-notarize.sh"):
            text = (HERE / name).read_text()
            self.assertNotRegex(text, r"BEGIN [A-Z ]*PRIVATE KEY-----\s*\n[A-Za-z0-9+/]{20}")
            self.assertNotRegex(text, r"-p ['\"][^$]")  # no literal keychain password
        release = (HERE / "release.sh").read_text()
        self.assertIn("op://DeLoSecrets/", release)

    def test_scripts_parse(self):
        for name in ("build-app.sh", "release.sh", "mac-sign-notarize.sh"):
            subprocess.run(["bash", "-n", str(HERE / name)], check=True)

    def test_unlock_and_codesign_share_one_process(self):
        notarize = (HERE / "mac-sign-notarize.sh").read_text()
        self.assertLess(notarize.index("security unlock-keychain"), notarize.index("build-app.sh"))

    # Helper hosting: macOS must name HeyMa, not the Python interpreter.
    def test_host_mode_runs_before_appkit_and_spawns_not_execs(self):
        src = SOURCE
        host = src.index("runHost(CommandLine.arguments)")
        self.assertLess(host, src.index("let application = NSApplication.shared"))
        body = src[src.index("private func runHost"):src.index("private final class HelperHost")]
        # posix_spawn keeps HeyMa as the child's TCC responsible process; exec would not.
        self.assertIn("posix_spawnp(", body)
        self.assertNotRegex(body, r"\bexecv")
        for sig in ("SIGTERM", "SIGINT", "SIGHUP"):
            self.assertIn(sig, body)  # launchd's stop reaches the helper
        self.assertIn("waitpid", body)
        self.assertIn("128 + signalled", body)

    def test_helper_hosting_covers_client_and_server(self):
        self.assertIn('private let hostedHelperLabels = ["sh.delo.vinyl.client", "sh.delo.vinyl.server"]', SOURCE)
        self.assertIn('"AssociatedBundleIdentifiers"', SOURCE)

    def test_hosting_compares_values_not_bytes(self):
        # brew/launchd format plists differently; a byte compare restarts helpers every minute.
        self.assertIn("NSDictionary(dictionary: before).isEqual(to: properties)", SOURCE)

    def test_hosting_never_restarts_a_live_dictation_and_restores_on_failure(self):
        fn = SOURCE[SOURCE.index("private func hostHelpers()"):SOURCE.index("@objc private func restartClient()")]
        self.assertIn("!listening, !busy", fn)
        self.assertIn("hostFailed", fn)  # one failed reload is not retried every minute
        apply = SOURCE[SOURCE.index("static func apply("):SOURCE.index("private final class AppController")]
        self.assertIn("change.original.write", apply)

    def test_two_copies_do_not_take_turns_restarting_helpers(self):
        plan = SOURCE[SOURCE.index("static func plan(_ goal: Goal)"):SOURCE.index("private static func launchctl")]
        self.assertIn("wrapper != me, FileManager.default.isExecutableFile(atPath: wrapper)", plan)

    def test_release_stops_a_running_copy_from_readopting(self):
        release = SOURCE[SOURCE.index("CommandLine.arguments[1] == releaseFlag"):]
        self.assertLess(release.index("releasedAtKey"), release.index("HelperHost.apply("))
        fn = SOURCE[SOURCE.index("private func hostHelpers()"):SOURCE.index("@objc private func restartClient()")]
        self.assertIn("if HelperHost.releasedSinceLaunch { return }", fn)
        self.assertIn("stillWanted:", fn)
        self.assertIn('"/.Trash/"', SOURCE)
        info = plistlib.loads((HERE / "Info.plist").read_bytes())
        self.assertIs(info.get("HeyMaHostsHelpers"), True)

    def test_host_holds_early_signals_for_the_child(self):
        body = SOURCE[SOURCE.index("private func runHost"):SOURCE.index("private final class HelperHost")]
        self.assertIn("hostPendingSignal", body)
        self.assertLess(body.index("source.resume()"), body.index("signal(sig, SIG_IGN)"))

    def test_cli_lookup_unwraps_the_host(self):
        lookup = SOURCE[SOURCE.index("private func executable()"):SOURCE.index("func submit(")]
        self.assertIn("unwrapHosted(", lookup)

    def test_unstable_copies_never_adopt(self):
        for path in ("/AppTranslocation/", "/Volumes/"):
            self.assertIn(path, SOURCE)

    def test_hardened_app_carries_mic_and_apple_events_entitlements(self):
        ent = plistlib.loads((HERE / "HeyMa.entitlements").read_bytes())
        self.assertIs(ent.get("com.apple.security.device.audio-input"), True)
        self.assertIs(ent.get("com.apple.security.automation.apple-events"), True)
        build = (HERE / "build-app.sh").read_text()
        self.assertEqual(build.count('--entitlements "$SOURCE/HeyMa.entitlements"'), 2)
        info = plistlib.loads((HERE / "Info.plist").read_bytes())
        for key in ("NSMicrophoneUsageDescription", "NSAppleEventsUsageDescription",
                    "NSLocalNetworkUsageDescription"):
            self.assertTrue(info.get(key))


def _working_swiftc():
    """A swiftc that runs on this host (Linux has Foundation, not AppKit), or None."""
    import glob
    import shutil
    candidates = [shutil.which("swiftc") or ""] + sorted(
        glob.glob(str(Path.home() / ".local/share/mise/installs/swift/*/usr/bin/swiftc")), reverse=True)
    for swiftc in filter(None, candidates):
        try:
            if subprocess.run([swiftc, "--version"], capture_output=True, timeout=60).returncode == 0:
                return swiftc
        except (OSError, subprocess.TimeoutExpired):
            continue
    return None


class ServerDownHintTest(unittest.TestCase):
    """Vinyl story 2.7B: a refused loopback server names `brew services start
    vinyl-server`; every other unreachable server names Tailscale."""

    def test_menu_and_settings_show_the_hint_only_when_the_server_is_down(self):
        ui = SOURCE[SOURCE.index("private func updateUI()"):]
        ui = ui[:ui.index("private func action(")]
        self.assertIn("serverDownHint(server: running, lastError: lastError)", ui)
        self.assertIn("vinylServerHintItem.isHidden = !down", ui)
        self.assertIn('if down { detailLabel.stringValue = "\\(lastError)\\n\\(hint)" }', ui)
        self.assertIn("vinylServerDownItem, vinylServerHintItem, vinylRestartHintItem", SOURCE)

    def test_hint_behaviour_compiled(self):
        swiftc = _working_swiftc()
        if swiftc is None:
            self.skipTest("no working swiftc on this host")
        start = SOURCE.index("/// Host part of a `host:port` endpoint")
        end = SOURCE.index("\n}\n", SOURCE.index("func serverDownHint(")) + 3
        cases = [
            ("127.0.0.1:7733", "client start 127.0.0.1:7733: [Errno 61] Connection refused", "brew"),
            ("localhost:7733", "client start localhost:7733: [Errno 61] Connection refused", "brew"),
            ("[::1]:7733", "client start [::1]:7733: [Errno 61] Connection refused", "brew"),
            ("127.0.0.1:7733", "client start 127.0.0.1:7733: timed out", "tailscale"),
            ("big-chungus.burro-salmon.ts.net:7733",
             "client start big-chungus.burro-salmon.ts.net:7733: [Errno 61] Connection refused", "tailscale"),
            ("100.66.29.76:7733", "client start 100.66.29.76:7733: timed out", "tailscale"),
        ]
        checks = "\n".join(
            f'print(serverDownHint(server: "{s}", lastError: "{e}"))' for s, e, _ in cases)
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "main.swift"
            src.write_text("import Foundation\n" + SOURCE[start:end] + "\n" + checks + "\n")
            exe = Path(tmp) / "hint"
            subprocess.run([swiftc, str(src), "-o", str(exe)], check=True, capture_output=True, timeout=300)
            lines = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(len(lines), len(cases))
        for (server, _, want), line in zip(cases, lines):
            with self.subTest(server=server, line=line):
                if want == "brew":
                    self.assertIn("brew services start vinyl-server", line)
                else:
                    self.assertIn("Tailscale", line)
                    self.assertNotIn("brew", line)


if __name__ == "__main__":
    unittest.main()
