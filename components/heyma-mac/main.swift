import AppKit
import Carbon
import Foundation

// HeyMa is only a control surface. Vinyl's installed client owns capture, RPC and injection.
private let clientLabel = "sh.delo.vinyl.client"
private let loginLabel = "sh.delo.heyma"
private let settingsKey = "hasOpenedSettings"
private let hotkeyKey = "globalDictationHotkey"
private let phonographURL: String = {
    let raw = ProcessInfo.processInfo.environment["HEYMA_PHONOGRAPH_URL"] ?? ""
    return (raw.isEmpty ? "https://phonograph.intellifornia.com" : raw).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
}()
private let phonographEnabled = (ProcessInfo.processInfo.environment["HEYMA_PHONOGRAPH"] ?? "").lowercased() != "off"
private let home = FileManager.default.homeDirectoryForCurrentUser

private final class CommandResult {
    let code: Int32
    let output: String

    init(code: Int32, output: String) {
        self.code = code
        self.output = output
    }
    var detail: String { output.trimmingCharacters(in: .whitespacesAndNewlines) }
}

private enum ClientError: LocalizedError {
    case missingCLI
    case timedOut(String)
    case failed(String)
    case malformedStatus
    case busy

    var errorDescription: String? {
        switch self {
        case .missingCLI: return "Vinyl CLI not found. Install vinyl-client, then reopen HeyMa."
        case .timedOut(let name): return "\(name) timed out. Check the Vinyl client log and try again."
        case .failed(let reason): return reason
        case .malformedStatus: return "Vinyl returned invalid live status. Try vinyl doctor in Terminal."
        case .busy: return "Finish or cancel dictation before changing the server."
        }
    }
}

private final class FlippedDocumentView: NSView {
    override var isFlipped: Bool { true }
}

private final class VinylCLI {
    private let queue = DispatchQueue(label: "sh.delo.heyma.commands", qos: .userInitiated)

    private func executable() -> URL? {
        let fm = FileManager.default
        let env = ProcessInfo.processInfo.environment
        if let override = env["VINYL_BIN"], override.hasPrefix("/"), fm.isExecutableFile(atPath: override) {
            return URL(fileURLWithPath: override)
        }
        // Follow the configured client LaunchAgent, not a leftover direct-install
        // wrapper that might still exist while Homebrew owns the live client.
        let agent = home.appendingPathComponent("Library/LaunchAgents/\(clientLabel).plist")
        if let data = try? Data(contentsOf: agent),
           let plist = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any],
           let hosted = plist["ProgramArguments"] as? [String], let program = unwrapHosted(hosted).argv.first {
            let args = unwrapHosted(hosted).argv
            let script = args.dropFirst().first ?? ""
            let candidate: String?
            if [program, script].contains(where: { $0.hasPrefix("/opt/homebrew/") }) {
                candidate = "/opt/homebrew/bin/vinyl"
            } else if [program, script].contains(where: { $0.hasPrefix("/usr/local/") }) {
                candidate = "/usr/local/bin/vinyl"
            } else if [program, script].contains(where: { $0.hasPrefix(home.path + "/.local/share/vinyl/") }) {
                candidate = home.appendingPathComponent(".local/bin/vinyl").path
            } else if URL(fileURLWithPath: program).lastPathComponent == "vinyl" {
                candidate = program
            } else {
                candidate = nil
            }
            if let candidate = candidate, fm.isExecutableFile(atPath: candidate) {
                return URL(fileURLWithPath: candidate)
            }
        }
        let candidates = [home.appendingPathComponent(".local/bin/vinyl").path,
                          "/opt/homebrew/bin/vinyl", "/usr/local/bin/vinyl"]
        return candidates.first { fm.isExecutableFile(atPath: $0) }
            .map { URL(fileURLWithPath: $0) }
    }

    func submit(_ args: [String], timeout: TimeInterval = 8,
                completion: @escaping (Result<CommandResult, Error>) -> Void) {
        queue.async {
            let result: Result<CommandResult, Error>
            do { result = .success(try self.run(args, timeout: timeout)) }
            catch { result = .failure(error) }
            DispatchQueue.main.async { completion(result) }
        }
    }

    func work(_ body: @escaping () throws -> Void,
              completion: @escaping (Result<Void, Error>) -> Void) {
        queue.async {
            let result: Result<Void, Error>
            do { try body(); result = .success(()) }
            catch { result = .failure(error) }
            DispatchQueue.main.async { completion(result) }
        }
    }

    func run(_ args: [String], timeout: TimeInterval = 8) throws -> CommandResult {
        guard let url = executable() else { throw ClientError.missingCLI }
        return try runURL(url, args, timeout: timeout)
    }

    func runURL(_ url: URL, _ args: [String], timeout: TimeInterval = 8) throws -> CommandResult {
        let lock = NSLock()
        var bytes = Data()
        var expired = false
        let reader = DispatchGroup()
        reader.enter()
        let process = Process()
        process.executableURL = url
        process.arguments = args
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        DispatchQueue.global(qos: .utility).async {
            defer { reader.leave() }
            while true {
                let chunk = pipe.fileHandleForReading.readData(ofLength: 4096)
                if chunk.isEmpty { break }
                lock.lock()
                if bytes.count < 16384 { bytes.append(chunk.prefix(16384 - bytes.count)) }
                lock.unlock()
            }
        }
        do { try process.run() }
        catch {
            pipe.fileHandleForWriting.closeFile()
            _ = reader.wait(timeout: .now() + 1)
            throw ClientError.failed("Could not run \(url.lastPathComponent): \(error.localizedDescription)")
        }
        let deadline = DispatchWorkItem {
            lock.lock()
            expired = process.isRunning
            lock.unlock()
            if process.isRunning {
                process.terminate()
                DispatchQueue.global().asyncAfter(deadline: .now() + 2) {
                    if process.isRunning { kill(process.processIdentifier, SIGKILL) }
                }
            }
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout, execute: deadline)
        process.waitUntilExit()
        deadline.cancel()
        pipe.fileHandleForWriting.closeFile()
        if reader.wait(timeout: .now() + 2) == .timedOut {
            pipe.fileHandleForReading.closeFile()
            throw ClientError.failed("Could not finish reading \(url.lastPathComponent) output.")
        }
        lock.lock()
        let text = String(decoding: bytes, as: UTF8.self)
        let didExpire = expired
        lock.unlock()
        if didExpire { throw ClientError.timedOut(args.first ?? url.lastPathComponent) }
        return CommandResult(code: process.terminationStatus, output: text)
    }

    func status() throws -> [String: Any] {
        let result = try run(["status"], timeout: 5)
        // CLI returns 1 and prints the stale state.json mirror when RPC is down.
        // Do not turn that mirror into a healthy status.
        guard result.code == 0 else {
            throw ClientError.failed("Vinyl client is not responding (exit \(result.code)). Check the client LaunchAgent and log.")
        }
        guard let data = result.output.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let state = object["state"] as? String, ["idle", "listening"].contains(state) else {
            throw ClientError.malformedStatus
        }
        return object
    }
}

