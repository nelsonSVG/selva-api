import Cocoa
import WebKit

// Selva API — native shell + self-installing local service manager.
//
// Goals:
//   - Double-click install: no terminal required. The app ships the
//     selva-api server files and a self-contained Python runtime.
//   - Always up: a per-user LaunchAgent (KeepAlive) runs server.py on
//     127.0.0.1:8768. Opening the app also starts it if it is not running.
//   - "Iniciar al iniciar sesión" (default on): the agent lives in
//     ~/Library/LaunchAgents and starts at login. When turned off, the
//     plist is kept in Application Support and only bootstrapped when the
//     app is opened (it still stays up until logout/reboot).
//   - Health polling with backoff and a working Retry button.

private let panelURLString = "http://127.0.0.1:8768"
private let healthURLString = "http://127.0.0.1:8768/health"
private let portString = "8768"
private let serviceLabel = "com.svgvisual.selva-api"

private struct ServiceError: Error, CustomStringConvertible {
    let description: String
}

final class ServiceManager {
    static let shared = ServiceManager()

    private let fm = FileManager.default
    private var home: URL { fm.homeDirectoryForCurrentUser }
    private var appSupport: URL { home.appendingPathComponent("Library/Application Support/Selva API", isDirectory: true) }
    private var installDir: URL { appSupport.appendingPathComponent("selva-api", isDirectory: true) }
    private var dataDir: URL { home.appendingPathComponent(".config/svgvisual/selva/data", isDirectory: true) }
    private var logPath: String { dataDir.appendingPathComponent("selva-api.log").path }
    private var launchAgentsDir: URL { home.appendingPathComponent("Library/LaunchAgents", isDirectory: true) }
    private var activePlist: URL { launchAgentsDir.appendingPathComponent("\(serviceLabel).plist") }
    private var inactivePlist: URL { appSupport.appendingPathComponent("\(serviceLabel).plist") }

    private init() {}

    // MARK: - Public state

    /// True when the service is registered to start at login.
    func autoStartEnabled() -> Bool {
        if fm.fileExists(atPath: activePlist.path) { return true }
        if fm.fileExists(atPath: inactivePlist.path) { return false }
        return true // first run defaults to on
    }

    /// Installs/updates server files, writes the LaunchAgent and starts it.
    /// Safe to call on every app launch. Runs blocking work; call off main.
    func ensureRunning() -> String? {
        do {
            let filesChanged = try installFiles()
            let python = try findPython()
            let plistData = try makePlist(python: python)
            let enabled = autoStartEnabled()
            let target = enabled ? activePlist : inactivePlist

            try fm.createDirectory(at: launchAgentsDir, withIntermediateDirectories: true)
            var plistChanged = true
            if let existing = try? Data(contentsOf: target), existing == plistData {
                plistChanged = false
            }
            if plistChanged {
                try writeFile(target, data: plistData, mode: 0o600)
            }
            if enabled {
                if fm.fileExists(atPath: inactivePlist.path) {
                    try? fm.removeItem(at: inactivePlist)
                }
            } else if fm.fileExists(atPath: activePlist.path) {
                try? fm.removeItem(at: activePlist)
            }

            // Already healthy and nothing changed: leave the running process alone.
            if !plistChanged && !filesChanged && healthOK(timeout: 2) {
                return nil
            }

            // Restart cleanly so an updated plist (or a moved install dir) is used.
            runLaunchctl(["bootout", "gui/\(getuid())/\(serviceLabel)"], ignoreFailure: true)
            usleep(250_000)
            let bootstrap = runLaunchctl(["bootstrap", "gui/\(getuid())", target.path])
            if !bootstrap.ok {
                // Job may already be loaded in the domain; start it without
                // killing a process that may already be booting.
                let kick = runLaunchctl(["kickstart", "gui/\(getuid())/\(serviceLabel)"])
                if !kick.ok {
                    throw ServiceError(description: "No se pudo iniciar el servicio: \(bootstrap.output) \(kick.output)")
                }
            }
            // On bootstrap success RunAtLoad already started the job; a
            // kickstart -k here would kill it and trigger launchd throttle.
            return nil
        } catch {
            if let se = error as? ServiceError { return se.description }
            return error.localizedDescription
        }
    }

