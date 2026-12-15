import Darwin
import Foundation
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif
#if canImport(WebKit)
import WebKit
#endif

/// In-app WebView bridge for bajutsu (BE-0037).
///
/// When `BAJUTSU_WEBVIEW_PORT` is set in the launch environment, this starts a
/// minimal HTTP server inside the app. The Python driver sends requests to query
/// the DOM of an embedded `WKWebView` and dispatch taps.
///
/// Every request must carry the per-run secret the host injected as `BAJUTSU_WEBVIEW_TOKEN`
/// (`Authorization: Bearer …`), for the reason `BajutsuZOrder` gives: iOS loopback is not isolated
/// between apps, and this bridge reads field values and types into the page.
///
/// Endpoints:
/// - `GET /webview/dom?id=<accessibilityIdentifier>` — walk the DOM of the
///   identified WKWebView and return normalized elements as JSON.
/// - `POST /webview/tap` — tap a point inside a WKWebView (body: `{"id": ..., "point": [x, y]}`).
/// - `POST /webview/type` — type into the focused element (body: `{"id": ..., "text": ...}`).
/// - `POST /webview/scroll` — scroll an element into view (body: `{"id": ..., "elementId": ...}`).
/// - `GET /health` — whether the bridge is serving; behind the token like every other route.
public enum BajutsuWebView {
    private static var server: _BridgeServer?

    /// Start the bridge if `BAJUTSU_WEBVIEW_PORT` is present. Call from
    /// `BajutsuNet.startIfEnabled()`.
    static func startIfEnabled(
        environment: [String: String] = ProcessInfo.processInfo.environment
    ) {
        guard let raw = environment["BAJUTSU_WEBVIEW_PORT"],
              let port = UInt16(raw) else { return }
        // A host from before the token names a port and no secret. The bridge still binds, and
        // refuses every request: a 401 that says what is missing tells that host to upgrade, where
        // a refused connection would read as an app that never linked BajutsuKit.
        let token = environment["BAJUTSU_WEBVIEW_TOKEN"].flatMap { $0.isEmpty ? nil : $0 }
        let srv = _BridgeServer(token: token)
        do {
            try srv.start(port: port)
            server = srv
        } catch {
            // Non-fatal: the bridge is test infrastructure, not app functionality.
        }
    }

    static func stop() {
        server?.stop()
        server = nil
    }

    // MARK: - JS