private func endpoint() -> String {
    let file = home.appendingPathComponent(".config/vinyl/client.json")
    guard let data = try? Data(contentsOf: file),
          let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return "" }
    return object["server"] as? String ?? ""
}

/// Socket-level errors from the client's `socket.create_connection` / handshake read,
/// as Python's `str(OSError)` renders them on macOS and Linux.
private let connectFailureMarkers = [
    "connection refused", "timed out", "no route to host", "network is unreachable",
    "host is down", "nodename nor servname", "name or service not known",
    "temporary failure in name resolution", "connection reset", "connection closed",
]

/// True only for `client start HOST:PORT: <connect error>`, never for a server reply
/// (busy, token, protocol) or a local capture failure that carries the same prefix.
func isConnectFailure(_ lastError: String) -> Bool {
    guard lastError.hasPrefix("client start ") else { return false }
    let detail = lastError.lowercased()
    return connectFailureMarkers.contains { detail.contains($0) }
}

/// Host part of a `host:port` endpoint (`[::1]:7733` and a bare host too).
func endpointHost(_ server: String) -> String {
    var host = server.trimmingCharacters(in: .whitespaces)
    if host.hasPrefix("["), let close = host.firstIndex(of: "]") {
        return String(host[host.index(after: host.startIndex)..<close]).lowercased()
    }
    if host.filter({ $0 == ":" }).count == 1, let colon = host.lastIndex(of: ":") {
        host = String(host[..<colon])
    }
    return host.lowercased()
}

func isLoopbackEndpoint(_ server: String) -> Bool {
    let host = endpointHost(server)
    return host == "localhost" || host == "::1" || host.hasPrefix("127.")
}

/// Vinyl story 2.7B: what to do about a server the client cannot reach. A refused
/// connection to a loopback endpoint is this Mac's own vinyl-server not running (the
/// same remedy `vinyl-server doctor` prints); anything else is a remote host, which
/// a Mac reaches over Tailscale.
func serverDownHint(server: String, lastError: String) -> String {
    if isLoopbackEndpoint(server) && lastError.lowercased().contains("connection refused") {
        return "Start this Mac's server: brew services start vinyl-server"
    }
    return "Check Tailscale, then that the server is up\(server.isEmpty ? "" : " at \(server)")"
}

private func pairedMarker() -> Bool {
    let path = home.appendingPathComponent(".config/vinyl/token").path
    guard let attrs = try? FileManager.default.attributesOfItem(atPath: path),
          attrs[.type] as? FileAttributeType == .typeRegular else { return false }
    return (attrs[.size] as? NSNumber)?.intValue ?? 0 > 0
}

private func heymaVersion() -> String {
    Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "unknown"
}

