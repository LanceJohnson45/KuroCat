// Manages the headless Python stock engine (stocks/stockd.py) bundled with the app.
// Locates a Python 3 interpreter with numpy (or a PyInstaller-built helper), starts it with
// the per-user data directory, and keeps its stdout/stderr in <data>/engine-console.log.
import Foundation

final class StockEngineController {
    enum Status: Equatable {
        case stopped
        case starting
        case running
        case missing(String)

        var title: String {
            switch self {
            case .stopped: return L("未启动", "Stopped", "Остановлен")
            case .starting: return L("启动中…", "Starting…", "Запуск…")
            case .running: return L("运行中", "Running", "Работает")
            case .missing(let why): return L("不可用：\(why)", "Unavailable: \(why)", "Недоступно: \(why)")
            }
        }
    }

    let dataDir: URL
    private(set) var status: Status = .stopped {
        didSet {
            guard status != oldValue else { return }
            DispatchQueue.main.async { [weak self] in self?.onStatusChange?() }
        }
    }
    var onStatusChange: (() -> Void)?

    private let queue = DispatchQueue(label: "com.kurocat.stockengine", qos: .utility)
    private var process: Process?
    private var consoleHandle: FileHandle?
    private var healthTimer: Timer?
    private var healthCheckInFlight = false

    static let webPort: UInt16 = 27521
    static let catPort: UInt16 = 27420

    init() {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support")
        dataDir = base.appendingPathComponent("KuroCatStocks", isDirectory: true)
    }

    // MARK: - Locating resources

    /// Prefer the checkout's stocks/ folder while developing (so edits apply without rebuilding),
    /// then fall back to the copy embedded in KuroCat.app/Contents/Resources/stocks.
    func engineDir() -> URL? {
        let fm = FileManager.default
        if let res = Bundle.main.resourceURL {
            let bundled = res.appendingPathComponent("stocks", isDirectory: true)
            if fm.fileExists(atPath: bundled.appendingPathComponent("stockd.py").path) {
                // Dev convenience: if the app sits in the repo root next to stocks/, use that copy.
                let repo = Bundle.main.bundleURL.deletingLastPathComponent()
                let dev = repo.appendingPathComponent("stocks", isDirectory: true)
                if fm.fileExists(atPath: dev.appendingPathComponent("stockd.py").path) {
                    return dev
                }
                return bundled
            }
        }
        let repo = Bundle.main.bundleURL.deletingLastPathComponent()
        let dev = repo.appendingPathComponent("stocks", isDirectory: true)
        if fm.fileExists(atPath: dev.appendingPathComponent("stockd.py").path) {
            return dev
        }
        return nil
    }

    private func pythonCandidates(engineDir: URL) -> [String] {
        let fm = FileManager.default
        var out: [String] = []
        if let env = ProcessInfo.processInfo.environment["KUROCAT_STOCKS_PYTHON"], !env.isEmpty {
            out.append(env)
        }
        out.append(engineDir.appendingPathComponent(".venv/bin/python").path)
        out.append(engineDir.deletingLastPathComponent().appendingPathComponent(".venv/bin/python").path)
        // Sibling checkout during development (purocat_ths_signal shares the same numpy environment).
        let sibling = engineDir.deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("purocat_ths_signal/.venv/bin/python").path
        out.append(sibling)
        out.append("/opt/homebrew/bin/python3")
        out.append("/usr/local/bin/python3")
        out.append("/usr/bin/python3")
        return out.filter { fm.isExecutableFile(atPath: $0) }
    }

