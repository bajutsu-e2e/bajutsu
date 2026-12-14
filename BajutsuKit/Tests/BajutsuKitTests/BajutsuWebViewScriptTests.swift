import XCTest

@testable import BajutsuKit

/// The bridge's script templates (BE-0037), which a `web:` block runs inside the page.
///
/// Building one used to abort the app: a bare string handed to `JSONSerialization` raises an Objective-C
/// exception that `try?` cannot catch (BE-0482 found it on the showcase's first WebView screen).
internal final class BajutsuWebViewScriptTests: XCTestCase {
    internal func testTypeEmbedsTheTextAsAJSONStringLiteral() {
        let script: String = BajutsuWebView.typeJS(text: "a \"quoted\" name")
        XCTAssertTrue(script.contains(#"el.value += "a \"quoted\" name";"#), script)
    }

    internal func testScrollQuotesTheTestIDSoADottedIDIsAValidSelector() {
        let script: String = BajutsuWebView.scrollJS(elementId: "web.name")
        // `[data-testid=web.name]` is no valid CSS selector; the value must reach it quoted.
        XCTAssertTrue(script.contains(#"'[data-testid="' + CSS.escape("web.name") + '"]'"#), script)
    }

    internal func testTapFocusesTheElementBeforeClickingIt() throws {
        let script: String = BajutsuWebView.tapJS(x: 1, y: 2)
        let focus = try XCTUnwrap(script.range(of: "el.focus()"))
        let click = try XCTUnwrap(script.range(of: "el.click()"))
        XCTAssertLessThan(focus.lowerBound, click.lowerBound)
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