private func installedVersion() -> String {
    var roots = [home.appendingPathComponent(".local/share/vinyl/vinyl/__init__.py")]
    for prefix in ["/opt/homebrew/opt/vinyl-client", "/usr/local/opt/vinyl-client"] {
        let base = URL(fileURLWithPath: prefix).appendingPathComponent("libexec")
        roots.append(base.appendingPathComponent("vinyl/__init__.py"))
        roots.append(base.appendingPathComponent("lib/vinyl/__init__.py"))
        let lib = base.appendingPathComponent("lib")
        if let dirs = try? FileManager.default.contentsOfDirectory(at: lib, includingPropertiesForKeys: nil) {
            roots += dirs.filter { $0.lastPathComponent.hasPrefix("python") }
                .map { $0.appendingPathComponent("site-packages/vinyl/__init__.py") }
        }
        let venv = base.appendingPathComponent("venv/lib")
        if let dirs = try? FileManager.default.contentsOfDirectory(at: venv, includingPropertiesForKeys: nil) {
            roots += dirs.filter { $0.lastPathComponent.hasPrefix("python") }
                .map { $0.appendingPathComponent("site-packages/vinyl/__init__.py") }
        }
    }
    let pattern = try! NSRegularExpression(pattern: #"(?m)^__version__\s*=\s*["']([^"']+)["']"#)
    for file in roots {
        guard let text = try? String(contentsOf: file, encoding: .utf8) else { continue }
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        if let match = pattern.firstMatch(in: text, range: range),
           let swiftRange = Range(match.range(at: 1), in: text) { return String(text[swiftRange]) }
    }
    return "Unavailable"
}

private func validatedEndpoint(_ raw: String) -> String? {
    let value = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    let parts = value.split(separator: ":", omittingEmptySubsequences: false)
    guard parts.count == 2, let host = parts.first, !host.isEmpty,
          host.count <= 253, host.split(separator: ".", omittingEmptySubsequences: false).allSatisfy({ label in
              !label.isEmpty && label.count <= 63 && label.first != "-" && label.last != "-" &&
              label.utf8.allSatisfy { (48...57).contains($0) || (65...90).contains($0) ||
                  (97...122).contains($0) || $0 == 45 }
          }),
          let port = Int(parts[1]), (1...65535).contains(port) else { return nil }
    return "\(host):\(port)"
}

// Thin, synchronous launchd agent-file owner shared by the UI helpers. The
// entire plist is rewritten on enable/disable, so the property names below
// must only change together with the app version that writes them.
private final class LaunchAgentClient {
    private let path: URL

    init(label: String) {
        path = home.appendingPathComponent("Library/LaunchAgents/\(label).plist")
    }

    private func properties() -> [String: Any]? {
        guard let data = try? Data(contentsOf: path),
              let plist = try? PropertyListSerialization.propertyList(from: data, format: nil),
              let properties = plist as? [String: Any] else { return nil }
        return properties
    }

    private func programArguments() -> [String]? {
        properties()?["ProgramArguments"] as? [String]
    }

    private func runAtLoad() -> Bool {
        (properties()?["RunAtLoad"] as? Bool) ?? false
    }

    /// An agent counts as enabled for THIS app only if it runs the current
    /// bundle at login. A stale file (for example from a copy that has since
    /// been replaced, so it names a path that no longer exists) is repaired
    /// silently instead of being reported as on or off.
    private func repairIfStale() {
        guard runAtLoad(),
              let arguments = programArguments(), arguments.count == 2,
              let executable = arguments.first, arguments.last == "--background",
              let current = Bundle.main.executableURL else { return }
        if !FileManager.default.fileExists(atPath: executable) || executable != current.path {
            try? enable(executable: current.path)
        }
    }

    func prepareCheckbox(_ checkbox: NSButton) {
        repairIfStale()
        checkbox.state = FileManager.default.fileExists(atPath: path.path) ? .on : .off
    }

    func toggle(enable: Bool) throws {
        if enable {
            guard Bundle.main.bundleURL.pathExtension == "app",
                  let executable = Bundle.main.executableURL else {
                throw ClientError.failed("Login startup needs an installed HeyMa.app. Move the app to Applications and try again.")
            }
            try self.enable(executable: executable.path)
        } else {
            // Never bootout our own job from this process; it could kill the UI.
            // Removing the plist disables startup at the next login.
            try FileManager.default.removeItem(at: path)
        }
    }

    private func enable(executable: String) throws {
        let properties: [String: Any] = ["Label": loginLabel,
            "ProgramArguments": [executable, "--background"], "RunAtLoad": true]
        let data = try PropertyListSerialization.data(fromPropertyList: properties,
                                                       format: .xml, options: 0)
        try FileManager.default.createDirectory(at: path.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        try data.write(to: path, options: .atomic)
        // RunAtLoad takes effect at the next login. Bootstrapping now would
        // launch a second copy of the already-running app.
    }
}

// MARK: - Helper hosting: macOS names HeyMa, not the Python interpreter
//
// launchd starts Vinyl's client and server as a bare Python interpreter, so every
// macOS surface (privacy prompts, the Microphone/Accessibility/Automation lists,
// Login Items, background-item notices) names "python3.13", and TCC keys each grant
// to that interpreter's PATH: a new Python silently loses them. HeyMa adopts the
// helper LaunchAgents listed below. launchd then starts `HeyMa --host LABEL -- ARGV`,
// which spawns ARGV as a child and stays its parent. A spawned child keeps its
// parent as the TCC "responsible process", so every grant is attributed to HeyMa
// (sh.delo.heyma, Developer ID team) and survives interpreter changes;
// AssociatedBundleIdentifiers makes Login Items show HeyMa too.
// A new helper is one more label here, nothing else.
private let hostedHelperLabels = ["sh.delo.vinyl.client", "sh.delo.vinyl.server"]
private let hostFlag = "--host"
private let releaseFlag = "--release-helpers"
private let hostHelpersKey = "hostHelpers"
private let heymaBundleID = "sh.delo.heyma"

/// ProgramArguments split into the hosting HeyMa (if any) and the helper's real argv.
/// Recognises a wrapper written by ANY HeyMa copy, so a moved app re-adopts cleanly.
private func unwrapHosted(_ args: [String]) -> (host: String?, argv: [String]) {
    if args.count >= 5, args[1] == hostFlag, args[3] == "--",
       URL(fileURLWithPath: args[0]).lastPathComponent == "HeyMa" {
        return (args[0], Array(args[4...]))
    }
    return (nil, args)
}

private var hostedChild: pid_t = 0
private var hostPendingSignal: Int32 = 0
private var hostSignalSources: [DispatchSourceSignal] = []

/// `HeyMa --host LABEL -- PROGRAM [ARGS...]`: run PROGRAM as a child, forward
/// launchd's signals to it and exit with its status. Never starts AppKit.
private func runHost(_ args: [String]) -> Never {
    guard args.count >= 5, args[1] == hostFlag, args[3] == "--" else {
        fputs("usage: HeyMa --host LABEL -- PROGRAM [ARGS...]\n", stderr)
        exit(64)
    }
    let label = args[2]
    let argv = Array(args[4...])
    // Forward launchd's signals on a serial queue. A signal that lands before the
    // child exists is held and forwarded the moment it does (or ends the host if the
    // spawn fails). Sources are registered before SIG_IGN so no signal is dropped.
    let signals = DispatchQueue(label: "sh.delo.heyma.host.signals")
    for sig in [SIGTERM, SIGINT, SIGHUP, SIGQUIT, SIGUSR1, SIGUSR2] {
        let source = DispatchSource.makeSignalSource(signal: sig, queue: signals)
        source.setEventHandler {
            if hostedChild > 0 { kill(hostedChild, sig) } else { hostPendingSignal = sig }
        }
        source.resume()
        hostSignalSources.append(source)
    }
    signals.sync {} // the sources are armed
    for sig in [SIGTERM, SIGINT, SIGHUP, SIGQUIT, SIGUSR1, SIGUSR2] { signal(sig, SIG_IGN) }
    var attr: posix_spawnattr_t? = nil
    posix_spawnattr_init(&attr)
    var everything = sigset_t(); sigfillset(&everything)
    var nothing = sigset_t(); sigemptyset(&nothing)
    posix_spawnattr_setsigdefault(&attr, &everything)
    posix_spawnattr_setsigmask(&attr, &nothing)
    posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK))
    let cargs: [UnsafeMutablePointer<CChar>?] = argv.map { strdup($0) } + [nil]
    var pid: pid_t = 0
    // Same lookup launchd uses for ProgramArguments without a Program key.
    let rc = posix_spawnp(&pid, argv[0], nil, &attr, cargs, environ)
    posix_spawnattr_destroy(&attr)
    guard rc == 0 else {
        fputs("heyma host \(label): cannot start \(argv[0]): \(String(cString: strerror(rc)))\n", stderr)
        exit(127)
    }
    signals.sync {
        hostedChild = pid
        if hostPendingSignal != 0 { kill(pid, hostPendingSignal) }
    }
    fputs("heyma host \(label): pid \(pid) runs as HeyMa (\(argv[0]))\n", stderr)
    var status: Int32 = 0
    while waitpid(pid, &status, 0) < 0 {
        if errno != EINTR { exit(1) }
    }
    let signalled = status & 0x7f
    exit(signalled == 0 ? (status >> 8) & 0xff : 128 + signalled)
}

/// Owns the helper agents' ProgramArguments. Every other key in the plist (brew's
/// log paths, LimitLoadToSessionType, KeepAlive...) is preserved byte-for-value.
private final class HelperHost {
    struct Change { let label: String; let url: URL; let original: Data; let updated: Data }