    /// The same page-walk JavaScript the Playwright backend uses (bajutsu/common/drivers/dom.py QUERY_JS).
    /// Kept byte-for-byte equal to it, IIFE wrapper aside; tests/test_dom_query_js_sync.py enforces that.
    static let queryJS = """
    ((idAttrs) => {
      // Playwright hands a function `null` for an argument left out, which a default parameter would
      // not replace, so the default is applied here.
      if (!idAttrs) idAttrs = ['data-testid'];
      const idOf = (el) => {
        for (const a of idAttrs) {
          const v = el.getAttribute(a);
          if (v !== null) return v;
        }
        return null;
      };
      // A link, image, or <time> keeps its meaningful value in an attribute, not the `value`
      // property. A custom ARIA range widget (role=slider/progressbar/…) reports through aria-value*,
      // which wins even when its host element has a `value` of its own (`<button>`'s "", `<li>`'s 0).
      // A native control (form field, determinate <progress>, <meter>) keeps its live `value`: its
      // aria-valuenow can lag what was typed or set. An indeterminate <progress> publishes its ARIA
      // value or nothing — never the 0 its `value` property reports, which would read as a
      // determinate 0%. An empty aria-valuetext falls through to aria-valuenow. (<area> needs no arm:
      // the UA stylesheet hides it, so the walk below never collects one.)
      const valueOf = (el) => {
        const tag = el.tagName.toLowerCase();
        if (tag === 'a') return el.getAttribute('href');
        if (tag === 'img') return el.getAttribute('src');
        if (tag === 'time') return el.getAttribute('datetime');
        const aria = el.getAttribute('aria-valuetext') || el.getAttribute('aria-valuenow');
        if (tag === 'progress' && !el.hasAttribute('value')) return aria;
        const native = tag === 'input' || tag === 'select' || tag === 'textarea'
                       || tag === 'progress' || tag === 'meter';
        if (aria !== null && !native && el.hasAttribute('role')) return aria;
        if ('value' in el) return el.value;
        return aria;
      };
      // A labelled form field takes its name from its first associated <label> (`for` or wrapping, as
      // the browser resolves `el.labels`) after `aria-label` and before its own text, so a styled
      // checkbox whose <label> draws it is addressable by the name a user reads (BE-0523). Any other
      // labelable element (a <button>, an <output>) is named from its own content first, as the
      // accessibility mapping names it, and falls back to its <label> only when empty. A label
      // wrapping a <select> or <textarea> would otherwise fold the control's own options or text into
      // the name, so that subtree is left out of a copy of the label.
      const labelText = (tie, el) => {
        if (!(tie.contains(el) && el.matches('select, textarea'))) {
          return (tie.innerText || tie.textContent || '').trim();
        }
        const copy = tie.cloneNode(true);
        for (const inner of copy.querySelectorAll('select, textarea')) inner.remove();
        return (copy.textContent || '').trim();
      };
      const nameOf = (el) => {
        const aria = el.getAttribute('aria-label');
        if (aria) return aria;
        const text = (el.innerText || el.textContent || '').trim();
        if (text && !el.matches('input, select, textarea')) return text.slice(0, 200);
        const tie = el.labels && el.labels.length ? el.labels[0] : null;
        const tied = tie ? labelText(tie, el) : '';
        if (tied) return tied.slice(0, 200);
        return text ? text.slice(0, 200) : null;
      };
      // A native checkbox or radio reports its type, which the role map reads as the toggle trait an
      // ARIA role=checkbox / role=radio already gets; any other element reports its tag.
      const nativeRole = (el) => {
        const tag = el.tagName.toLowerCase();
        return tag === 'input' && (el.type === 'checkbox' || el.type === 'radio') ? el.type : tag;
      };
      const out = [];
      const base = '[data-testid], button, a, input, select, textarea, [role]';
      const added = idAttrs.filter((a) => a !== 'data-testid').map((a) => '[' + a + ']');
      const sel = added.length ? base + ', ' + added.join(', ') : base;
      const controls = 'button, a, input, select, textarea, [role=button], [role=link], '
        + '[role=tab], [role=menuitem], [role=menuitemcheckbox], [role=menuitemradio], [role=option], '
        + '[role=checkbox], [role=radio], [role=switch], [role=combobox], [role=listbox], '
        + '[role=slider], [role=spinbutton], [role=textbox], [role=searchbox]';
      // A replaced element's children are fallback content no user sees while the element renders.
      const skip = 'head, script, style, noscript, template, select, datalist, '
        + 'video, audio, canvas, object, iframe';
      const labels = new Map();
      const ownsText = (el) => {
        for (const n of el.childNodes) {
          if (n.nodeType === Node.TEXT_NODE && n.data.trim()) return true;
        }
        return false;
      };
      // Whether a plain element is reported as a text element: its own copy, outside any control, that
      // does not merely repeat its nearest tagged ancestor's label.
      const isText = (el, label) => {
        if (!ownsText(el) || el.closest(skip)) return false;
        // A stray text node directly under <body> would otherwise make the whole page one label.
        if (el === document.body || el === document.documentElement) return false;
        const parent = el.parentElement;
        if (parent && parent.closest(controls)) return false;
        const host = parent && parent.closest(base);
        return !(host && labels.get(host) === label);
      };
      for (const el of document.querySelectorAll('*')) {
        const tagged = el.matches(sel);
        const extra = tagged && !el.matches(base);
        if (!tagged && (!ownsText(el) || el.closest(skip))) continue;
        // A stray text node directly under <body> would otherwise make the whole page one label.
        if (!tagged && (el === document.body || el === document.documentElement)) continue;
        const r = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') continue;
        if (r.width === 0 && r.height === 0) continue;
        const label = nameOf(el);
        const asText = (!tagged || extra) && isText(el, label);
        if (!tagged && !asText) continue;
        if (asText) {
          out.push({
            identifier: tagged ? idOf(el) : null, role: null, label: label, value: null, text: true,
            secure: false, disabled: false, selected: false,
            frame: [r.x, r.y, r.width, r.height],
          });
          continue;
        }
        if (!extra) labels.set(el, label);
        out.push({
          identifier: idOf(el),
          role: el.getAttribute('role') || nativeRole(el),
          label: extra ? null : label,
          value: valueOf(el),
          secure: el.type === 'password',
          disabled: el.disabled === true || el.getAttribute('aria-disabled') === 'true',
          selected: el.getAttribute('aria-selected') === 'true'
                    || el.getAttribute('aria-checked') === 'true'
                    || el.checked === true,
          frame: [r.x, r.y, r.width, r.height],
        });
      }
      return out;
    })()
    """

