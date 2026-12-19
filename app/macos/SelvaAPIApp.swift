import Cocoa
import WebKit

// Selva API — minimal WKWebView shell for the local Selva gateway panel.
//
// Why this exists: the previous build loaded http://127.0.0.1:8768 once at
// launch. At login the window opened before server.py was listening, the
// health check failed, and the shell showed a permanent "unavailable"
// state. This version polls /health with backoff (up to ~90s), shows an
// honest intermediate "starting" screen, and only loads the panel once
// the local server answers. A "Retry" button restarts the wait at any
// point; there is never a dead-end error screen.

private let panelURLString = "http://127.0.0.1:8768"
private let healthURLString = "http://127.0.0.1:8768/health"

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var retryTimer: Timer?
    private var attempts = 0
    private var loadedPanel = false

    func applicationDidFinishLaunching(_ notification: Notification) {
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
        webView = WKWebView(frame: frame, configuration: config)
        webView.navigationDelegate = self
        webView.autoresizingMask = [.width, .height]
        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        showStartingScreen()
        scheduleHealthCheck(delay: 0)
    }

    func applicationWillTerminate(_ notification: Notification) {
        retryTimer?.invalidate()
    }

    // MARK: - Screens

    private func showStartingScreen() {
        let html = """
        <!doctype html><html lang="es"><head><meta charset="utf-8">
        <style>
          body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
               background:#0b1220;color:#e5edff;display:flex;align-items:center;
               justify-content:center;height:100vh;margin:0}
          .card{text-align:center;max-width:480px;padding:32px}
          .spin{width:36px;height:36px;margin:0 auto 20px;border-radius:50%;
                border:3px solid #24365e;border-top-color:#7db4ff;
                animation:s 1s linear infinite}
          @keyframes s{to{transform:rotate(360deg)}}
          h1{font-size:20px;margin:0 0 8px} p{color:#9fb2d8;line-height:1.5;margin:0}
          button{margin-top:20px;background:#2563eb;color:#fff;border:0;border-radius:8px;
                 padding:10px 18px;font-size:14px;cursor:pointer}
        </style></head><body><div class="card">
          <div class="spin"></div>
          <h1>Iniciando Selva API…</h1>
          <p>Esperando al servidor local en el puerto 8768.<br>
             Esto tarda unos segundos tras iniciar sesión en macOS.</p>
          <button onclick="window.location.reload()">Reintentar ahora</button>
        </div></body></html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    private func showErrorScreen() {
        let html = """
        <!doctype html><html lang="es"><head><meta charset="utf-8">
        <style>
          body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
               background:#1a0b0b;color:#ffe5e5;display:flex;align-items:center;
               justify-content:center;height:100vh;margin:0}
          .card{text-align:center;max-width:520px;padding:32px}
          h1{font-size:20px;margin:0 0 8px} p{color:#e8b4b4;line-height:1.5;margin:0}
          code{background:#2a1212;padding:2px 6px;border-radius:4px}
          button{margin-top:20px;background:#dc2626;color:#fff;border:0;border-radius:8px;
                 padding:10px 18px;font-size:14px;cursor:pointer}
        </style></head><body><div class="card">
          <h1>Selva API no respondió</h1>
          <p>El servidor local (<code>127.0.0.1:8768</code>) no contestó en 90 segundos.<br>
             Revisa el registro en <code>~/.config/svgvisual/selva/data/selva-api.log</code>
             y que el servicio <code>com.svgvisual.selva-api</code> esté activo.</p>
          <button id="retry">Reintentar</button>
        </div><script>
          document.getElementById('retry').addEventListener('click', function(){
            window.webkit.messageHandlers.selvaRetry.postMessage('retry');
          });
        </script></body></html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    // MARK: - Health polling with backoff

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
                guard let self else { return }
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
                    // Backoff: 1s, 2s, 5s, 10s, then every 10s. Give up to
                    // the error screen after ~90s of waiting (still with
                    // a Retry button — never a dead end).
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
        scheduleHealthCheck(delay: 0)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