    /// `HeyMa --release-helpers` stamps this before it releases. A HeyMa launched
    /// before the stamp (the copy the cask is about to quit and delete) stops
    /// adopting, so it cannot re-wrap the agents to a bundle that is going away.
    static let releasedAtKey = "helpersReleasedAt"
    static let launchedAt = Date()
    static var releasedSinceLaunch: Bool {
        guard let stamp = UserDefaults.standard.object(forKey: releasedAtKey) as? Date else { return false }
        return stamp > launchedAt
    }

    static var enabled: Bool {
        if (ProcessInfo.processInfo.environment["HEYMA_HOST_HELPERS"] ?? "").lowercased() == "off" { return false }
        if UserDefaults.standard.object(forKey: hostHelpersKey) != nil {
            return UserDefaults.standard.bool(forKey: hostHelpersKey)
        }
        return true
    }

    /// The executable launchd should start, or nil when this copy is not a stable
    /// install (run from a build dir, a disk image or a Gatekeeper translocation).
    static func installedExecutable() -> String? {
        guard Bundle.main.bundleURL.pathExtension == "app",
              let path = Bundle.main.executableURL?.resolvingSymlinksInPath().path else { return nil }
        for unstable in ["/AppTranslocation/", "/Volumes/", "/private/tmp/", "/private/var/folders/", "/.Trash/"]
            where path.contains(unstable) {
            return nil
        }
        return FileManager.default.isExecutableFile(atPath: path) ? path : nil
    }

    private static func url(_ label: String) -> URL {
        home.appendingPathComponent("Library/LaunchAgents/\(label).plist")
    }

    enum Goal { case host(String?), release }

    /// Plists whose ProgramArguments must change. `.release` hands every agent back
    /// to its bare program. `.host(me)` adopts an agent for `me`, but leaves one that
    /// another existing HeyMa copy already hosts (two copies must not take turns
    /// restarting it), and with `me == nil` (an unstable copy) only releases agents
    /// whose host binary is gone. Reads only; cheap enough for the main thread.
    static func plan(_ goal: Goal) -> [Change] {
        hostedHelperLabels.compactMap { label in
            let url = url(label)
            guard let data = try? Data(contentsOf: url),
                  let plist = try? PropertyListSerialization.propertyList(from: data, format: nil),
                  let before = plist as? [String: Any],
                  let current = before["ProgramArguments"] as? [String], !current.isEmpty else { return nil }
            var properties = before
            let (wrapper, argv) = unwrapHosted(current)
            guard !argv.isEmpty else { return nil }
            var host: String?
            switch goal {
            case .release: host = nil
            case .host(let me):
                if let wrapper = wrapper, wrapper != me, FileManager.default.isExecutableFile(atPath: wrapper) {
                    return nil // a valid copy hosts it already
                }
                guard me != nil || wrapper != nil else { return nil } // unstable copy, bare agent
                host = me
            }
            var associated = (properties["AssociatedBundleIdentifiers"] as? [String]) ?? []
            if let host = host {
                properties["ProgramArguments"] = [host, hostFlag, label, "--"] + argv
                if !associated.contains(heymaBundleID) { associated.append(heymaBundleID) }
            } else {
                properties["ProgramArguments"] = argv
                associated.removeAll { $0 == heymaBundleID }
            }
            if associated.isEmpty { properties.removeValue(forKey: "AssociatedBundleIdentifiers") }
            else { properties["AssociatedBundleIdentifiers"] = associated }
            // Compare values, never bytes: brew and launchd format plists differently,
            // and a byte compare would rewrite (and restart) the helper every pass.
            guard !NSDictionary(dictionary: before).isEqual(to: properties),
                  let updated = try? PropertyListSerialization.data(fromPropertyList: properties, format: .xml, options: 0)
            else { return nil }
            return Change(label: label, url: url, original: data, updated: updated)
        }
    }

    @discardableResult
    private static func launchctl(_ args: [String]) -> Int32 {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        process.arguments = args
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        guard (try? process.run()) != nil else { return -1 }
        process.waitUntilExit()
        return process.terminationStatus
    }

    private static func bootstrap(_ domain: String, _ url: URL) -> Bool {
        // A job that was just booted out can still be tearing down; retry briefly.
        for attempt in 0..<5 {
            if launchctl(["bootstrap", domain, url.path]) == 0 { return true }
            Thread.sleep(forTimeInterval: 0.4 * Double(attempt + 1))
        }
        return false
    }

    /// Write each change and reload its job if launchd has it loaded (the new
    /// ProgramArguments only apply on load). A reload that fails puts the previous
    /// plist back and reloads that, so a helper is never left unloaded. Returns the
    /// labels that could not be changed.
    static func apply(_ changes: [Change], stillWanted: () -> Bool = { true }) -> [String] {
        let domain = "gui/\(getuid())"
        var failures: [String] = []
        for change in changes {
            guard stillWanted() else { break }
            let loaded = launchctl(["print", "\(domain)/\(change.label)"]) == 0
            guard (try? change.updated.write(to: change.url, options: .atomic)) != nil else {
                failures.append(change.label); continue
            }
            guard loaded else { continue }
            launchctl(["bootout", "\(domain)/\(change.label)"])
            if !bootstrap(domain, change.url) {
                try? change.original.write(to: change.url, options: .atomic)
                _ = bootstrap(domain, change.url)
                failures.append(change.label)
            }
        }
        return failures
    }
}

