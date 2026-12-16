import XCTest

@testable import BajutsuRunner

/// The engine edges the selector fixture does not reach.
internal final class SelectorResolverEdgeTests: XCTestCase {
    private func element(identifier: String, label: String?) -> ResolvableElement {
        ResolvableElement(identifier: identifier, label: label, value: nil, traits: [], frame: [0, 0, 1, 1])
    }

    /// Expected values are CPython 3.13 `fnmatch.fnmatchcase(text, pattern)` outputs.
    internal func testIdMatchesAgreesWithFnmatchcaseOnSetAndWildcardEdges() throws {
        let matching: [(String, String)] = [
            ("a.b", "a.*"), ("a/b", "a*b"), ("a\nb", "a?b"), ("a]", "a[]]"), ("a-", "a[a-]"),
            ("a-", "a[-z]"), ("[", "["), ("a[", "a["), ("ac", "a[!b]"), ("m", "[a-z]"),
            ("-", "[a-c-e]"), ("e", "[a-c-e]"), ("\\", "[\\]"), ("&", "[&&]"), ("\u{E9}", "\u{E9}"),
        ]
        let failing: [(String, String)] = [
            ("ab", "a[!]b"), ("b", "[c-a]"), ("x", "[c-a]"), ("!", "[!]"), ("ab", "a[!b]"),
            ("M", "[a-z]"), ("d", "[a-c-e]"), ("Ab", "a*"), ("row.10", "row.?"), ("e\u{301}", "\u{E9}"),
        ]
        for (cases, want) in [(matching, true), (failing, false)] {
            for (text, pattern) in cases {
                let found: [Int] = try SelectorResolver.findAll(
                    [self.element(identifier: text, label: nil)],
                    SelectorSpec(idMatches: [pattern])
                )
                XCTAssertEqual(
                    found == [0],
                    want,
                    "fnmatchcase(\(text.debugDescription), \(pattern.debugDescription))"
                )
            }
        }
    }

    /// Python compares code points; Swift's `String ==` would call these two spellings equal.
    internal func testExactLabelComparesCodePointsNotCanonicalEquivalence() {
        let nfd: ResolvableElement = self.element(identifier: "x", label: "e\u{301}")
        XCTAssertEqual(
            SelectorResolver.resolveUnique([nfd], SelectorSpec(label: "\u{E9}")),
            .failure(.notFound("no match"))
        )
    }

    internal func testUncompilableLabelMatchesIsReportedOnlyWhenAnElementReachesIt() {
        let element: ResolvableElement = self.element(identifier: "x", label: "L")
        XCTAssertEqual(
            SelectorResolver.resolveUnique([element], SelectorSpec(labelMatches: "(")),
            .failure(.invalidPattern("("))
        )
        XCTAssertEqual(
            SelectorResolver.resolveUnique([element], SelectorSpec(id: ["y"], labelMatches: "(")),
            .failure(.notFound("no match"))
        )
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
