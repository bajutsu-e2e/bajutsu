import Foundation
import XCTest
@testable import BajutsuRunner

/// Replays the host's language-neutral selector fixture (`tests/fixtures/be0408/`) against the
/// Swift resolver, the same cases `tests/test_selector_fixtures.py` replays against the Python
/// reference, so the two can only agree or fail.
final class SelectorResolverFixtureTests: XCTestCase {
    private struct Unsupported: Error { let reason: String }

    /// The fixture is not a SwiftPM resource: it belongs to the Python suite, so it is read in
    /// place from the repository root four levels above this file.
    private static var fixtureURL: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("tests/fixtures/be0408/selector_resolution.json")
    }

    func testEveryFixtureCaseMatchesThePythonReference() throws {
        let data = try Data(contentsOf: Self.fixtureURL)
        let root = try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(root["schema"] as? Int, 1, "unsupported fixture schema")
        let cases = try XCTUnwrap(root["cases"] as? [[String: Any]])

        var passed = 0
        var failed: [String] = []
        var skipped: [String] = []
        for raw in cases {
            let name = raw["name"] as? String ?? "<unnamed>"
            let elements: [ResolvableElement]
            let selector: SelectorSpec
            do {
                elements = try (raw["elements"] as? [[String: Any]] ?? []).map(Self.element)
                selector = try Self.selector(raw["selector"])
            } catch let unsupported as Unsupported {
                skipped.append("\(name): \(unsupported.reason)")
                continue
            }
            let mismatches = Self.check(raw, elements, selector)
            if mismatches.isEmpty {
                passed += 1
            } else {
                failed.append(name)
                for mismatch in mismatches { XCTFail("\(name): \(mismatch)") }
            }
        }
        // A skip is a case the wire schema cannot carry; reporting it keeps the replay from
        // claiming coverage it does not have.
        for skip in skipped {
            XCTContext.runActivity(named: "skipped \(skip)") { _ in }
        }
        print(
            "SelectorResolverFixtureTests: \(cases.count) cases, \(passed) passed, "
                + "\(failed.count) failed, \(skipped.count) skipped"
                + (skipped.isEmpty ? "" : " [\(skipped.joined(separator: "; "))]"))
        XCTAssertGreaterThan(passed, 0, "no fixture case was replayed")
    }

    /// The selector fields `matches` reads that the BE-0408 wire `Selector` cannot express.
    private static let offSchemaKeys: Set<String> = ["css", "tag"]
    private static let knownKeys: Set<String> = [
        "id", "idMatches", "label", "labelMatches", "traits", "value", "within", "index",
    ]

    private static func check(
        _ raw: [String: Any], _ elements: [ResolvableElement], _ selector: SelectorSpec
    ) -> [String] {
        var mismatches: [String] = []
        if raw["findAll"] == nil && raw["resolveUnique"] == nil {
            mismatches.append("neither findAll nor resolveUnique is asserted")
        }
        if let expect = raw["findAll"] as? [String: Any] {
            let want = (expect["identifiers"] as? [Any] ?? []).map { $0 as? String }
            do {
                let got = try SelectorResolver.findAll(elements, selector).map {
                    elements[$0].identifier
                }
                if got != want { mismatches.append("findAll \(got) != \(want)") }
            } catch {
                mismatches.append("findAll threw \(error)")
            }
        }
        if let expect = raw["resolveUnique"] as? [String: Any] {
            let outcome = expect["outcome"] as? String
            let result = SelectorResolver.resolveUnique(elements, selector)
            switch (outcome, result) {
            case ("resolved", .success(let i)):
                if elements[i].identifier != expect["identifier"] as? String {
                    mismatches.append("resolved \(String(describing: elements[i].identifier))")
                }
                if let frame = expect["frame"] as? [NSNumber],
                    elements[i].frame != frame.map(\.doubleValue)
                {
                    mismatches.append("resolved frame \(elements[i].frame) != \(frame)")
                }
            case ("notFound", .failure(.notFound(let message))):
                // The same classification the Python replay derives from its own message.
                let isOutOfRange = message.contains("out of range")
                if isOutOfRange != (expect["reason"] as? String == "outOfRange") {
                    mismatches.append("notFound reason: \(message)")
                }
            case ("ambiguous", .failure(.ambiguous)):
                break
            default:
                mismatches.append("expected \(outcome ?? "?"), got \(result)")
            }
        }
        return mismatches
    }

    private static func element(_ raw: [String: Any]) throws -> ResolvableElement {
        let frame = (raw["frame"] as? [NSNumber] ?? []).map(\.doubleValue)
        guard frame.count == 4 else { throw Unsupported(reason: "frame is not four numbers") }
        return ResolvableElement(
            identifier: raw["identifier"] as? String, label: raw["label"] as? String,
            value: raw["value"] as? String, traits: raw["traits"] as? [String] ?? [], frame: frame)
    }

    private static func selector(_ any: Any?) throws -> SelectorSpec {
        guard let raw = any as? [String: Any] else { throw Unsupported(reason: "selector not an object") }
        if let key = raw.keys.first(where: offSchemaKeys.contains) {
            throw Unsupported(reason: "uses `\(key)`, outside the wire schema")
        }
        if let key = raw.keys.first(where: { !knownKeys.contains($0) }) {
            throw Unsupported(reason: "unknown selector key `\(key)`")
        }
        // SelectorSpec cannot tell an explicit JSON null from an absent field.
        if let key = raw.first(where: { $0.value is NSNull })?.key {
            throw Unsupported(reason: "`\(key)` is null")
        }
        return SelectorSpec(
            id: try candidates(raw["id"]), idMatches: try candidates(raw["idMatches"]),
            label: raw["label"] as? String, labelMatches: raw["labelMatches"] as? String,
            traits: raw["traits"] as? [String], value: raw["value"] as? String,
            within: try raw["within"].map(selector), index: raw["index"] as? Int)
    }

    /// A bare string on the wire is a one-candidate list (BE-0221).
    private static func candidates(_ any: Any?) throws -> [String]? {
        switch any {
        case nil: return nil
        case let s as String: return [s]
        case let list as [String]: return list
        default: throw Unsupported(reason: "id candidates are neither a string nor a string list")
        }
    }

    // MARK: - Engine edges the fixture does not reach

    /// Expected values are CPython 3.13 `fnmatch.fnmatchcase(text, pattern)` outputs.
    func testIdMatchesAgreesWithFnmatchcaseOnSetAndWildcardEdges() throws {
        let cases: [(String, String, Bool)] = [
            ("a.b", "a.*", true), ("a/b", "a*b", true), ("a\nb", "a?b", true),
            ("ab", "a[!]b", false), ("a]", "a[]]", true), ("a-", "a[a-]", true),
            ("a-", "a[-z]", true), ("b", "[c-a]", false), ("x", "[c-a]", false),
            ("!", "[!]", false), ("[", "[", true), ("a[", "a[", true), ("ab", "a[!b]", false),
            ("ac", "a[!b]", true), ("m", "[a-z]", true), ("M", "[a-z]", false),
            ("-", "[a-c-e]", true), ("d", "[a-c-e]", false), ("e", "[a-c-e]", true),
            ("\\", "[\\]", true), ("&", "[&&]", true), ("Ab", "a*", false),
            ("row.10", "row.?", false),
            ("\u{E9}", "\u{E9}", true), ("e\u{301}", "\u{E9}", false),
        ]
        for (text, pattern, want) in cases {
            let el = ResolvableElement(identifier: text, label: nil, value: nil, traits: [], frame: [0, 0, 1, 1])
            let got = try SelectorResolver.findAll([el], SelectorSpec(idMatches: [pattern])) == [0]
            XCTAssertEqual(got, want, "fnmatchcase(\(text.debugDescription), \(pattern.debugDescription))")
        }
    }

    /// Python compares code points; Swift's `String ==` would call these two spellings equal.
    func testExactLabelComparesCodePointsNotCanonicalEquivalence() {
        let nfd = ResolvableElement(identifier: "x", label: "e\u{301}", value: nil, traits: [], frame: [0, 0, 1, 1])
        XCTAssertEqual(
            SelectorResolver.resolveUnique([nfd], SelectorSpec(label: "\u{E9}")),
            .failure(.notFound("no match")))
    }

    func testUncompilableLabelMatchesIsReportedOnlyWhenAnElementReachesIt() {
        let el = ResolvableElement(identifier: "x", label: "L", value: nil, traits: [], frame: [0, 0, 1, 1])
        XCTAssertEqual(
            SelectorResolver.resolveUnique([el], SelectorSpec(labelMatches: "(")),
            .failure(.invalidPattern("(")))
        XCTAssertEqual(
            SelectorResolver.resolveUnique([el], SelectorSpec(id: ["y"], labelMatches: "(")),
            .failure(.notFound("no match")))
    }
}