    /// JavaScript template to click a point inside the WebView.
    ///
    /// A script `click()` moves no focus, unlike a finger, so a field tapped here would leave
    /// `typeJS` with nothing focused; focusing the element first lets `type: { into: }` work, as it
    /// does on Android, where the tap is a real touch (BE-0482).
    static func tapJS(x: Double, y: Double) -> String {
        """
        (() => {
          const el = document.elementFromPoint(\(x), \(y));
          if (!el) return 'not-found';
          if (typeof el.focus === 'function') el.focus();
          el.click();
          return 'ok';
        })()
        """
    }

    /// JavaScript template to type text into the currently focused element.
    static func typeJS(text: String) -> String {
        let json = _jsonEncode(text)
        return """
        (() => {
          const el = document.activeElement;
          if (!el || !('value' in el)) return 'no-focus';
          el.value += \(json);
          el.dispatchEvent(new Event('input', { bubbles: true }));
          el.dispatchEvent(new Event('change', { bubbles: true }));
          return 'ok';
        })()
        """
    }

    /// JavaScript template to scroll an element with the given data-testid into view.
    static func scrollJS(elementId: String) -> String {
        let json = _jsonEncode(elementId)
        return """
        (() => {
          const el = document.querySelector('[data-testid="' + CSS.escape(\(json)) + '"]');
          if (!el) return 'not-found';
          el.scrollIntoView({ behavior: 'instant', block: 'center' });
          return 'ok';
        })()
        """
    }

    // A bare string is a JSON fragment: without `.fragmentsAllowed`, `JSONSerialization` raises an
    // Objective-C exception, which `try?` cannot catch, and the app aborts on every type or scroll.
    private static func _jsonEncode(_ s: String) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: s, options: .fragmentsAllowed),
              let json = String(data: data, encoding: .utf8) else { return "\"\"" }
        return json
    }

    // MARK: - View hierarchy

    #if canImport(UIKit) && canImport(WebKit)
    /// Find a WKWebView in the view hierarchy matching the given accessibility identifier.
    @MainActor
    static func findWebView(id: String) -> WKWebView? {
        guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene,
              let window = scene.windows.first(where: { $0.isKeyWindow }) else { return nil }
        return _findWebView(in: window, id: id)
    }

    @MainActor
    private static func _findWebView(in view: UIView, id: String) -> WKWebView? {
        if let wv = view as? WKWebView, wv.accessibilityIdentifier == id {
            return wv
        }
        for child in view.subviews {
            if let found = _findWebView(in: child, id: id) {
                return found
            }
        }
        return nil
    }
    #elseif canImport(AppKit) && canImport(WebKit)
    @MainActor
    static func findWebView(id: String) -> WKWebView? {
        guard let window = NSApplication.shared.keyWindow else { return nil }
        return _findWebView(in: window.contentView, id: id)
    }

    @MainActor
    private static func _findWebView(in view: NSView?, id: String) -> WKWebView? {
        guard let view else { return nil }
        if let wv = view as? WKWebView, wv.accessibilityIdentifier() == id {
            return wv
        }
        for child in view.subviews {
            if let found = _findWebView(in: child, id: id) {
                return found
            }
        }
        return nil
    }
    #endif
}

