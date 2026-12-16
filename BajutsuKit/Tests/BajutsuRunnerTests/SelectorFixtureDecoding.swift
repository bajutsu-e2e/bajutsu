import Foundation

@testable import BajutsuRunner

/// Reads the language-neutral selector fixture's JSON into the resolver's own types.
internal enum SelectorFixtureDecoding {
    internal struct Unsupported: Error {
        internal let reason: String
    }

    /// x, y, width, height.
    private static let frameCount: Int = 4
    /// The selector fields `matches` reads that the BE-0408 wire `Selector` cannot express.
    private static let offSchemaKeys: Set<String> = ["css", "tag"]
    private static let knownKeys: Set<String> = [
        "id", "idMatches", "label", "labelMatches", "traits", "value", "within", "index",
    ]

    internal static func element(_ raw: JSONObject) throws -> ResolvableElement {
        let frame: [Double] = raw["frame"] as? [Double] ?? []
        guard frame.count == Self.frameCount else {
            throw Unsupported(reason: "frame is not four numbers")
        }
        return ResolvableElement(
            identifier: raw["identifier"] as? String,
            label: raw["label"] as? String,
            value: raw["value"] as? String,
            traits: raw["traits"] as? [String] ?? [],
            frame: frame
        )
    }

    internal static func selector(_ any: Any?) throws -> SelectorSpec {
        guard let raw = any as? JSONObject else {
            throw Unsupported(reason: "selector not an object")
        }
        if let key = raw.keys.first(where: Self.offSchemaKeys.contains) {
            throw Unsupported(reason: "uses `\(key)`, outside the wire schema")
        }
        if let key = raw.keys.first(where: { !Self.knownKeys.contains($0) }) {
            throw Unsupported(reason: "unknown selector key `\(key)`")
        }
        // SelectorSpec cannot tell an explicit JSON null from an absent field.
        if let key = raw.first(where: { $0.value is NSNull })?.key {
            throw Unsupported(reason: "`\(key)` is null")
        }
        return SelectorSpec(
            id: try Self.candidates(raw["id"]),
            idMatches: try Self.candidates(raw["idMatches"]),
            label: raw["label"] as? String,
            labelMatches: raw["labelMatches"] as? String,
            traits: raw["traits"] as? [String],
            value: raw["value"] as? String,
            within: try raw["within"].map(Self.selector),
            index: raw["index"] as? Int
        )
    }

    /// A bare string on the wire is a one-candidate list (BE-0221).
    private static func candidates(_ any: Any?) throws -> [String]? {
        // swiftlint:disable:previous discouraged_optional_collection
        switch any {
        case nil:
            return nil

        case let single as String:
            return [single]

        case let list as [String]:
            return list

        default:
            throw Unsupported(reason: "id candidates are neither a string nor a string list")
        }
    }
}
