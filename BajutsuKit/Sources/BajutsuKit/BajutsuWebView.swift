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
    private static var server: BridgeServer?

    // MARK: - JS

    /// The same page-walk JavaScript the Playwright backend uses (bajutsu/common/drivers/dom.py QUERY_JS).
    ///
    /// Kept byte-for-byte equal to it, IIFE wrapper aside; tests/test_dom_query_js_sync.py enforces that.
    internal static let queryJS: String = """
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

    /// Start the bridge if `BAJUTSU_WEBVIEW_PORT` is present.
    ///
    /// Call from `BajutsuNet.startIfEnabled()`.
    internal static func startIfEnabled(
        environment: [String: String]
    ) {
        guard let raw = environment["BAJUTSU_WEBVIEW_PORT"],
            let port = UInt16(raw)
        else {
            return
        }
        // A host from before the token names a port and no secret. The bridge still binds, and
        // refuses every request: a 401 that says what is missing tells that host to upgrade, where
        // a refused connection would read as an app that never linked BajutsuKit.
        let token: String? = environment["BAJUTSU_WEBVIEW_TOKEN"].flatMap { $0.isEmpty ? nil : $0 }
        let srv: BridgeServer = .init(token: token)
        do {
            try srv.start(port: port)
            server = srv
        } catch {
            // Non-fatal: the bridge is test infrastructure, not app functionality.
        }
    }

    internal static func stop() {
        server?.stop()
        server = nil
    }

    // A bare string is a JSON fragment: without `.fragmentsAllowed`, `JSONSerialization` raises an
    // Objective-C exception, which `try?` cannot catch, and the app aborts on every type or scroll.
    private static func jsonEncode(_ text: String) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: text, options: .fragmentsAllowed),
            let json = String(data: data, encoding: .utf8)
        else {
            return "\"\""
        }
        return json
    }

    /// JavaScript template to click a point inside the WebView.
    ///
    /// A script `click()` moves no focus, unlike a finger, so a field tapped here would leave
    /// `typeJS` with nothing focused; focusing the element first lets `type: { into: }` work, as it
    /// does on Android, where the tap is a real touch (BE-0482).
    internal static func tapJS(x pointX: Double, y pointY: Double) -> String {
        """
        (() => {
          const el = document.elementFromPoint(\(pointX), \(pointY));
          if (!el) return 'not-found';
          if (typeof el.focus === 'function') el.focus();
          el.click();
          return 'ok';
        })()
        """
    }

    /// JavaScript template to type text into the currently focused element.
    internal static func typeJS(text: String) -> String {
        let json: String = jsonEncode(text)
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
    internal static func scrollJS(elementId: String) -> String {
        let json: String = jsonEncode(elementId)
        return """
            (() => {
              const el = document.querySelector('[data-testid="' + CSS.escape(\(json)) + '"]');
              if (!el) return 'not-found';
              el.scrollIntoView({ behavior: 'instant', block: 'center' });
              return 'ok';
            })()
            """
    }

    // MARK: - View hierarchy

    #if canImport(UIKit) && canImport(WebKit)
        /// Find a WKWebView in the view hierarchy matching the given accessibility identifier.
        @MainActor
        internal static func findWebView(id: String) -> WKWebView? {
            guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene,
                let window = scene.windows.first(where: \.isKeyWindow)
            else {
                return nil
            }
            return findWebView(in: window, id: id)
        }

        @MainActor
        private static func findWebView(in view: UIView, id: String) -> WKWebView? {
            if let webView = view as? WKWebView, webView.accessibilityIdentifier == id {
                return webView
            }
            for child in view.subviews {
                if let found = findWebView(in: child, id: id) {
                    return found
                }
            }
            return nil
        }
    #elseif canImport(AppKit) && canImport(WebKit)
        @MainActor
        internal static func findWebView(id: String) -> WKWebView? {
            guard let window = NSApplication.shared.keyWindow else {
                return nil
            }
            return findWebView(in: window.contentView, id: id)
        }

        @MainActor
        private static func findWebView(in view: NSView?, id: String) -> WKWebView? {
            guard let view else {
                return nil
            }
            if let webView = view as? WKWebView, webView.accessibilityIdentifier() == id {
                return webView
            }
            for child in view.subviews {
                if let found = findWebView(in: child, id: id) {
                    return found
                }
            }
            return nil
        }
    #endif
}
