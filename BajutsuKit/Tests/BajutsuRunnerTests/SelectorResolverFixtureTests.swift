import Foundation
import XCTest

@testable import BajutsuRunner

/// Replays the host's language-neutral selector fixture (`tests/fixtures/be0408/`) against the
/// Swift resolver, the same cases `tests/test_selector_fixtures.py` replays against the Python
/// reference, so the two can only agree or fail.
internal final class SelectorResolverFixtureTests: XCTestCase {
    /// The fixture is not a SwiftPM resource: it belongs to the Python suite, so it is read in
    /// place from the repository root four levels above this file.
    private static var fixtureURL: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("tests/fixtures/be0408/selector_resolution.json")
    }

    internal func testEveryFixtureCaseMatchesThePythonReference() throws {
        let data: Data = try Data(contentsOf: Self.fixtureURL)
        let root: JSONObject = try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? JSONObject)
        XCTAssertEqual(root["schema"] as? Int, 1, "unsupported fixture schema")
        let cases: JSONArray = try XCTUnwrap(root["cases"] as? JSONArray)

        var passed: Int = 0
        var failed: [String] = []
        var skipped: [String] = []
        for raw in cases {
            let name: String = raw["name"] as? String ?? "<unnamed>"
            let elements: [ResolvableElement]
            let selector: SelectorSpec
            do {
                elements = try (raw["elements"] as? JSONArray ?? []).map(SelectorFixtureDecoding.element)
                selector = try SelectorFixtureDecoding.selector(raw["selector"])
            } catch let unsupported as SelectorFixtureDecoding.Unsupported {
                skipped.append("\(name): \(unsupported.reason)")
                continue
            }
            let mismatches: [String] = self.check(raw, elements, selector)
            if mismatches.isEmpty {
                passed += 1
            } else {
                failed.append(name)
                for mismatch in mismatches {
                    XCTFail("\(name): \(mismatch)")
                }
            }
        }
        // Every case must replay: a skip is a case the wire schema cannot carry, and the resolver
        // would then claim parity on fewer cases than the host's suite checks.
        XCTAssertEqual(skipped, [], "fixture cases the replay could not carry")
        XCTAssertFalse(cases.isEmpty, "the fixture holds no cases")
        XCTAssertEqual(passed + failed.count, cases.count, "every fixture case replays")
        XCTAssertEqual(passed, cases.count, "failed: \(failed)")
    }

    private func check(
        _ raw: JSONObject,
        _ elements: [ResolvableElement],
        _ selector: SelectorSpec
    ) -> [String] {
        var mismatches: [String] = []
        if raw["findAll"] == nil, raw["resolveUnique"] == nil {
            mismatches.append("neither findAll nor resolveUnique is asserted")
        }
        if let expect = raw["findAll"] as? JSONObject {
            mismatches += self.checkFindAll(expect, elements, selector)
        }
        if let expect = raw["resolveUnique"] as? JSONObject {
            mismatches += self.checkResolveUnique(expect, elements, selector)
        }
        return mismatches
    }

    private func checkFindAll(
        _ expect: JSONObject,
        _ elements: [ResolvableElement],
        _ selector: SelectorSpec
    ) -> [String] {
        let want: [String?] = (expect["identifiers"] as? [Any] ?? []).map { $0 as? String }
        do {
            let got: [String?] = try SelectorResolver.findAll(elements, selector).map { elements[$0].identifier }
            return got == want ? [] : ["findAll \(got) != \(want)"]
        } catch {
            return ["findAll threw \(error)"]
        }
    }

    private func checkResolveUnique(
        _ expect: JSONObject,
        _ elements: [ResolvableElement],
        _ selector: SelectorSpec
    ) -> [String] {
        let outcome: String? = expect["outcome"] as? String
        let result: Result<Int, SelectorFailure> = SelectorResolver.resolveUnique(elements, selector)
        var mismatches: [String] = []
        switch (outcome, result) {
        case ("resolved", .success(let index)):
            if elements[index].identifier != expect["identifier"] as? String {
                mismatches.append("resolved \(String(describing: elements[index].identifier))")
            }
            if let frame = expect["frame"] as? [Double], elements[index].frame != frame {
                mismatches.append("resolved frame \(elements[index].frame) != \(frame)")
            }

        case ("notFound", .failure(.notFound(let message))):
            // The same classification the Python replay derives from its own message.
            let isOutOfRange: Bool = message.contains("out of range")
            if isOutOfRange != (expect["reason"] as? String == "outOfRange") {
                mismatches.append("notFound reason: \(message)")
            }

        case ("ambiguous", .failure(.ambiguous)):
            break

        default:
            mismatches.append("expected \(outcome ?? "?"), got \(result)")
        }
        return mismatches
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
