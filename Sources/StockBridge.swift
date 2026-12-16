// Local loopback bridge that lets the headless stock engine (stocks/stockd.py) make the
// macOS cat show signal bubbles and expressions. Same wire protocol as the Windows build:
//   GET  /health        -> {"ok": true, "version": ..., "stocksTab": 1}
//   POST /agent/event   -> {"kind": "bubble|status|action", ...}
// Listeners reject any request carrying a browser Origin header, and bind 127.0.0.1 only.
import Foundation
import Darwin

final class StockBridgeServer {
    let port: UInt16
    /// Called on the main thread for every accepted /agent/event payload.
    var onEvent: (([String: Any]) -> Void)?
    var onQuit: (() -> Void)?

    private let queue = DispatchQueue(label: "com.kurocat.stockbridge")
    private let connQueue = DispatchQueue(label: "com.kurocat.stockbridge.conn", attributes: .concurrent)
    private var listenFD: Int32 = -1
    private var readSource: DispatchSourceRead?
    private var running = false
    private(set) var lastError: String?

    init(port: UInt16 = 27420) {
        self.port = port
    }

    func start() {
        queue.async { [weak self] in self?.startLocked() }
    }

    func stop() {
        queue.async { [weak self] in
            guard let self else { return }
            self.running = false
            self.readSource?.cancel()
            self.readSource = nil
            if self.listenFD >= 0 {
                close(self.listenFD)
                self.listenFD = -1
            }
        }
    }

    private func startLocked() {
        guard !running else { return }
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else {
            lastError = "socket() failed: errno \(errno)"
            return
        }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        addr.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))
        let bound = withUnsafePointer(to: &addr) { ptr -> Int32 in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                bind(fd, sockPtr, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bound == 0 else {
            lastError = "bind 127.0.0.1:\(port) failed: errno \(errno)"
            close(fd)
            return
        }
        guard listen(fd, 16) == 0 else {
            lastError = "listen() failed: errno \(errno)"
            close(fd)
            return
        }
        var noSigPipe: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &noSigPipe, socklen_t(MemoryLayout<Int32>.size))
        listenFD = fd
        running = true
        lastError = nil

        let source = DispatchSource.makeReadSource(fileDescriptor: fd, queue: queue)
        source.setEventHandler { [weak self] in
            guard let self else { return }
            var clientAddr = sockaddr_in()
            var len = socklen_t(MemoryLayout<sockaddr_in>.size)
            let client = withUnsafeMutablePointer(to: &clientAddr) { ptr -> Int32 in
                ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                    accept(fd, sockPtr, &len)
                }
            }
            guard client >= 0 else { return }
            var tv = timeval(tv_sec: 4, tv_usec: 0)
            setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
            setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
            self.connQueue.async { [weak self] in
                self?.handleConnection(client)
            }
        }
        source.setCancelHandler {
            close(fd)
        }
        readSource = source
        source.resume()
    }

    private func handleConnection(_ client: Int32) {
        defer { close(client) }
        var buffer = Data()
        var chunk = [UInt8](repeating: 0, count: 8192)
        var headerEnd: Range<Data.Index>?
        var contentLength = 0

        while headerEnd == nil {
            let n = read(client, &chunk, chunk.count)
            if n <= 0 { return }
            buffer.append(chunk, count: n)
            if buffer.count > 128 * 1024 { return }
            if let r = buffer.range(of: Data("\r\n\r\n".utf8)) {
                headerEnd = r
                let head = String(decoding: buffer.subdata(in: buffer.startIndex..<r.lowerBound), as: UTF8.self)
                for line in head.split(separator: "\r\n").dropFirst() {
                    let parts = line.split(separator: ":", maxSplits: 1)
                    if parts.count == 2 && parts[0].trimmingCharacters(in: .whitespaces).lowercased() == "content-length" {
                        contentLength = Int(parts[1].trimmingCharacters(in: .whitespaces)) ?? 0
                    }
                }
            }
        }

        guard let r = headerEnd else { return }
        let head = String(decoding: buffer.subdata(in: buffer.startIndex..<r.lowerBound), as: UTF8.self)
        let lines = head.split(separator: "\r\n")
        guard let requestLine = lines.first else { return }
        let tokens = requestLine.split(separator: " ")
        guard tokens.count >= 2 else { return }
        let method = String(tokens[0]).uppercased()
        let path = String(tokens[1]).split(separator: "?").first.map(String.init) ?? "/"

        var headers: [String: String] = [:]
        for line in lines.dropFirst() {
            let parts = line.split(separator: ":", maxSplits: 1)
            if parts.count == 2 {
                headers[parts[0].trimmingCharacters(in: .whitespaces).lowercased()] =
                    parts[1].trimmingCharacters(in: .whitespaces)
            }
        }
        // Browser pages must not be able to drive the pet through this endpoint.
        if headers["origin"] != nil {
            writeResponse(client, status: 403, reason: "Forbidden",
                          body: Data(#"{"ok":false,"error":"origin not allowed"}"#.utf8))
            return
        }

        var body = buffer.subdata(in: r.upperBound..<buffer.endIndex)
        if method == "POST" {
            if contentLength < 0 || contentLength > 256 * 1024 {
                writeResponse(client, status: 413, reason: "Payload Too Large",
                              body: Data(#"{"ok":false,"error":"too large"}"#.utf8))
                return
            }
            while body.count < contentLength {
                let n = read(client, &chunk, chunk.count)
                if n <= 0 { break }
                body.append(chunk, count: n)
            }
            if body.count > contentLength { body = body.prefix(contentLength) }
        }

        switch (method, path) {
        case ("GET", "/health"):
            let info: [String: Any] = [
                "ok": true,
                "name": "kurocat-macos-stocks",
                "version": AppDelegate.currentVersion,
                "stocksTab": 1,
                "platform": "macOS"
            ]
            writeJSON(client, info)
        case ("POST", "/agent/event"):
            guard let obj = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else {
                writeResponse(client, status: 400, reason: "Bad Request",
                              body: Data(#"{"ok":false,"error":"invalid json"}"#.utf8))
                return
            }
            let handler = onEvent
            DispatchQueue.main.async { handler?(obj) }
            writeJSON(client, ["ok": true, "dispatched": true])
        case ("POST", "/quit"):
            let handler = onQuit
            DispatchQueue.main.async { handler?() }
            writeJSON(client, ["ok": true])
        default:
            writeResponse(client, status: 404, reason: "Not Found",
                          body: Data(#"{"ok":false,"error":"not found"}"#.utf8))
        }
    }

    private func writeJSON(_ client: Int32, _ object: [String: Any]) {
        let data = (try? JSONSerialization.data(withJSONObject: object, options: []))
            ?? Data(#"{"ok":true}"#.utf8)
        writeResponse(client, status: 200, reason: "OK", body: data)
    }

    private func writeResponse(_ client: Int32, status: Int, reason: String, body: Data) {
        var head = "HTTP/1.1 \(status) \(reason)\r\n"
        head += "Content-Type: application/json; charset=utf-8\r\n"
        head += "Content-Length: \(body.count)\r\n"
        head += "Cache-Control: no-store\r\n"
        head += "Connection: close\r\n\r\n"
        var payload = Data(head.utf8)
        payload.append(body)
        payload.withUnsafeBytes { raw in
            guard let base = raw.bindMemory(to: UInt8.self).baseAddress else { return }
            var sent = 0
            while sent < payload.count {
                let n = write(client, base + sent, payload.count - sent)
                if n <= 0 { break }
                sent += n
            }
        }
    }
}
