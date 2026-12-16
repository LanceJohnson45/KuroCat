// Native macOS window hosting the stock panel page served by the local engine
// (http://127.0.0.1:27521/stocks.html) inside a WKWebView.
import AppKit
import WebKit

final class StockPanelController: NSObject, WKNavigationDelegate, WKUIDelegate {
    private let engine: StockEngineController
    private var window: NSWindow?
    private var webView: WKWebView?
    private var retryWork: DispatchWorkItem?
    private var retryCount = 0
    private var loadedOnce = false

    init(engine: StockEngineController) {
        self.engine = engine
    }

    func show() {
        ensureWindow()
        guard let window else { return }
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        if !loadedOnce {
            loadWithRetry()
        } else if let webView {
            webView.evaluateJavaScript("document.body ? 1 : 0", completionHandler: nil)
        }
    }

    func close() {
        retryWork?.cancel()
        window?.orderOut(nil)
    }

    private func ensureWindow() {
        guard window == nil else { return }
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        let wv = WKWebView(frame: NSRect(x: 0, y: 0, width: 520, height: 760), configuration: config)
        wv.navigationDelegate = self
        wv.uiDelegate = self
        wv.setValue(false, forKey: "drawsBackground") // page paints its own dark background
        webView = wv

        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 520, height: 760),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        win.title = L("KuroCat 股票", "KuroCat Stocks", "KuroCat Акции")
        win.minSize = NSSize(width: 380, height: 520)
        win.isReleasedWhenClosed = false
        win.contentView = wv
        win.setFrameAutosaveName("KuroCatStockPanel")
        if win.frame.width < 380 { win.setContentSize(NSSize(width: 520, height: 760)) }
        win.center()
        window = win
    }

    private func loadWithRetry() {
        retryWork?.cancel()
        guard let webView else { return }
        if !loadedOnce {
            webView.loadHTMLString(Self.waitingHTML(), baseURL: nil)
        }
        guard let url = URL(string: "http://127.0.0.1:\(StockEngineController.webPort)/stocks.html") else { return }
        var req = URLRequest(url: url, timeoutInterval: 2)
        req.cachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        URLSession.shared.dataTask(with: req) { [weak self] data, response, _ in
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            let ready = data != nil && status == 200
            DispatchQueue.main.async {
                guard let self, let webView = self.webView else { return }
                if ready {
                    self.retryCount = 0
                    self.loadedOnce = true
                    webView.load(URLRequest(url: url))
                } else if self.retryCount < 60 {
                    self.retryCount += 1
                    let work = DispatchWorkItem { [weak self] in self?.loadWithRetry() }
                    self.retryWork = work
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5, execute: work)
                } else {
                    webView.loadHTMLString(Self.unavailableHTML(), baseURL: nil)
                }
            }
        }.resume()
    }

    private static func waitingHTML() -> String {
        let title = L("正在启动股票引擎…", "Starting stock engine…", "Запуск фондового движка…")
        let hint = L("首次启动需要几秒；没有配置监控时不会联网取数。",
                     "First launch takes a few seconds. No market data is fetched while monitoring is off.",
                     "Первый запуск занимает несколько секунд.")
        return """
        <!DOCTYPE html><html><head><meta charset="utf-8"><style>
        html,body{height:100%;margin:0;background:#14161a;color:#e8ebf1;font-family:-apple-system,"PingFang SC",sans-serif}
        .box{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;text-align:center;padding:24px}
        .sp{width:22px;height:22px;border-radius:50%;border:2px solid rgba(255,255,255,.18);border-top-color:#c8f538;animation:r 1s linear infinite}
        @keyframes r{to{transform:rotate(360deg)}}
        .t{font-size:13px;font-weight:600}.h{font-size:11px;color:#9ca3af;max-width:320px;line-height:1.5}
        </style></head><body><div class="box"><div class="sp"></div><div class="t">\(title)</div><div class="h">\(hint)</div></div></body></html>
        """
    }

    private static func unavailableHTML() -> String {
        let title = L("股票引擎没有响应", "Stock engine is not responding", "Фондовый движок не отвечает")
        let hint = L("请在 KuroCat 菜单的「股票」里点「重新启动股票引擎」，或检查 Application Support/KuroCatStocks/engine-console.log。",
                     "Use “Stock → Restart Stock Engine” in the KuroCat menu, or check Application Support/KuroCatStocks/engine-console.log.",
                     "Нажмите «Акции → Перезапустить движок» в меню KuroCat.")
        return """
        <!DOCTYPE html><html><head><meta charset="utf-8"><style>
        html,body{height:100%;margin:0;background:#14161a;color:#e8ebf1;font-family:-apple-system,"PingFang SC",sans-serif}
        .box{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;text-align:center;padding:24px}
        .t{font-size:13px;font-weight:600;color:#ff98a0}.h{font-size:11px;color:#9ca3af;max-width:340px;line-height:1.55}
        </style></head><body><div class="box"><div class="t">\(title)</div><div class="h">\(hint)</div></div></body></html>
        """
    }

    // MARK: - WKNavigationDelegate

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "about" || url.host == "127.0.0.1" || url.host == "localhost" {
            decisionHandler(.allow)
            return
        }
        NSWorkspace.shared.open(url)
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loadedOnce = false
        retryCount = 0
        loadWithRetry()
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url { NSWorkspace.shared.open(url) }
        return nil
    }
}
