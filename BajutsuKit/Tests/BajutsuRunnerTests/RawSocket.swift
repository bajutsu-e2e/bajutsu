import Darwin
import Foundation

@testable import BajutsuRunner

/// Raw socket helpers, for the peers the server must survive that `URLSession` cannot impersonate.
internal enum RawSocket {
    internal enum Failure: Error { case connect, create }

    private static let microsecondsPerSecond: Double = 1_000_000
    private static let answerTimeoutSeconds: Int = 10
    private static let readChunk: Int = 4_096
    private static let replyGraceSeconds: TimeInterval = 1
    private static let defaultGetTimeout: TimeInterval = 4

    // MARK: - Raw socket helpers

    internal static func connect(port: UInt16) throws -> Int32 {
        let descriptor: Int32 = socket(AF_INET, SOCK_STREAM, 0)
        guard descriptor >= 0 else { throw Failure.create }
        var target: sockaddr_in = .init()
        target.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        target.sin_family = sa_family_t(AF_INET)
        target.sin_port = port.bigEndian
        target.sin_addr.s_addr = inet_addr("127.0.0.1")
        let result: Int32 = withUnsafePointer(to: &target) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                Darwin.connect(descriptor, sockPtr, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard result == 0 else {
            close(descriptor)
            throw Failure.connect
        }
        // The tests below write to a server that may close first, and read from one that may not
        // answer; without these the test process would hit the very defects it is checking for.
        var enabled: Int32 = 1
        setsockopt(descriptor, SOL_SOCKET, SO_NOSIGPIPE, &enabled, socklen_t(MemoryLayout<Int32>.size))
        var window: timeval = .init(tv_sec: answerTimeoutSeconds, tv_usec: 0)
        setsockopt(descriptor, SOL_SOCKET, SO_RCVTIMEO, &window, socklen_t(MemoryLayout<timeval>.size))
        return descriptor
    }

    internal static func write(_ descriptor: Int32, _ text: String) {
        let bytes: [String.UTF8View.Element] = Array(text.utf8)
        _ = bytes.withUnsafeBytes { send(descriptor, $0.baseAddress, bytes.count, 0) }
    }

    internal static func readAll(_ descriptor: Int32) -> String {
        var received: Data = .init()
        var buffer: [UInt8] = .init(repeating: 0, count: readChunk)
        while true {
            let count: Int = recv(descriptor, &buffer, buffer.count, 0)
            if count <= 0 { break }
            received.append(contentsOf: buffer[0..<count])
        }
        return String(data: received, encoding: .utf8) ?? ""
    }

    /// Close with an abortive reset rather than a graceful shutdown, so a later write to the socket meets `EPIPE` the
    /// way an abandoned connection makes it.
    internal static func resetAndClose(_ descriptor: Int32) {
        var abortive: linger = .init(l_onoff: 1, l_linger: 0)
        setsockopt(descriptor, SOL_SOCKET, SO_LINGER, &abortive, socklen_t(MemoryLayout<linger>.size))
        close(descriptor)
    }

    internal static func intOption(_ descriptor: Int32, _ option: Int32) -> Int32 {
        var value: Int32 = 0
        var size: socklen_t = .init(MemoryLayout<Int32>.size)
        getsockopt(descriptor, SOL_SOCKET, option, &value, &size)
        return value
    }

    internal static func timeoutOption(_ descriptor: Int32, _ option: Int32) -> TimeInterval {
        var window: timeval = .init()
        var size: socklen_t = .init(MemoryLayout<timeval>.size)
        getsockopt(descriptor, SOL_SOCKET, option, &window, &size)
        return TimeInterval(window.tv_sec) + TimeInterval(window.tv_usec) / microsecondsPerSecond
    }

    internal static func get(port: UInt16, path: String) -> Int? {
        get(port: port, path: path, timeout: defaultGetTimeout)
    }

    internal static func get(port: UInt16, path: String, timeout: TimeInterval) -> Int? {
        let done: DispatchSemaphore = .init(value: 0)
        var status: Int?
        let config: URLSessionConfiguration = .ephemeral
        config.timeoutIntervalForRequest = timeout
        guard let url = URL(string: "http://127.0.0.1:\(port)\(path)") else {
            preconditionFailure("the loopback URL for \(path) did not parse")
        }
        URLSession(configuration: config).dataTask(with: url) { _, response, _ in
            status = (response as? HTTPURLResponse)?.statusCode
            done.signal()
        }
        .resume()
        _ = done.wait(timeout: .now() + timeout + replyGraceSeconds)
        return status
    }
}
