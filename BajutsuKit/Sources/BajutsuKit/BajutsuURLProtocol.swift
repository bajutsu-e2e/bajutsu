import Foundation

/// Intercepts URLSession traffic, forwards it unchanged, and reports each exchange to the bajutsu
/// collector.
///
/// Registered globally (covers `URLSession.shared` and default-config sessions);
/// `installIntoDefaultConfigurations` swizzles `URLSessionConfiguration` so app-created sessions are
/// covered too.
internal final class BajutsuURLProtocol: URLProtocol, URLSessionDataDelegate {
    private static let handledKey: String = "BajutsuHandled"
    private static let drainChunkSize: Int = 4_096
    internal private(set) static var installed: Bool = false

    private var inner: URLSession?
    private var innerTask: URLSessionDataTask?
    private var responseData: Data = .init()
    private var capturedResponse: URLResponse?
    private var capturedRequestBody: Data?
    private var startedAt: Date = .init()
    // Set once `willPerformHTTPRedirection` hands the load to a fresh protocol instance for the
    // redirected request. The inner task is not cancelled at that point (only told not to
    // auto-follow), so its delegate callbacks keep arriving after `client` has moved on to that
    // new instance; this flag stops them from reaching `client` or `BajutsuNet.report` a second
    // (and racy — 3xx-response-delivered vs. `stopLoading()`-cancelled) time.
    private var didRedirect: Bool = false

    // MARK: URLProtocol

    override internal static func canInit(with request: URLRequest) -> Bool {
        if URLProtocol.property(forKey: handledKey, in: request) != nil {
            return false
        }
        guard let url = request.url else {
            return false
        }
        // Never intercept the loopback (the collector + any local stub server).
        if isLoopback(url) {
            return false
        }
        // A real device reports to the collector on a host address, not the loopback, so the
        // guard above does not cover it; the chosen collector is skipped by host and port instead.
        // Every offered candidate, not only the chosen one: the search probes them all, and a report
        // may be on its way to one before the choice is known.
        if BajutsuNet.collectorCandidates.contains(where: { candidate in
            candidate.host != nil && candidate.host == url.host && candidate.port == url.port
        }) {
            return false
        }
        return (url.scheme == "http" || url.scheme == "https")
    }

    // Reads the authority alone: a loopback name in a remote URL's path or query says nothing about
    // where the request goes. `host` is not enough by itself, since a URL whose authority did not
    // survive being forwarded (`http:/127.0.0.1:1`) parses with a nil host, and waving that through
    // is how the collector's own POSTs came to be intercepted and re-reported in an amplifying loop.
    private static func isLoopback(_ url: URL) -> Bool {
        // `URL.host` drops the brackets of an IPv6 literal; in a URL with no authority they sit in the
        // path, where newer Foundation versions percent-encode them. Compared lowercased, since host
        // names are case-insensitive.
        let loopbacks: [String] = BajutsuNet.loopbackHosts + ["[::1]", "%5b::1%5d"]
        if let host: String = url.host {
            return loopbacks.contains(host.lowercased())
        }
        let authority: String = url.absoluteString
            .drop { $0 != ":" }
            .dropFirst()
            .drop { $0 == "/" }
            .prefix { !"/?#".contains($0) }
            .lowercased()
        return loopbacks.contains { authority == $0 || authority.hasPrefix("\($0):") }
    }

    override internal static func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    /// The request to forward, carrying the handled marker and the app's body byte-for-byte, plus
    /// that body for the report and mock matching.
    ///
    /// By the time a URLProtocol sees a request, URLSession has moved an `httpBody` into
    /// `httpBodyStream`, and the copy shares that one-shot stream with the original — so it is read
    /// once here and handed back as `httpBody`. Data rather than a fresh stream: URLSession derives
    /// `Content-Length` from it instead of falling back to chunked encoding, and a redirect or auth
    /// retry can re-send it. Only `httpBody` is set: `NSMutableURLRequest` keeps it and
    /// `httpBodyStream` mutually exclusive, so assigning either (even `nil`) clears the other, which
    /// is how a trailing `httpBodyStream = nil` used to empty the forwarded request.
    internal static func forwardedRequest(for request: URLRequest) -> (URLRequest, Data?)? {
        // `URLProtocol.setProperty` takes only an `NSMutableURLRequest`.
        // swiftlint:disable:next legacy_objc_type
        guard let mutable = (request as NSURLRequest).mutableCopy() as? NSMutableURLRequest else {
            return nil
        }
        URLProtocol.setProperty(true, forKey: handledKey, in: mutable)
        if let body = request.httpBody {
            return (mutable as URLRequest, body)
        }
        guard let stream = request.httpBodyStream else {
            return (mutable as URLRequest, nil)
        }
        let body: Data = drain(stream)
        mutable.httpBody = body
        return (mutable as URLRequest, body)
    }

