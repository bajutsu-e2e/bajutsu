import Foundation

#if canImport(WebKit)
    import WebKit
#endif

extension BridgeServer {
    private static let pointDimensions: Int = 2

    internal func handleDOM(_ descriptor: Int32, path: String) {
        guard let id = self.queryParam(path, key: "id") else {
            self.writeJSON(descriptor, status: .badRequest, object: ["status": "error", "message": "missing id param"])
            return
        }

        #if canImport(WebKit)
            let evaluation = self.evaluate(BajutsuWebView.queryJS, inWebView: id)
            // A missing view is an error, not an empty page: an empty list would surface only later, as
            // "element not found", without naming the identifier `within` asked for.
            guard evaluation.found else {
                self.writeJSON(
                    descriptor,
                    status: .notFound,
                    object: [
                        "status": "error", "message": "no WKWebView with accessibilityIdentifier '\(id)'",
                    ]
                )
                return
            }
            let elements: [[String: Any]] = evaluation.result as? [[String: Any]] ?? []
            self.writeJSON(descriptor, status: .success, object: ["elements": elements])
        #else
            self.writeJSON(descriptor, status: .success, object: ["elements": []])
        #endif
    }

    internal func handleTap(_ descriptor: Int32, body: Data?) {
        let json: [String: Any] = self.jsonObject(body)
        guard let id = json["id"] as? String,
            let rawPoint = json["point"] as? [Any],
            let point = self.coordinates(rawPoint)
        else {
            self.rejectBody(descriptor)
            return
        }

        #if canImport(WebKit)
            let script: String = BajutsuWebView.tapJS(x: point.horizontal, y: point.vertical)
            let tapResult: String = self.evaluate(script, inWebView: id).result as? String ?? "error"
            self.writeJSON(descriptor, status: .success, object: ["status": tapResult == "ok" ? "ok" : "not-found"])
        #else
            rejectWithoutWebKit(descriptor)
        #endif
    }

    internal func handleType(_ descriptor: Int32, body: Data?) {
        let json: [String: Any] = self.jsonObject(body)
        guard let id = json["id"] as? String,
            let text = json["text"] as? String
        else {
            self.rejectBody(descriptor)
            return
        }

        #if canImport(WebKit)
            let script: String = BajutsuWebView.typeJS(text: text)
            let typeResult: String = self.evaluate(script, inWebView: id).result as? String ?? "error"
            self.writeJSON(descriptor, status: .success, object: ["status": typeResult])
        #else
            rejectWithoutWebKit(descriptor)
        #endif
    }

    internal func handleScroll(_ descriptor: Int32, body: Data?) {
        let json: [String: Any] = self.jsonObject(body)
        guard let id = json["id"] as? String,
            let elementId = json["elementId"] as? String
        else {
            self.rejectBody(descriptor)
            return
        }

        #if canImport(WebKit)
            let script: String = BajutsuWebView.scrollJS(elementId: elementId)
            let scrollResult: String = self.evaluate(script, inWebView: id).result as? String ?? "error"
            self.writeJSON(descriptor, status: .success, object: ["status": scrollResult])
        #else
            rejectWithoutWebKit(descriptor)
        #endif
    }

    /// The body as a JSON object, empty when it is none, so the caller's key lookups reject it.
    private func jsonObject(_ body: Data?) -> [String: Any] {
        body.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
    }

    private func coordinates(_ rawPoint: [Any]) -> (horizontal: Double, vertical: Double)? {
        // `NSNumber` is what `JSONSerialization` yields, and it reads an integer or a fraction alike.
        // swiftlint:disable:next legacy_objc_type
        let numbers: [Double] = rawPoint.compactMap { ($0 as? NSNumber)?.doubleValue }
        guard rawPoint.count == Self.pointDimensions, let horizontal = numbers.first, numbers.count == rawPoint.count,
            let vertical = numbers.last
        else {
            return nil
        }
        return (horizontal, vertical)
    }

    private func rejectBody(_ descriptor: Int32) {
        self.writeJSON(descriptor, status: .badRequest, object: ["status": "error", "message": "invalid body"])
    }

    #if canImport(WebKit)
        /// Run `script` on the main thread in the named WebView, blocking until it answers.
        private func evaluate(_ script: String, inWebView id: String) -> (found: Bool, result: Any?) {
            let semaphore: DispatchSemaphore = .init(value: 0)
            var found: Bool = false
            var answer: Any?

            DispatchQueue.main.async {
                guard let webView = BajutsuWebView.findWebView(id: id) else {
                    semaphore.signal()
                    return
                }
                found = true
                webView.evaluateJavaScript(script) { result, _ in
                    answer = result
                    semaphore.signal()
                }
            }
            semaphore.wait()
            return (found, answer)
        }
    #else
        private func rejectWithoutWebKit(_ descriptor: Int32) {
            self.writeJSON(
                descriptor,
                status: .success,
                object: ["status": "error", "message": "WebKit not available"]
            )
        }
    #endif
}