private final class AppController: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let cli = VinylCLI()
    private var item: NSStatusItem!
    private var window: NSWindow!
    private var stateLabel = NSTextField(labelWithString: "Checking client…")
    private var detailLabel = NSTextField(wrappingLabelWithString: "")
    private var versionLabel = NSTextField(labelWithString: "")
    private var serverField = NSTextField()
    private var pairingLabel = NSTextField(labelWithString: "")
    private var hotkeyCheckbox = NSButton(checkboxWithTitle: "Use Control–Option–D to toggle dictation", target: nil, action: nil)
    private var loginCheckbox = NSButton(checkboxWithTitle: "Open HeyMa at login", target: nil, action: nil)
    private let toggleAgent = LaunchAgentClient(label: loginLabel)
    private var saveButton = NSButton(title: "Save server", target: nil, action: nil)
    // Section model (same as the Linux tray, components/heyma-shell model.MENU):
    // top Dictation toggle, then Wax, Vinyl, Phonograph sections, then Settings and Quit.
    private var dictationItem = NSMenuItem(title: "Start dictation", action: nil, keyEquivalent: "")
    private var cancelItem = NSMenuItem(title: "Cancel dictation", action: nil, keyEquivalent: "")
    private var menuState = NSMenuItem(title: "Checking client…", action: nil, keyEquivalent: "")
    private var vinylConnectedItem = NSMenuItem(title: "Connected: …", action: nil, keyEquivalent: "")
    private var vinylServerDownItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private var vinylServerHintItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private var vinylRestartHintItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private var vinylRestartItem = NSMenuItem(title: "Restart client", action: nil, keyEquivalent: "")
    private var phonographStatusItem = NSMenuItem(title: "Checking…", action: nil, keyEquivalent: "")
    private var phonographHealth = "checking…"
    private var phonographTimer: Timer?
    private var flashToken = 0
    /// Endpoint the running client dictates against (status field `server`; client 0.5.0
    /// has no such field, so this falls back to client.json and `endpointFromStatus` is false).
    private var runningServer = ""
    private var serverReachableFlag: Bool?
    private var endpointFromStatus = false
    private var timer: Timer?
    private var hostTimer: Timer?
    private var hostFailed = Set<String>()
    /// A user command (start/stop/cancel, save, restart) is in flight. Only this gates presses.
    private var busy = false
    /// The 3 s status poll is in flight. Separate from `busy` so a press during a poll
    /// is queued behind it on the CLI queue instead of being refused as "busy".
    private var polling = false
    private var listening = false
    private var reachable = false
    private var lastError = ""
    private var trace = ""
    /// Status says the server cannot be reached: an explicit `server_reachable: false`,
    /// or the client's own connect failure. The client prefixes EVERY start failure with
    /// `client start HOST:PORT:` (server busy, bad token, microphone/PortAudio too), so the
    /// prefix alone is not evidence; only socket-level connect errors count.
    private var serverDown: Bool {
        if let flag = serverReachableFlag { return !flag }
        return isConnectFailure(lastError)
    }
    private var hotkeyRef: EventHotKeyRef?
    private var hotkeyHandler: EventHandlerRef?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        installMenu()
        buildWindow()
        installHotkeyHandler()
        if UserDefaults.standard.bool(forKey: hotkeyKey) { configureHotkey(true) }
        if !CommandLine.arguments.contains("--background") &&
            (!UserDefaults.standard.bool(forKey: settingsKey) || CommandLine.arguments.contains("--settings")) {
            showSettings()
        }
        refresh()
        timer = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in self?.refresh() }
        _ = HelperHost.launchedAt // stamp launch time now, not at first use
        // Adopt the helper agents now and keep them adopted: `brew services restart`
        // and the direct installer rewrite their plists to the bare interpreter.
        DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in self?.hostHelpers() }
        hostTimer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in self?.hostHelpers() }
        if phonographEnabled {
            checkPhonograph()
            phonographTimer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in self?.checkPhonograph() }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showSettings()
        return true
    }
    func windowWillClose(_ notification: Notification) { NSApp.setActivationPolicy(.accessory) }

    private func installMenu() {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "HeyMa idle")
        // Every menu below sets autoenablesItems = false: otherwise AppKit re-enables any
        // item with a target and the isEnabled gating in updateUI() is silently ignored.
        let menu = NSMenu()
        menu.autoenablesItems = false
        menuState.isEnabled = false
        menu.addItem(menuState)
        menu.addItem(.separator())

        // Top toggle. One item (as on Linux): Start dictation / Stop dictation.
        dictationItem.target = self; dictationItem.action = #selector(toggleDictationAction)
        menu.addItem(dictationItem)
        menu.addItem(.separator())

        // Wax section: filled by the Voice Memos bridge (S6, HEYMA-35).
        let wax = waxSectionItems()
        if !wax.isEmpty {
            let parent = NSMenuItem(title: "Wax", action: nil, keyEquivalent: "")
            let submenu = NSMenu(title: "Wax")
            submenu.autoenablesItems = false
            wax.forEach { submenu.addItem($0) }
            parent.submenu = submenu
            menu.addItem(parent)
        }

        // Vinyl section.
        let vinyl = NSMenu(title: "Vinyl")
        vinyl.autoenablesItems = false
        for row in [vinylConnectedItem, vinylServerDownItem, vinylServerHintItem, vinylRestartHintItem] { row.isEnabled = false; vinyl.addItem(row) }
        vinylRestartItem.target = self; vinylRestartItem.action = #selector(restartClient)
        vinyl.addItem(vinylRestartItem)
        vinyl.addItem(.separator())
        cancelItem.target = self; cancelItem.action = #selector(cancel)
        vinyl.addItem(cancelItem)
        vinyl.addItem(withTitle: "Copy trace reference", action: #selector(copyTrace), keyEquivalent: "").target = self
        vinyl.addItem(withTitle: "Open client log", action: #selector(openLog), keyEquivalent: "").target = self
        let vinylParent = NSMenuItem(title: "Vinyl", action: nil, keyEquivalent: "")
        vinylParent.submenu = vinyl
        menu.addItem(vinylParent)

        // Phonograph section: nothing installs on a client; it is a hosted URL.
        if phonographEnabled {
            let phonograph = NSMenu(title: "Phonograph")
            phonograph.autoenablesItems = false
            phonographStatusItem.isEnabled = false
            phonograph.addItem(phonographStatusItem)
            phonograph.addItem(withTitle: "Open Phonograph", action: #selector(openPhonograph), keyEquivalent: "").target = self
            let parent = NSMenuItem(title: "Phonograph", action: nil, keyEquivalent: "")
            parent.submenu = phonograph
            menu.addItem(parent)
        }

        menu.addItem(.separator())
        menu.addItem(withTitle: "Settings…", action: #selector(showSettingsAction), keyEquivalent: ",").target = self
        menu.addItem(withTitle: "Quit HeyMa", action: #selector(quit), keyEquivalent: "q").target = self
        item.menu = menu
        updateUI()
    }

    /// The Wax section's rows. Empty until the Voice Memos bridge (S6, HEYMA-35) lands;
    /// an empty list adds no menu item, so there is never a dead entry.
    private func waxSectionItems() -> [NSMenuItem] { [] }

    private func checkPhonograph() {
        guard let url = URL(string: phonographURL + "/healthz") else { phonographHealth = "bad URL"; return }
        var request = URLRequest(url: url)
        request.timeoutInterval = 4
        request.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: request) { [weak self] _, response, error in
            let health: String
            if let http = response as? HTTPURLResponse { health = (200..<300).contains(http.statusCode) ? "healthy" : "HTTP \(http.statusCode)" }
            else { health = "unreachable" }
            DispatchQueue.main.async { self?.phonographHealth = health; self?.updateUI() }
        }.resume()
    }

    private func label(_ text: String, size: CGFloat = 13, color: NSColor = .secondaryLabelColor) -> NSTextField {
        let view = NSTextField(wrappingLabelWithString: text)
        view.font = .systemFont(ofSize: size)
        view.textColor = color
        return view
    }

    private func heading(_ text: String) -> NSTextField {
        let view = label(text, size: 13, color: .labelColor)
        view.font = .systemFont(ofSize: 13, weight: .semibold)
        return view
    }

    private func row(_ views: [NSView], spacing: CGFloat = 12) -> NSStackView {
        let stack = NSStackView(views: views)
        stack.orientation = .horizontal
        stack.alignment = .centerY
        stack.spacing = spacing
        return stack
    }

    private func buildWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 510, height: 610),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        // Programmatic NSWindows otherwise release themselves on close; retain
        // this reusable settings window for menu/Dock reopen throughout the app.
        window.isReleasedWhenClosed = false
        window.title = "HeyMa"
        window.minSize = NSSize(width: 440, height: 550)
        window.delegate = self
        window.center()
        let scroll = NSScrollView(frame: window.contentView!.bounds)
        scroll.autoresizingMask = [.width, .height]
        scroll.hasVerticalScroller = true
        scroll.drawsBackground = false
        window.contentView = scroll
        let content = FlippedDocumentView(frame: NSRect(x: 0, y: 0, width: 510, height: 610))
        content.translatesAutoresizingMaskIntoConstraints = false
        scroll.documentView = content
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 26),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -26),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 22),
            stack.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -22),
            content.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            content.heightAnchor.constraint(greaterThanOrEqualTo: scroll.contentView.heightAnchor)
        ])
        let logoCard = NSView()
        logoCard.wantsLayer = true
        logoCard.layer?.backgroundColor = NSColor(calibratedRed: 0.17, green: 0.12, blue: 0.11, alpha: 1).cgColor
        logoCard.layer?.cornerRadius = 14
        logoCard.translatesAutoresizingMaskIntoConstraints = false
        let logo = NSImageView()
        logo.image = Bundle.main.url(forResource: "heyma-logo", withExtension: "png")
            .flatMap { NSImage(contentsOf: $0) }
        logo.imageScaling = .scaleProportionallyUpOrDown
        logo.translatesAutoresizingMaskIntoConstraints = false
        logoCard.addSubview(logo)
        stack.addArrangedSubview(logoCard)
        NSLayoutConstraint.activate([
            logoCard.widthAnchor.constraint(equalTo: stack.widthAnchor),
            logoCard.heightAnchor.constraint(equalToConstant: 148),
            logo.centerXAnchor.constraint(equalTo: logoCard.centerXAnchor),
            logo.centerYAnchor.constraint(equalTo: logoCard.centerYAnchor),
            logo.widthAnchor.constraint(equalToConstant: 180),
            logo.heightAnchor.constraint(equalToConstant: 120)
        ])
        stack.addArrangedSubview(label("Vinyl Dictation", size: 13))
        stack.setCustomSpacing(24, after: stack.arrangedSubviews.last!)
        stateLabel.font = .systemFont(ofSize: 17, weight: .medium)
        stack.addArrangedSubview(stateLabel)
        detailLabel.textColor = .secondaryLabelColor
        stack.addArrangedSubview(detailLabel)
        stack.addArrangedSubview(heading("CLIENT"))
        versionLabel.textColor = .secondaryLabelColor
        stack.addArrangedSubview(versionLabel)
        serverField.placeholderString = "server.example.com:7733"
        serverField.stringValue = endpoint()
        serverField.setContentHuggingPriority(.defaultLow, for: .horizontal)
        serverField.widthAnchor.constraint(greaterThanOrEqualToConstant: 250).isActive = true
        saveButton.target = self; saveButton.action = #selector(saveServer)
        stack.addArrangedSubview(row([serverField, saveButton]))
        stack.addArrangedSubview(label("Server hostname and port. Saving applies on the next client restart; it never interrupts dictation. Restart the existing Vinyl LaunchAgent after finishing your session."))
        stack.addArrangedSubview(pairingLabel)
        stack.setCustomSpacing(24, after: stack.arrangedSubviews.last!)
        stack.addArrangedSubview(heading("SHORTCUTS & STARTUP"))
        hotkeyCheckbox.target = self; hotkeyCheckbox.action = #selector(toggleHotkey)
        hotkeyCheckbox.state = UserDefaults.standard.bool(forKey: hotkeyKey) ? .on : .off
        stack.addArrangedSubview(hotkeyCheckbox)
        stack.addArrangedSubview(label("Or bind ~/.local/bin/vinyl-toggle in Raycast, skhd, BetterTouchTool or Shortcuts. The native shortcut does not require Accessibility permission."))
        loginCheckbox.target = self; loginCheckbox.action = #selector(toggleLogin)
        toggleAgent.prepareCheckbox(loginCheckbox)
        stack.addArrangedSubview(loginCheckbox)
        stack.setCustomSpacing(24, after: stack.arrangedSubviews.last!)
        stack.addArrangedSubview(heading("PERMISSIONS"))
        stack.addArrangedSubview(label("HeyMa runs the Vinyl client and server, so macOS asks for Microphone and Accessibility (typing through System Events) in HeyMa's name and lists HeyMa, not Python. The grants survive Python upgrades. Older python3.x entries in System Settings are unused and can be removed."))
        let microphone = NSButton(title: "Microphone settings", target: self, action: #selector(openMicrophone))
        let accessibility = NSButton(title: "Accessibility settings", target: self, action: #selector(openAccessibility))
        stack.addArrangedSubview(row([microphone, accessibility]))
        stack.setCustomSpacing(24, after: stack.arrangedSubviews.last!)
        stack.addArrangedSubview(heading("WORDS & REWRITES"))
        stack.addArrangedSubview(label("Dictionary corrections run on the server, not this Mac. Manage shared terms with wax dict on the server. Vinyl-only rewrite rules also run where decoding happens; this client does not edit either set."))
    }

    private func showSettings() {
        UserDefaults.standard.set(true, forKey: settingsKey)
        NSApp.setActivationPolicy(.regular)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func refresh() {
        guard !polling, !busy else { return }
        polling = true
        cli.submit(["status"], timeout: 5) { [weak self] result in
            guard let self = self else { return }
            self.polling = false
            switch result {
            case .failure(let error): self.reachable = false; self.listening = false; self.lastError = error.localizedDescription
            case .success(let response):
                // Never use the CLI's stale mirror fallback (exit 1) as live proof.
                if response.code != 0 { self.reachable = false; self.listening = false
                    self.lastError = "Client unavailable (status exit \(response.code)). Open the log or run vinyl doctor." }
                else if let data = response.output.data(using: .utf8),
                        let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                        let state = object["state"] as? String, ["idle", "listening"].contains(state) {
                    self.reachable = true; self.listening = state == "listening"
                    self.lastError = object["last_error"] as? String ?? ""
                    self.trace = object["trace_ref"] as? String ?? ""
                    if let server = object["server"] as? String, !server.isEmpty {
                        self.runningServer = server; self.endpointFromStatus = true
                    } else { self.runningServer = endpoint(); self.endpointFromStatus = false }
                    // Forward-compatible: a client that says its server is unreachable.
                    self.serverReachableFlag = object["server_reachable"] as? Bool
                } else { self.reachable = false; self.listening = false; self.lastError = ClientError.malformedStatus.localizedDescription }
            }
            self.updateUI()
        }
    }

    private func updateUI() {
        let symbol = !reachable || !lastError.isEmpty ? "exclamationmark.circle" : listening ? "mic.fill" : "waveform"
        item?.button?.image = NSImage(systemSymbolName: symbol, accessibilityDescription: "HeyMa \(listening ? "listening" : reachable ? "idle" : "unavailable")")
        let status = !reachable ? "Client unavailable" : listening ? "Listening" : lastError.isEmpty ? "Ready to dictate" : "Client reported an error"
        menuState.title = "HeyMa · \(status)"
        stateLabel.stringValue = status
        detailLabel.stringValue = lastError.isEmpty ? (trace.isEmpty ? "No recent trace" : "Trace: \(trace)") : lastError
        versionLabel.stringValue = "HeyMa \(heymaVersion()) · installed Vinyl \(installedVersion())"
        pairingLabel.stringValue = pairedMarker() ? "Pairing file present (connection not verified)" : "Pairing file missing. Copy the server token to ~/.config/vinyl/token."
        dictationItem.title = listening ? "Stop dictation" : "Start dictation"
        dictationItem.isEnabled = reachable && !busy
        cancelItem.isEnabled = reachable && listening && !busy

        // Vinyl section: the endpoint the running client uses, a restart hint when
        // client.json names another one, and a server-down line.
        let configured = endpoint()
        let running = runningServer.isEmpty ? configured : runningServer
        let mismatch = reachable && !configured.isEmpty && !running.isEmpty && configured != running
        let down = reachable && serverDown
        // Never "Connected: X" directly above "Server unreachable: X".
        vinylConnectedItem.title = !reachable ? "Client not running"
            : running.isEmpty ? "Connected: no server configured"
            : down ? "Server: \(running)" : "Connected: \(running)"
        vinylRestartHintItem.title = "Restart the client to use \(configured)"
        vinylRestartHintItem.isHidden = !mismatch
        vinylRestartItem.isHidden = !mismatch
        vinylRestartItem.isEnabled = mismatch && !listening && !busy
        vinylServerDownItem.title = "Server unreachable\(running.isEmpty ? "" : ": \(running)")"
        vinylServerDownItem.isHidden = !down
        let hint = serverDownHint(server: running, lastError: lastError)
        vinylServerHintItem.title = hint
        vinylServerHintItem.isHidden = !down
        if down { detailLabel.stringValue = "\(lastError)\n\(hint)" }
        phonographStatusItem.title = "\(phonographURL.replacingOccurrences(of: "https://", with: "")): \(phonographHealth)"
        saveButton.isEnabled = !listening && !busy
    }

    private func action(_ name: String, timeout: TimeInterval = 12) {
        guard reachable, !busy else { return }
        busy = true; updateUI()
        cli.submit([name], timeout: timeout) { [weak self] result in
            guard let self = self else { return }
            self.busy = false
            switch result {
            case .failure(let error): self.lastError = error.localizedDescription
            case .success(let output):
                if output.code != 0 { self.lastError = "\(name) failed: \(output.detail)" }
                else if let data = output.output.data(using: .utf8),
                        let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                    self.lastError = body["last_error"] as? String ?? ""
                    self.trace = body["trace_ref"] as? String ?? self.trace
                    self.listening = (body["state"] as? String) == "listening"
                } else { self.lastError = "\(name) returned invalid status. Check the log." }
            }
            self.updateUI()
            self.refresh()
        }
    }

    private func alert(_ message: String) {
        let panel = NSAlert()
        panel.messageText = "HeyMa"
        panel.informativeText = message
        panel.alertStyle = .warning
        panel.runModal()
    }

    @objc private func toggleDictationAction() { toggleDictation() }
    @objc private func cancel() { action("cancel", timeout: 18) }
    @objc private func showSettingsAction() { showSettings() }
    @objc private func quit() { NSApp.terminate(nil) }
    @objc private func openLog() {
        let path = home.appendingPathComponent(".local/state/vinyl/client.log")
        if FileManager.default.fileExists(atPath: path.path) { NSWorkspace.shared.open(path) }
        else { alert("No client log yet at \(path.path). Start the Vinyl client or run vinyl doctor.") }
    }
    @objc private func copyTrace() {
        guard !trace.isEmpty else { alert("No trace reference is available from the live client yet. Start a dictation first."); return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(trace, forType: .string)
    }
    @objc private func openPhonograph() {
        if let url = URL(string: phonographURL) { NSWorkspace.shared.open(url) }
    }
    /// Run the helper agents under HeyMa's identity (or hand them back when the
    /// `hostHelpers` default is false). Reloading a helper restarts it, so this waits
    /// for a moment with no dictation and no user command in flight.
    private func hostHelpers() {
        if HelperHost.releasedSinceLaunch { return } // being uninstalled; see releasedAtKey
        let goal: HelperHost.Goal = HelperHost.enabled ? .host(HelperHost.installedExecutable()) : .release
        let changes = HelperHost.plan(goal).filter { !hostFailed.contains($0.label) }
        guard !changes.isEmpty, !listening, !busy, !polling else { return }
        busy = true; updateUI()
        var failed: [String] = []
        cli.work({ failed = HelperHost.apply(changes, stillWanted: { !HelperHost.releasedSinceLaunch }) }) { [weak self] _ in
            guard let self = self else { return }
            self.busy = false
            // A helper that will not reload is not retried every minute (each try
            // restarts it); the next HeyMa launch tries again.
            self.hostFailed.formUnion(failed)
            if !failed.isEmpty {
                self.lastError = "Could not run \(failed.joined(separator: ", ")) under HeyMa; left as before."
            }
            self.updateUI()
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.refresh() }
        }
    }

    @objc private func restartClient() {
        // Same command a person would run; never while dictating (kickstart -k kills the session).
        guard reachable, !listening, !busy else { return }
        busy = true; updateUI()
        cli.work({ [cli] in
            let result = try cli.runURL(URL(fileURLWithPath: "/bin/launchctl"),
                                        ["kickstart", "-k", "gui/\(getuid())/\(clientLabel)"], timeout: 15)
            guard result.code == 0 else { throw ClientError.failed("Could not restart the client: \(result.detail)") }
        }) { [weak self] result in
            guard let self = self else { return }
            self.busy = false
            if case .failure(let error) = result { self.lastError = error.localizedDescription }
            else { self.lastError = ""; self.runningServer = ""; self.endpointFromStatus = false }
            self.updateUI()
            // The restarted client needs a moment to answer on its socket.
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.refresh() }
        }
    }
    @objc private func openMicrophone() { openSettings("Privacy_Microphone") }
    @objc private func openAccessibility() { openSettings("Privacy_Accessibility") }
    private func openSettings(_ pane: String) {
        guard let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(pane)") else { return }
        NSWorkspace.shared.open(url)
    }

    @objc private func saveServer() {
        guard let server = validatedEndpoint(serverField.stringValue) else {
            alert("Enter a DNS hostname and port, for example big-chungus.burro-salmon.ts.net:7733 (port 1–65535).")
            return
        }
        guard !busy else { return }
        busy = true; updateUI()
        cli.work({ [cli] in
            // Persist only: an external hotkey can start a session at any time,
            // so a status check cannot make launchctl kickstart -k safe here.
            // Saving also remains available when the client needs repair.
            let saved = try cli.run(["setup", "--server", server, "--no-enable"], timeout: 15)
            guard saved.code == 0 else { throw ClientError.failed("Could not save server: \(saved.detail)") }
        }) { [weak self] result in
            guard let self = self else { return }
            self.busy = false
            switch result {
            case .success:
                self.serverField.stringValue = server; self.lastError = ""
                self.alert("Server saved for the next client restart. Finish any dictation, then restart the existing Vinyl LaunchAgent to apply it. The running session was not interrupted.")
            case .failure(let error): self.lastError = error.localizedDescription; self.alert(self.lastError)
            }
            self.updateUI(); self.refresh()
        }
    }

    private func installHotkeyHandler() {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let handler: EventHandlerUPP = { _, event, context in
            guard let event = event, let context = context else { return noErr }
            var id = EventHotKeyID()
            let result = GetEventParameter(event, EventParamName(kEventParamDirectObject),
                                           EventParamType(typeEventHotKeyID), nil,
                                           MemoryLayout<EventHotKeyID>.size, nil, &id)
            if result == noErr && id.id == 1 {
                let app = Unmanaged<AppController>.fromOpaque(context).takeUnretainedValue()
                DispatchQueue.main.async { app.toggleDictation() }
            }
            return noErr
        }
        let context = UnsafeMutableRawPointer(Unmanaged.passUnretained(self).toOpaque())
        InstallEventHandler(GetApplicationEventTarget(), handler, 1, &spec, context, &hotkeyHandler)
    }

    private func configureHotkey(_ enable: Bool) {
        if let ref = hotkeyRef { UnregisterEventHotKey(ref); hotkeyRef = nil }
        guard enable else { hotkeyCheckbox.state = .off; UserDefaults.standard.set(false, forKey: hotkeyKey); return }
        let id = EventHotKeyID(signature: 0x484D4150, id: 1)
        let result = RegisterEventHotKey(UInt32(kVK_ANSI_D), UInt32(controlKey | optionKey), id,
                                        GetApplicationEventTarget(), 0, &hotkeyRef)
        if result == noErr { hotkeyCheckbox.state = .on; UserDefaults.standard.set(true, forKey: hotkeyKey) }
        else { hotkeyCheckbox.state = .off; UserDefaults.standard.set(false, forKey: hotkeyKey)
            alert("Control–Option–D could not be registered (macOS code \(result)). Another app may own that shortcut.") }
    }
    private func toggleDictation() {
        guard reachable, !busy else {
            // The press is dropped. Never silently: beep and flash the status item.
            pressFeedback(reachable ? "busy" : "offline")
            return
        }
        action(listening ? "stop" : "start", timeout: listening ? 55 : 18)
    }

    /// Hotkey press that cannot be honoured (Vinyl story 2.7B): audible and visible.
    private func pressFeedback(_ reason: String) {
        NSSound.beep()
        flashToken += 1
        let token = flashToken
        item?.button?.title = " \(reason)"
        item?.button?.image = NSImage(systemSymbolName: "exclamationmark.circle", accessibilityDescription: "HeyMa \(reason)")
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.6) { [weak self] in
            guard let self = self, self.flashToken == token else { return }
            self.item?.button?.title = ""
            self.updateUI()
        }
    }
    @objc private func toggleHotkey() { configureHotkey(hotkeyCheckbox.state == .on) }

    @objc private func toggleLogin() {
        let enable = loginCheckbox.state == .on
        cli.work({ try self.toggleAgent.toggle(enable: enable) }) { [weak self] result in
            guard let self = self else { return }
            if case .failure(let error) = result {
                self.loginCheckbox.state = enable ? .off : .on
                self.alert(error.localizedDescription)
            }
        }
    }
}

// Headless modes run before AppKit: launchd's helper host, and the cask's
// uninstall hook that hands the helpers back to their bare programs.
if CommandLine.arguments.count > 1 && CommandLine.arguments[1] == hostFlag {
    runHost(CommandLine.arguments)
}
if CommandLine.arguments.count > 1 && CommandLine.arguments[1] == releaseFlag {
    UserDefaults.standard.set(Date(), forKey: HelperHost.releasedAtKey)
    UserDefaults.standard.synchronize()
    let failed = HelperHost.apply(HelperHost.plan(.release))
    if failed.isEmpty { exit(0) }
    fputs("could not release \(failed.joined(separator: ", "))\n", stderr); exit(1)
}

let application = NSApplication.shared
private let controller = AppController() // retain the delegate for the lifetime of the process
application.delegate = controller
application.run()