// MARK: - Minimal HTTP server (self-contained, no dependency on BajutsuRunner)

// Internal rather than private only so a test can call `_sendAll` on a socket it owns.
final class _BridgeServer {
    private var listenFD: Int32 = -1
    private let lock = NSLock()
    private let queue = DispatchQueue(label: "bajutsu.webview.bridge")
    private let token: String?

    init(token: String?) {
        self.token = token
    }

    @discardableResult
    func start(port: UInt16) throws -> UInt16 {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { throw _Error.socketFailed }

        var reuse: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")

        let result = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                bind(fd, sockPtr, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard result == 0 else {
            close(fd)
            throw _Error.bindFailed
        }
        guard listen(fd, 4) == 0 else {
            close(fd)
            throw _Error.listenFailed
        }

        listenFD = fd
        queue.async { [weak self] in self?._acceptLoop() }
        return port
    }

    func stop() {
        let fd = lock.withLock { () -> Int32 in
            let old = listenFD; listenFD = -1; return old
        }
        guard fd >= 0 else { return }
        close(fd)
    }

    private func _acceptLoop() {
        while true {
            let fd = lock.withLock { listenFD }
            guard fd >= 0 else { break }
            var clientAddr = sockaddr_in()
            var addrLen = socklen_t(MemoryLayout<sockaddr_in>.size)
            let clientFD = withUnsafeMutablePointer(to: &clientAddr) { ptr in
                ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                    accept(fd, sockPtr, &addrLen)
                }
            }
            if clientFD < 0 {
                // Neither says anything about the listening socket: a signal interrupted the call,
                // or the peer went away between its handshake and this accept. Anything else means
                // the socket is gone (`stop()`'s own `close` produces EBADF), so stop rather than
                // spin on a dead fd.
                if errno == EINTR || errno == ECONNABORTED { continue }
                break
            }
            // As in `_ZOrderServer`: a client that connects and sends nothing must not wedge this
            // single-threaded loop on an unbounded `recv`. A request arrives whole within
            // microseconds over loopback, so the bound never cuts a real one short.
            var timeout = timeval(tv_sec: 2, tv_usec: 0)
            setsockopt(clientFD, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
            // The backstop beside `_sendAll`'s `MSG_NOSIGNAL` (`_ZOrderServer` says why both): a
            // reply to a peer that already hung up must not raise SIGPIPE and end the app.
            var noSigPipe: Int32 = 1
            setsockopt(clientFD, SOL_SOCKET, SO_NOSIGPIPE, &noSigPipe, socklen_t(MemoryLayout<Int32>.size))
            _handleConnection(clientFD)
            close(clientFD)
        }
    }

    private func _handleConnection(_ fd: Int32) {
        guard let request = _readRequest(fd) else {
            _writeJSON(fd, status: 400, object: ["status": "error", "message": "bad request"])
            return
        }
        guard let token else {
            _writeJSON(fd, status: 401, object: [
                "status": "error",
                "message": "unauthorized: the app was launched without BAJUTSU_WEBVIEW_TOKEN;"
                    + " update Bajutsu to a version that sends it",
            ])
            return
        }
        guard CollectorSigning.matches(token, request.token) else {
            _writeJSON(fd, status: 401, object: ["status": "error", "message": "unauthorized"])
            return
        }
        _route(fd, method: request.method, path: request.path, body: request.body)
    }

    // MARK: - Routing

    private func _route(_ fd: Int32, method: String, path: String, body: Data?) {
        if method == "GET", path.hasPrefix("/webview/dom") {
            _handleDOM(fd, path: path)
        } else if method == "POST", path == "/webview/tap" {
            _handleTap(fd, body: body)
        } else if method == "POST", path == "/webview/type" {
            _handleType(fd, body: body)
        } else if method == "POST", path == "/webview/scroll" {
            _handleScroll(fd, body: body)
        } else if method == "GET", path == "/health" {
            _writeJSON(fd, status: 200, object: ["status": "ready"])
        } else {
            _writeJSON(fd, status: 404, object: ["status": "error", "message": "not found"])
        }
    }

    private func _handleDOM(_ fd: Int32, path: String) {
        guard let id = _queryParam(path, key: "id") else {
            _writeJSON(fd, status: 400, object: ["status": "error", "message": "missing id param"])
            return
        }

        #if canImport(WebKit)
        let semaphore = DispatchSemaphore(value: 0)
        var elements: [[String: Any]] = []
        var found = false

        DispatchQueue.main.async {
            guard let wv = BajutsuWebView.findWebView(id: id) else {
                semaphore.signal()
                return
            }
            found = true
            wv.evaluateJavaScript(BajutsuWebView.queryJS) { result, _ in
                if let records = result as? [[String: Any]] {
                    elements = records
                }
                semaphore.signal()
            }
        }
        semaphore.wait()
        // A missing view is an error, not an empty page: an empty list would surface only later, as
        // "element not found", without naming the identifier `within` asked for.
        guard found else {
            _writeJSON(fd, status: 404, object: [
                "status": "error", "message": "no WKWebView with accessibilityIdentifier '\(id)'",
            ])
            return
        }
        _writeJSON(fd, status: 200, object: ["elements": elements])
        #else
        _writeJSON(fd, status: 200, object: ["elements": []])
        #endif
    }

    private func _handleTap(_ fd: Int32, body: Data?) {
        guard let body,
              let json = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
              let id = json["id"] as? String,
              let rawPoint = json["point"] as? [Any],
              rawPoint.count == 2,
              let x = (rawPoint[0] as? NSNumber)?.doubleValue,
              let y = (rawPoint[1] as? NSNumber)?.doubleValue else {
            _writeJSON(fd, status: 400, object: ["status": "error", "message": "invalid body"])
            return
        }

        #if canImport(WebKit)
        let semaphore = DispatchSemaphore(value: 0)
        var tapResult = "error"

        DispatchQueue.main.async {
            guard let wv = BajutsuWebView.findWebView(id: id) else {
                semaphore.signal()
                return
            }
            wv.evaluateJavaScript(BajutsuWebView.tapJS(x: x, y: y)) { result, _ in
                if let r = result as? String { tapResult = r }
                semaphore.signal()
            }
        }
        semaphore.wait()
        _writeJSON(fd, status: 200, object: ["status": tapResult == "ok" ? "ok" : "not-found"])
        #else
        _writeJSON(fd, status: 200, object: ["status": "error", "message": "WebKit not available"])
        #endif
    }

    private func _handleType(_ fd: Int32, body: Data?) {
        guard let body,
              let json = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
              let id = json["id"] as? String,
              let text = json["text"] as? String else {
            _writeJSON(fd, status: 400, object: ["status": "error", "message": "invalid body"])
            return
        }

        #if canImport(WebKit)
        let semaphore = DispatchSemaphore(value: 0)
        var typeResult = "error"

        DispatchQueue.main.async {
            guard let wv = BajutsuWebView.findWebView(id: id) else {
                semaphore.signal()
                return
            }
            wv.evaluateJavaScript(BajutsuWebView.typeJS(text: text)) { result, _ in
                if let r = result as? String { typeResult = r }
                semaphore.signal()
            }
        }
        semaphore.wait()
        _writeJSON(fd, status: 200, object: ["status": typeResult == "ok" ? "ok" : typeResult])
        #else
        _writeJSON(fd, status: 200, object: ["status": "error", "message": "WebKit not available"])
        #endif
    }

    private func _handleScroll(_ fd: Int32, body: Data?) {
        guard let body,
              let json = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
              let id = json["id"] as? String,
              let elementId = json["elementId"] as? String else {
            _writeJSON(fd, status: 400, object: ["status": "error", "message": "invalid body"])
            return
        }

        #if canImport(WebKit)
        let semaphore = DispatchSemaphore(value: 0)
        var scrollResult = "error"

        DispatchQueue.main.async {
            guard let wv = BajutsuWebView.findWebView(id: id) else {
                semaphore.signal()
                return
            }
            wv.evaluateJavaScript(BajutsuWebView.scrollJS(elementId: elementId)) { result, _ in
                if let r = result as? String { scrollResult = r }
                semaphore.signal()
            }
        }
        semaphore.wait()
        _writeJSON(fd, status: 200, object: ["status": scrollResult == "ok" ? "ok" : scrollResult])
        #else
        _writeJSON(fd, status: 200, object: ["status": "error", "message": "WebKit not available"])
        #endif
    }

    // MARK: - HTTP helpers

    private func _queryParam(_ path: String, key: String) -> String? {
        guard let qIndex = path.firstIndex(of: "?") else { return nil }
        let query = path[path.index(after: qIndex)...]
        for pair in query.split(separator: "&") {
            let kv = pair.split(separator: "=", maxSplits: 1)
            guard kv.count == 2, kv[0] == key else { continue }
            return String(kv[1]).removingPercentEncoding
        }
        return nil
    }

    private func _readRequest(_ fd: Int32) -> (method: String, path: String, token: String, body: Data?)? {
        var buf = Data()
        var byte = [UInt8](repeating: 0, count: 1)
        while buf.count < 8192 {
            let n = recv(fd, &byte, 1, 0)
            if n <= 0 { return nil }
            buf.append(byte[0])
            if buf.count >= 4, buf.suffix(4) == Data([0x0D, 0x0A, 0x0D, 0x0A]) { break }
        }
        guard let header = String(data: buf, encoding: .utf8) else { return nil }
        let lines = header.components(separatedBy: "\r\n")
        guard let first = lines.first else { return nil }
        let parts = first.split(separator: " ", maxSplits: 2)
        guard parts.count >= 2 else { return nil }

        var contentLength = 0
        var bearer = ""
        for line in lines.dropFirst() {
            if line.lowercased().hasPrefix("content-length:") {
                let val = line.dropFirst("content-length:".count).trimmingCharacters(in: .whitespaces)
                contentLength = min(Int(val) ?? 0, 65536)
            } else if line.lowercased().hasPrefix("authorization:") {
                let value = line.dropFirst("authorization:".count).trimmingCharacters(in: .whitespaces)
                guard value.lowercased().hasPrefix("bearer ") else { continue }
                bearer = String(value.dropFirst("bearer ".count))
            }
        }

        var body: Data?
        if contentLength > 0 {
            var bodyBuf = Data(count: contentLength)
            var total = 0
            bodyBuf.withUnsafeMutableBytes { ptr in
                guard let base = ptr.baseAddress else { return }
                while total < contentLength {
                    let n = recv(fd, base + total, contentLength - total, 0)
                    if n <= 0 { break }
                    total += n
                }
            }
            if total == contentLength { body = bodyBuf }
        }

        return (String(parts[0]), String(parts[1]), bearer, body)
    }

    private func _writeJSON(_ fd: Int32, status: Int, object: [String: Any]) {
        let data = (try? JSONSerialization.data(withJSONObject: object)) ?? Data()
        let statusText: String
        switch status {
        case 200: statusText = "OK"
        case 400: statusText = "Bad Request"
        case 401: statusText = "Unauthorized"
        case 404: statusText = "Not Found"
        default: statusText = "Error"
        }
        var header = "HTTP/1.1 \(status) \(statusText)\r\n"
        header += "Content-Type: application/json\r\n"
        header += "Content-Length: \(data.count)\r\n"
        header += "Connection: close\r\n\r\n"
        Self._sendAll(fd, Data(header.utf8))
        Self._sendAll(fd, data)
    }

    static func _sendAll(_ fd: Int32, _ data: Data) {
        data.withUnsafeBytes { ptr in
            guard var base = ptr.baseAddress else { return }
            var remaining = data.count
            while remaining > 0 {
                // MSG_NOSIGNAL, not only the connection's SO_NOSIGPIPE, which fails to land on a
                // peer that reset before the accept loop reached it.
                let n = send(fd, base, remaining, MSG_NOSIGNAL)
                if n <= 0 { break }
                base += n
                remaining -= n
            }
        }
    }

    enum _Error: Error {
        case socketFailed
        case bindFailed
        case listenFailed
    }
}
