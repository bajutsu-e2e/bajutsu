/// The Swift port of `find_all` / `resolve_unique`
/// (`bajutsu/common/drivers/base/_functions.py`), pinned by `tests/fixtures/be0408/`.
public enum SelectorResolver {
    private static let otherTrait: String = "other"

    /// Indices into `elements` of every match, in `elements` order.
    public static func findAll(
        _ elements: [ResolvableElement],
        _ selector: SelectorSpec
    ) throws -> [Int] {
        let matcher = SelectorMatcher()
        return try matcher.findAll(elements, selector)
    }

    /// The index into `elements` of the one element the selector resolves to.
    public static func resolveUnique(
        _ elements: [ResolvableElement],
        _ selector: SelectorSpec
    ) -> Result<Int, SelectorFailure> {
        let found: [Int]
        do {
            found = try Self.findAll(elements, selector)
        } catch let failure as SelectorFailure {
            return .failure(failure)
        } catch {
            return .failure(.invalidPattern(String(describing: error)))
        }
        var candidates: [Int] = Self.collapseIdenticalDuplicates(found, elements)
        let wantsOther: Bool = selector.traits?.contains { sameText($0, Self.otherTrait) } ?? false
        if candidates.count > 1, !wantsOther {
            let withoutOther: [Int] = candidates.filter { index in
                !elements[index].traits.contains { sameText($0, Self.otherTrait) }
            }
            if !withoutOther.isEmpty {
                candidates = withoutOther
            }
        }
        if let index = selector.index {
            let total: Int = candidates.count
            guard -total <= index, index < total else {
                return .failure(.notFound("index \(index) is out of range for \(total) candidates"))
            }
            return .success(candidates[index < 0 ? total + index : index])
        }
        if candidates.isEmpty {
            return .failure(.notFound("no match"))
        }
        if candidates.count > 1 {
            return .failure(.ambiguous(count: candidates.count))
        }
        return .success(candidates[0])
    }

    /// `_collapse_identical_duplicates`: keyed on the same five fields, first occurrence kept.
    private static func collapseIdenticalDuplicates(
        _ indices: [Int],
        _ elements: [ResolvableElement]
    ) -> [Int] {
        var kept: [Int] = []
        for index in indices where !kept.contains(where: { Self.sameContent(elements[$0], elements[index]) }) {
            kept.append(index)
        }
        return kept
    }

    private static func sameContent(_ lhs: ResolvableElement, _ rhs: ResolvableElement) -> Bool {
        sameText(lhs.identifier, rhs.identifier) && sameText(lhs.label, rhs.label)
            && sameText(lhs.value, rhs.value) && Self.traitKey(lhs.traits) == Self.traitKey(rhs.traits)
            && lhs.frame == rhs.frame
    }

    /// Python's `tuple(sorted(set(traits)))`, sorted by code point like Python's `str` ordering.
    private static func traitKey(_ traits: [String]) -> [[UInt32]] {
        Array(Set(traits.map(scalars))).sorted { $0.lexicographicallyPrecedes($1) }
    }
}