    /// Turns "start at login" on or off. Leaves the service running now when
    /// turning it off; only future logins skip it.
    func setAutoStart(_ enabled: Bool) -> String? {
        do {
            _ = try installFiles()
            let python = try findPython()
            let plistData = try makePlist(python: python)
            try fm.createDirectory(at: launchAgentsDir, withIntermediateDirectories: true)
            if enabled {
                try writeFile(activePlist, data: plistData, mode: 0o600)
                try? fm.removeItem(at: inactivePlist)
                runLaunchctl(["bootout", "gui/\(getuid())/\(serviceLabel)"], ignoreFailure: true)
                usleep(250_000)
                let bootstrap = runLaunchctl(["bootstrap", "gui/\(getuid())", activePlist.path])
                if !bootstrap.ok {
                    let kick = runLaunchctl(["kickstart", "gui/\(getuid())/\(serviceLabel)"])
                    if !kick.ok {
                        throw ServiceError(description: "No se pudo iniciar el servicio: \(bootstrap.output) \(kick.output)")
                    }
                }
            } else {
                // Keep the currently loaded job alive this session, but make
                // sure next login does not start it automatically.
                try writeFile(inactivePlist, data: plistData, mode: 0o600)
                if fm.fileExists(atPath: activePlist.path) {
                    try? fm.removeItem(at: activePlist)
                }
            }
            return nil
        } catch {
            if let se = error as? ServiceError { return se.description }
            return error.localizedDescription
        }
    }

    // MARK: - Files

    private func bundledProgramDir() -> URL? {
        guard let res = Bundle.main.resourceURL else { return nil }
        let dir = res.appendingPathComponent("selva-api", isDirectory: true)
        let server = dir.appendingPathComponent("server.py")
        return fm.fileExists(atPath: server.path) ? dir : nil
    }

    private func installFiles() throws -> Bool {
        var changed = false
        try fm.createDirectory(at: appSupport, withIntermediateDirectories: true,
                               attributes: [.posixPermissions: 0o700])
        try fm.createDirectory(at: installDir, withIntermediateDirectories: true,
                               attributes: [.posixPermissions: 0o700])
        try fm.createDirectory(at: dataDir, withIntermediateDirectories: true,
                               attributes: [.posixPermissions: 0o700])

        if let src = bundledProgramDir() {
            // Seed-only files are never overwritten once the user has them.
            let seedOnly: Set<String> = ["radar-findings.json"]
            let skip: Set<String> = ["catalog.json", "__pycache__"]
            let items = try fm.contentsOfDirectory(at: src, includingPropertiesForKeys: nil)
            for item in items {
                let name = item.lastPathComponent
                if skip.contains(name) || name.hasSuffix(".pyc") { continue }
                let dest = installDir.appendingPathComponent(name)
                var isDir: ObjCBool = false
                if fm.fileExists(atPath: item.path, isDirectory: &isDir), isDir.boolValue {
                    if try copyDirectory(from: item, to: dest) { changed = true }
                } else {
                    if seedOnly.contains(name) && fm.fileExists(atPath: dest.path) { continue }
                    let data = try Data(contentsOf: item)
                    if let existing = try? Data(contentsOf: dest), existing == data { continue }
                    try writeFile(dest, data: data, mode: 0o644)
                    changed = true
                }
            }
        }

        // First install: seed catalog.json from catalog.example.json.
        let catalog = installDir.appendingPathComponent("catalog.json")
        if !fm.fileExists(atPath: catalog.path) {
            let example = installDir.appendingPathComponent("catalog.example.json")
            if fm.fileExists(atPath: example.path) {
                try? fm.copyItem(at: example, to: catalog)
                try? fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: catalog.path)
            }
        }