    // Reads to end of stream rather than while `hasBytesAvailable`: that flag may be false before
    // the first read on a stream that has data, which used to leave the body empty.
    private static func drain(_ stream: InputStream) -> Data {
        stream.open()
        defer { stream.close() }
        var data: Data = .init()
        var buf: [UInt8] = .init(repeating: 0, count: drainChunkSize)
        while true {
            let readCount: Int = stream.read(&buf, maxLength: buf.count)
            if readCount <= 0 {
                break
            }
            data.append(buf, count: readCount)
        }
        return data
    }

    // MARK: cover app-created sessions

    /// `URLProtocol.registerClass` only affects `shared` / default sessions.
    ///
    /// Apps that build their own `URLSessionConfiguration` need our protocol prepended to
    /// `protocolClasses`; swizzle the getter to do that automatically.
    internal static func installIntoDefaultConfigurations() {
        // A second exchange would swap the original getter back.
        guard !installed else {
            return
        }
        let cls: AnyClass = URLSessionConfiguration.self
        guard
            let original = class_getInstanceMethod(cls, #selector(getter: URLSessionConfiguration.protocolClasses)),
            let replacement = class_getInstanceMethod(cls, #selector(URLSessionConfiguration.bajutsuProtocolClasses))
        else {
            return
        }
        installed = true
        method_exchangeImplementations(original, replacement)
    }

    override internal func startLoading() {
        guard let (forwarded, body) = Self.forwardedRequest(for: self.request) else {
            self.client?.urlProtocolDidFinishLoading(self)
            return
        }
        self.capturedRequestBody = body
        self.startedAt = Date()
        // Deterministic stub: if a mock matches, answer it and never touch the network.
        if let rule = BajutsuMocks.shared.stub(for: self.request, body: self.capturedRequestBody) {
            self.serveStub(rule)
            return
        }
        // `.default`, not the app's own configuration: `URLProtocol` exposes no public way to
        // recover the `URLSessionConfiguration` (or delegate) a request was issued through, so an
        // app that relies on session-scoped state — an ephemeral/custom cookie storage, a
        // non-default `httpAdditionalHeaders`, or a delegate-driven auth-challenge/TLS-pinning
        // decision — can see different behavior once intercepted. Request-scoped settings
        // (headers, method, body, cachePolicy, timeoutInterval) are unaffected: they live on the
        // `URLRequest` copied above, not on the configuration.
        self.inner = URLSession(configuration: .default, delegate: self, delegateQueue: nil)
        self.innerTask = self.inner?.dataTask(with: forwarded)
        self.innerTask?.resume()
    }

    private func serveStub(_ rule: BajutsuMockRule) {
        guard let url = self.request.url,
            let response = HTTPURLResponse(
                url: url,
                statusCode: rule.status,
                httpVersion: "HTTP/1.1",
                headerFields: rule.headers
            )
        else {
            self.client?.urlProtocolDidFinishLoading(self)
            return
        }
        let deliver: () -> Void = { [weak self] in
            guard let self else {
                return
            }
            // Reported before the app hears of it: a request the app makes on this completion must
            // reach the collector after this one.
            BajutsuNet.report(
                CompletedExchange(
                    request: self.request,
                    requestBody: self.capturedRequestBody,
                    response: response,
                    body: rule.body,
                    startedAt: self.startedAt,
                    error: nil,
                    mocked: true
                )
            )
            self.client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            self.client?.urlProtocol(self, didLoad: rule.body)
            self.client?.urlProtocolDidFinishLoading(self)
        }
        if rule.delaySeconds > 0 {
            DispatchQueue.global().asyncAfter(deadline: .now() + rule.delaySeconds, execute: deliver)
        } else {
            deliver()
        }
    }

    override internal func stopLoading() {
        self.innerTask?.cancel()
        self.inner?.invalidateAndCancel()
    }

    // MARK: URLSessionDataDelegate (forward to the client, accumulate for the report)

    internal func urlSession(
        _: URLSession,
        dataTask _: URLSessionDataTask,
        didReceive response: URLResponse,
        completionHandler: (URLSession.ResponseDisposition) -> Void
    ) {
        guard !self.didRedirect else {
            completionHandler(.cancel)
            return
        }
        self.capturedResponse = response
        self.client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        completionHandler(.allow)
    }

    internal func urlSession(_: URLSession, dataTask _: URLSessionDataTask, didReceive data: Data) {
        self.responseData.append(data)
        self.client?.urlProtocol(self, didLoad: data)
    }

    internal func urlSession(_: URLSession, task _: URLSessionTask, didCompleteWithError error: Error?) {
        guard !self.didRedirect else {
            self.inner?.finishTasksAndInvalidate()
            return
        }
        // Reported before the app hears of it, as in `serveStub`.
        BajutsuNet.report(
            CompletedExchange(
                request: self.request,
                requestBody: self.capturedRequestBody,
                response: self.capturedResponse,
                body: self.responseData,
                startedAt: self.startedAt,
                error: error,
                mocked: false
            )
        )
        if let error {
            self.client?.urlProtocol(self, didFailWithError: error)
        } else {
            self.client?.urlProtocolDidFinishLoading(self)
        }
        self.inner?.finishTasksAndInvalidate()
    }

    // A redirect followed by the forwarding session in `startLoading()` (`.default`) would carry
    // that session's cookies/config rather than the app's own, so it is not auto-followed here.
    // `wasRedirectedTo` hands it back to the URL Loading System, which starts a fresh
    // `canInit`-routed load for the new request under the app's real session — the same path an
    // unintercepted redirect would take. That hand-back does not cancel this instance's inner
    // task, so `didRedirect` mutes the delegate methods above: without it, `client` (already
    // pointed at the new instance) would keep getting stale `didReceive`/`didComplete` calls —
    // and `BajutsuNet.report` a second, racy exchange — from this one. The redirected request
    // also carries the `BajutsuHandled` marker `startLoading()` set on the request the inner
    // task issued, so it is stripped here — left in place, `canInit` would refuse the new load
    // and the redirect target would go unobserved entirely.
    internal func urlSession(
        _: URLSession,
        task _: URLSessionTask,
        willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest,
        completionHandler: (URLRequest?) -> Void
    ) {
        self.didRedirect = true
        var next: URLRequest = request
        // `URLProtocol.removeProperty` takes only an `NSMutableURLRequest`.
        // swiftlint:disable:next legacy_objc_type
        if let mutable = (request as NSURLRequest).mutableCopy() as? NSMutableURLRequest {
            URLProtocol.removeProperty(forKey: Self.handledKey, in: mutable)
            next = mutable as URLRequest
        }
        self.client?.urlProtocol(self, wasRedirectedTo: next, redirectResponse: response)
        completionHandler(nil)
    }

    deinit {
        // The inner session is invalidated by `stopLoading` and task completion, not here.
    }
}

extension URLSessionConfiguration {
    // The signature must match the `protocolClasses` getter this is exchanged with.
    @objc
    internal func bajutsuProtocolClasses() -> [AnyClass]? {  // swiftlint:disable:this discouraged_optional_collection
        // After the swizzle this calls the original getter.
        var classes: [AnyClass] = self.bajutsuProtocolClasses() ?? []
        if !classes.contains(where: { $0 == BajutsuURLProtocol.self }) {
            classes.insert(BajutsuURLProtocol.self, at: 0)
        }
        return classes
    }
}