    private func hasNumpy(python: String) -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-c", "import numpy"]
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do {
            try p.run()
        } catch {
            return false
        }
        let sem = DispatchSemaphore(value: 0)
        p.terminationHandler = { _ in sem.signal() }
        _ = sem.wait(timeout: .now() + 4.0)
        if p.isRunning { p.terminate() }
        return p.terminationStatus == 0
    }

    // MARK: - Lifecycle

    var hasLiveProcess: Bool { process?.isRunning ?? false }

    func start() {
        queue.async { [weak self] in self?.startLocked() }
    }

    /// Idempotent: does nothing when this controller already owns a live process.
    func startIfNeeded() {
        queue.async { [weak self] in
            guard let self else { return }
            if let p = self.process, p.isRunning { return }
            self.startLocked()
        }
    }

    private func startLocked() {
        if let p = process, p.isRunning { return }
        guard let engineDir = engineDir() else {
            status = .missing(L("找不到 stocks/stockd.py", "stocks/stockd.py not found", "stocks/stockd.py не найден"))
            return
        }
        do {
            try FileManager.default.createDirectory(at: dataDir, withIntermediateDirectories: true)
        } catch {
            status = .missing(L("数据目录不可写", "data dir not writable", "каталог данных недоступен"))
            return
        }
        status = .starting

        let fm = FileManager.default
        // Optional PyInstaller-built standalone helper shipped in Resources/stocks/bin/stockd.
        let helper = engineDir.appendingPathComponent("bin/stockd")
        var executable: URL
        var arguments: [String]

        if fm.isExecutableFile(atPath: helper.path) {
            executable = helper
            arguments = []
        } else {
            var chosen: String?
            for candidate in pythonCandidates(engineDir: engineDir) where hasNumpy(python: candidate) {
                chosen = candidate
                break
            }
            guard let python = chosen else {
                status = .missing(L("没有带 numpy 的 Python 3", "no Python 3 with numpy", "нет Python 3 с numpy"))
                return
            }
            executable = URL(fileURLWithPath: python)
            arguments = ["-u", engineDir.appendingPathComponent("stockd.py").path]
        }
        arguments += [
            "--data-dir", dataDir.path,
            "--cat-port", String(Self.catPort),
            "--web-port", String(Self.webPort),
            "--parent-pid", String(ProcessInfo.processInfo.processIdentifier)
        ]

        let logURL = dataDir.appendingPathComponent("engine-console.log")
        if !fm.fileExists(atPath: logURL.path) {
            fm.createFile(atPath: logURL.path, contents: nil)
        }
        let handle = try? FileHandle(forWritingTo: logURL)
        handle?.seekToEndOfFile()

        let p = Process()
        p.executableURL = executable
        p.arguments = arguments
        var env = ProcessInfo.processInfo.environment
        env["KUROCAT_STOCKS_DATA"] = dataDir.path
        env["KUROCAT_STOCKS_WEB_PORT"] = String(Self.webPort)
        env["KUROCAT_STOCKS_CAT_PORT"] = String(Self.catPort)
        env["KUROCAT_APP_BUNDLE"] = Bundle.main.bundlePath
        env["PYTHONUNBUFFERED"] = "1"
        p.environment = env
        p.standardOutput = handle ?? FileHandle.nullDevice
        p.standardError = handle ?? FileHandle.nullDevice
        p.currentDirectoryURL = engineDir
        p.terminationHandler = { [weak self] proc in
            self?.queue.async {
                guard let self else { return }
                if self.process === proc {
                    self.process = nil
                    self.consoleHandle?.closeFile()
                    self.consoleHandle = nil
                    if case .running = self.status { self.status = .stopped }
                    // Unexpected exit: report unavailable if the panel asked for it later; the user can restart from the menu.
                }
            }
        }
        do {
            try p.run()
            process = p
            consoleHandle = handle
            status = .running
            startHealthTimer()
        } catch {
            handle?.closeFile()
            status = .missing(L("无法启动引擎：\(error.localizedDescription)",
                                "could not launch engine: \(error.localizedDescription)",
                                "не удалось запустить движок: \(error.localizedDescription)"))
        }
    }

    func stop() {
        queue.async { [weak self] in
            guard let self else { return }
            if let p = self.process {
                if p.isRunning { p.terminate() }
                self.process = nil
            }
            self.consoleHandle?.closeFile()
            self.consoleHandle = nil
            self.healthTimer?.invalidate()
            self.healthTimer = nil
            if self.status == .running { self.status = .stopped }
        }
    }

    func restart() {
        stop()
        queue.asyncAfter(deadline: .now() + 0.6) { [weak self] in self?.startLocked() }
    }

    /// Stop/start via the local HTTP API (also works when the engine was started by another copy).
    func requestQuit(completion: (() -> Void)? = nil) {
        guard let url = URL(string: "http://127.0.0.1:\(Self.webPort)/api/quit") else { return }
        var req = URLRequest(url: url, timeoutInterval: 2)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("http://127.0.0.1:\(Self.webPort)", forHTTPHeaderField: "Origin")
        req.setValue("same-origin", forHTTPHeaderField: "Sec-Fetch-Site")
        req.httpBody = Data("{}".utf8)
        URLSession.shared.dataTask(with: req) { _, _, _ in
            DispatchQueue.main.async { completion?() }
        }.resume()
    }

    // MARK: - Health polling

    private func startHealthTimer() {
        DispatchQueue.main.async { [weak self] in
            self?.healthTimer?.invalidate()
            let timer = Timer(timeInterval: 4.0, repeats: true) { [weak self] _ in
                self?.checkHealth()
            }
            RunLoop.main.add(timer, forMode: .common)
            self?.healthTimer = timer
            self?.checkHealth()
        }
    }

    func checkHealth() {
        guard !healthCheckInFlight else { return }
        healthCheckInFlight = true
        guard let url = URL(string: "http://127.0.0.1:\(Self.webPort)/health") else {
            healthCheckInFlight = false
            return
        }
        var req = URLRequest(url: url, timeoutInterval: 1.5)
        req.cachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        URLSession.shared.dataTask(with: req) { [weak self] data, _, _ in
            let ok = data != nil
            DispatchQueue.main.async {
                guard let self else { return }
                self.healthCheckInFlight = false
                if ok {
                    if self.status != .running { self.status = .running }
                } else if self.process == nil {
                    if case .running = self.status { self.status = .stopped }
                }
            }
        }.resume()
    }

    var isHealthy: Bool {
        if case .running = status { return true }
        return false
    }
}