        // Log file must exist with private permissions for launchd.
        if !fm.fileExists(atPath: logPath) {
            fm.createFile(atPath: logPath, contents: nil,
                          attributes: [.posixPermissions: 0o600])
        } else {
            try? fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: logPath)
        }
        return changed
    }

    private func copyDirectory(from src: URL, to dest: URL) throws -> Bool {
        var changed = false
        try fm.createDirectory(at: dest, withIntermediateDirectories: true)
        let items = try fm.contentsOfDirectory(at: src, includingPropertiesForKeys: nil)
        for item in items {
            let target = dest.appendingPathComponent(item.lastPathComponent)
            var isDir: ObjCBool = false
            if fm.fileExists(atPath: item.path, isDirectory: &isDir), isDir.boolValue {
                if try copyDirectory(from: item, to: target) { changed = true }
            } else {
                let data = try Data(contentsOf: item)
                if let existing = try? Data(contentsOf: target), existing == data { continue }
                try writeFile(target, data: data, mode: 0o644)
                changed = true
            }
        }
        return changed
    }

    private func writeFile(_ url: URL, data: Data, mode: Int) throws {
        try data.write(to: url, options: .atomic)
        try? fm.setAttributes([.posixPermissions: mode], ofItemAtPath: url.path)
    }

    // MARK: - Python runtime

    private func findPython() throws -> URL {
        let arch: String
        #if arch(arm64)
        arch = "arm64"
        #else
        arch = "x86_64"
        #endif
        if let res = Bundle.main.resourceURL {
            let bundled = res.appendingPathComponent("python-\(arch)/bin/python3")
            if fm.isExecutableFile(atPath: bundled.path), pythonVersionOK(bundled) {
                return bundled
            }
        }
        var candidates = [
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
        ]
        // Only use the system stub when Command Line Tools is already present,
        // otherwise invoking /usr/bin/python3 pops an installer dialog.
        if fm.fileExists(atPath: "/Library/Developer/CommandLineTools/usr/bin/python3") {
            candidates.append("/usr/bin/python3")
        }
        for candidate in candidates {
            let url = URL(fileURLWithPath: candidate)
            if fm.isExecutableFile(atPath: url.path), pythonVersionOK(url) {
                return url
            }
        }
        throw ServiceError(description: "No se encontró Python 3.10 o superior. Vuelve a descargar el instalador de Selva API.")
    }

    private func pythonVersionOK(_ url: URL) -> Bool {
        let p = Process()
        p.executableURL = url
        p.arguments = ["-c", "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"]
        p.standardOutput = Pipe()
        p.standardError = Pipe()
        do {
            try p.run()
            p.waitUntilExit()
            return p.terminationStatus == 0
        } catch {
            return false
        }
    }

    // MARK: - LaunchAgent

    private func makePlist(python: URL) throws -> Data {
        let server = installDir.appendingPathComponent("server.py").path
        let pathEnv = "\(python.deletingLastPathComponent().path):/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        let dict: [String: Any] = [
            "Label": serviceLabel,
            "ProgramArguments": [python.path, server, "--port", portString],
            "WorkingDirectory": installDir.path,
            "EnvironmentVariables": [
                "PATH": pathEnv,
                "SELVA_PORT": portString,
            ],
            "RunAtLoad": true,
            "KeepAlive": true,
            "ProcessType": "Background",
            "StandardOutPath": logPath,
            "StandardErrorPath": logPath,
        ]
        return try PropertyListSerialization.data(fromPropertyList: dict, format: .xml, options: 0)
    }

    @discardableResult
    private func runLaunchctl(_ args: [String], ignoreFailure: Bool = false) -> (ok: Bool, output: String) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        p.arguments = args
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        do {
            try p.run()
            p.waitUntilExit()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            let out = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            return (p.terminationStatus == 0 || ignoreFailure, out)
        } catch {
            return (ignoreFailure, error.localizedDescription)
        }
    }

    private func healthOK(timeout: TimeInterval) -> Bool {
        guard let url = URL(string: healthURLString) else { return false }
        var request = URLRequest(url: url, timeoutInterval: timeout)
        request.httpMethod = "GET"
        let sem = DispatchSemaphore(value: 0)
        var ok = false
        URLSession.shared.dataTask(with: request) { _, response, _ in
            ok = (response as? HTTPURLResponse)?.statusCode == 200
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + timeout + 1)
        return ok
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandler {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var retryTimer: Timer?
    private var attempts = 0
    private var loadedPanel = false
    private var lastBootstrapError: String?

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()

        let frame = NSRect(x: 0, y: 0, width: 1180, height: 780)
        window = NSWindow(
            contentRect: frame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Selva API"
        window.center()
        window.contentMinSize = NSSize(width: 860, height: 560)

        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "selvaRetry")
        webView = WKWebView(frame: frame, configuration: config)
        webView.navigationDelegate = self
        webView.autoresizingMask = [.width, .height]
        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        showStartingScreen()
        startServiceThenPoll()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        retryTimer?.invalidate()
    }

    // MARK: - Menu

    private func buildMenu() {
        let mainMenu = NSMenu()

        let appItem = NSMenuItem()
        mainMenu.addItem(appItem)
        let appMenu = NSMenu()
        appItem.submenu = appMenu

        let openPanel = NSMenuItem(title: "Abrir panel en el navegador",
                                   action: #selector(openPanelInBrowser), keyEquivalent: "")
        openPanel.target = self
        appMenu.addItem(openPanel)
        appMenu.addItem(NSMenuItem.separator())

        let autoStart = NSMenuItem(title: "Iniciar Selva API al iniciar sesión",
                                   action: #selector(toggleAutoStart(_:)), keyEquivalent: "")
        autoStart.target = self
        autoStart.state = ServiceManager.shared.autoStartEnabled() ? .on : .off
        appMenu.addItem(autoStart)
        appMenu.addItem(NSMenuItem.separator())

        appMenu.addItem(NSMenuItem(title: "Ocultar Selva API", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h"))
        let hideOthers = NSMenuItem(title: "Ocultar las demás", action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
        hideOthers.keyEquivalentModifierMask = [.command, .option]
        appMenu.addItem(hideOthers)
        appMenu.addItem(NSMenuItem(title: "Mostrar todo", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: ""))
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(NSMenuItem(title: "Salir de Selva API", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))

        NSApp.mainMenu = mainMenu
    }

    @objc private func openPanelInBrowser() {
        if let url = URL(string: panelURLString) {
            NSWorkspace.shared.open(url)
        }
    }

    @objc private func toggleAutoStart(_ sender: NSMenuItem) {
        let newValue = sender.state != .on
        sender.state = newValue ? .on : .off
        let manager = ServiceManager.shared
        DispatchQueue.global(qos: .userInitiated).async {
            let err = manager.setAutoStart(newValue)
            DispatchQueue.main.async {
                if let err = err {
                    self.presentError(err)
                }
            }
        }
    }

    // MARK: - Screens

    private func showStartingScreen() {
        let html = """
        <!doctype html><html lang="es"><head><meta charset="utf-8">
        <style>
          body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
               background:#0b1220;color:#e5edff;display:flex;align-items:center;
               justify-content:center;height:100vh;margin:0}
          .card{text-align:center;max-width:500px;padding:32px}
          .spin{width:36px;height:36px;margin:0 auto 20px;border-radius:50%;
                border:3px solid #24365e;border-top-color:#7db4ff;
                animation:s 1s linear infinite}
          @keyframes s{to{transform:rotate(360deg)}}
          h1{font-size:20px;margin:0 0 8px} p{color:#9fb2d8;line-height:1.5;margin:0}
          button{margin-top:20px;background:#2563eb;color:#fff;border:0;border-radius:8px;
                 padding:10px 18px;font-size:14px;cursor:pointer}
        </style></head><body><div class="card">
          <div class="spin"></div>
          <h1>Preparando Selva API…</h1>
          <p>La app instala y levanta el servidor local en el puerto 8768.
             No hace falta abrir Terminal.</p>
          <button id="retry">Reintentar ahora</button>
        </div><script>
          document.getElementById('retry').addEventListener('click', function(){
            window.webkit.messageHandlers.selvaRetry.postMessage('retry');
          });
        </script></body></html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    private func showErrorScreen() {
        let detail = (lastBootstrapError ?? "El servidor local no contestó en 90 segundos.")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
        let html = """
        <!doctype html><html lang="es"><head><meta charset="utf-8">
        <style>
          body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
               background:#1a0b0b;color:#ffe5e5;display:flex;align-items:center;
               justify-content:center;height:100vh;margin:0}
          .card{text-align:center;max-width:560px;padding:32px}
          h1{font-size:20px;margin:0 0 8px} p{color:#e8b4b4;line-height:1.5;margin:0 0 10px}
          code{background:#2a1212;padding:2px 6px;border-radius:4px;word-break:break-word}
          button{margin-top:20px;background:#dc2626;color:#fff;border:0;border-radius:8px;
                 padding:10px 18px;font-size:14px;cursor:pointer}
        </style></head><body><div class="card">
          <h1>Selva API no respondió</h1>
          <p id="detail"><code>\(detail)</code></p>
          <p>Revisa el registro en <code>~/.config/svgvisual/selva/data/selva-api.log</code>.
             La opción para iniciar al entrar está en el menú <b>Selva API</b>.</p>
          <button id="retry">Reintentar</button>
        </div><script>
          document.getElementById('retry').addEventListener('click', function(){
            window.webkit.messageHandlers.selvaRetry.postMessage('retry');
          });
        </script></body></html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    private func presentError(_ message: String) {
        lastBootstrapError = message
        showErrorScreen()
    }

    // MARK: - Service + health polling

    private func startServiceThenPoll() {
        attempts = 0
        loadedPanel = false
        DispatchQueue.global(qos: .userInitiated).async {
            let err = ServiceManager.shared.ensureRunning()
            DispatchQueue.main.async {
                if let err = err {
                    self.lastBootstrapError = err
                }
                self.scheduleHealthCheck(delay: 0.5)
            }
        }
    }

    private func scheduleHealthCheck(delay: TimeInterval) {
        retryTimer?.invalidate()
        retryTimer = Timer.scheduledTimer(withTimeInterval: delay, repeats: false) { [weak self] _ in
            self?.probeHealth()
        }
    }

    private func probeHealth() {
        guard let url = URL(string: healthURLString) else { return }
        var request = URLRequest(url: url, timeoutInterval: 3)
        request.httpMethod = "GET"
        URLSession.shared.dataTask(with: request) { [weak self] _, response, _ in
            let ok = (response as? HTTPURLResponse)?.statusCode == 200
            DispatchQueue.main.async {
                guard let self = self else { return }
                if ok {
                    self.retryTimer?.invalidate()
                    self.attempts = 0
                    if !self.loadedPanel {
                        self.loadedPanel = true
                        if let panel = URL(string: panelURLString) {
                            self.webView.load(URLRequest(url: panel))
                        }
                    }
                } else {
                    self.attempts += 1
                    let delay: TimeInterval
                    switch self.attempts {
                    case 1: delay = 1
                    case 2: delay = 2
                    case 3: delay = 5
                    default: delay = 10
                    }
                    if self.attempts >= 12 {
                        self.showErrorScreen()
                    } else {
                        self.scheduleHealthCheck(delay: delay)
                    }
                }
            }
        }.resume()
    }

    @objc private func retryNow() {
        attempts = 0
        loadedPanel = false
        showStartingScreen()
        startServiceThenPoll()
    }

    // MARK: - WKScriptMessageHandler

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) {
        if message.name == "selvaRetry" {
            retryNow()
        }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
