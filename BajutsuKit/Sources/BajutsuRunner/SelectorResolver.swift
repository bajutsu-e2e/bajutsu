import Foundation

/// The wire `Selector` of the device-side step-execution protocol (BE-0408), in the runner's own
/// vocabulary. `id` / `idMatches` are always candidate lists here: a bare string on the wire is a
/// one-element list (BE-0221).
public struct SelectorSpec: Equatable {
    public var id: [String]?
    public var idMatches: [String]?
    public var label: String?
    public var labelMatches: String?
    public var traits: [String]?
    public var value: String?
    public var within: IndirectSelector?
    public var index: Int?

    public init(
        id: [String]? = nil, idMatches: [String]? = nil, label: String? = nil,
        labelMatches: String? = nil, traits: [String]? = nil, value: String? = nil,
        within: SelectorSpec? = nil, index: Int? = nil
    ) {
        self.id = id
        self.idMatches = idMatches
        self.label = label
        self.labelMatches = labelMatches
        self.traits = traits
        self.value = value
        self.within = within.map(IndirectSelector.init)
        self.index = index
    }
}

/// Boxes the recursive `within` so `SelectorSpec` can stay a struct.
public final class IndirectSelector: Equatable {
    public let selector: SelectorSpec
    public init(_ selector: SelectorSpec) { self.selector = selector }
    public static func == (lhs: IndirectSelector, rhs: IndirectSelector) -> Bool {
        lhs.selector == rhs.selector
    }
}

/// The fields of one element a selector reads — the same five `resolve_unique` keys on.
public struct ResolvableElement: Equatable {
    public var identifier: String?
    public var label: String?
    public var value: String?
    public var traits: [String]
    /// x, y, width, height in points.
    public var frame: [Double]

    public init(identifier: String?, label: String?, value: String?, traits: [String], frame: [Double]) {
        self.identifier = identifier
        self.label = label
        self.value = value
        self.traits = traits
        self.frame = frame
    }

    /// Code-point equality, as the host's `Element` compares, so a wait that diffs two reads agrees
    /// with the host on whether the screen changed.
    public static func == (lhs: ResolvableElement, rhs: ResolvableElement) -> Bool {
        sameText(lhs.identifier, rhs.identifier) && sameText(lhs.label, rhs.label)
            && sameText(lhs.value, rhs.value) && lhs.frame == rhs.frame
            && lhs.traits.count == rhs.traits.count
            && zip(lhs.traits, rhs.traits).allSatisfy { sameText($0, $1) }
    }
}

/// Why a selector did not resolve to exactly one element; mirrors the host's `ElementNotFound` and
/// `AmbiguousSelector`.
public enum SelectorFailure: Error, Equatable {
    case notFound(String)
    case ambiguous(count: Int)
    /// The pattern in `labelMatches` is not one this resolver can evaluate.
    case invalidPattern(String)
}

/// The Swift port of `find_all` / `resolve_unique`
/// (`bajutsu/common/drivers/base/_functions.py`), pinned by `tests/fixtures/be0408/`.
public enum SelectorResolver {
    /// Indices into `elements` of every match, in `elements` order.
    public static func findAll(
        _ elements: [ResolvableElement], _ selector: SelectorSpec
    ) throws -> [Int] {
        let matcher = Matcher()
        return try matcher.findAll(elements, selector)
    }

    /// The index into `elements` of the one element the selector resolves to.
    public static func resolveUnique(
        _ elements: [ResolvableElement], _ selector: SelectorSpec
    ) -> Result<Int, SelectorFailure> {
        let found: [Int]
        do {
            found = try findAll(elements, selector)
        } catch let failure as SelectorFailure {
            return .failure(failure)
        } catch {
            return .failure(.invalidPattern(String(describing: error)))
        }
        var candidates = collapseIdenticalDuplicates(found, elements)
        let wantsOther = selector.traits?.contains { sameText($0, otherTrait) } ?? false
        if candidates.count > 1 && !wantsOther {
            let withoutOther = candidates.filter { i in
                !elements[i].traits.contains { sameText($0, otherTrait) }
            }
            if !withoutOther.isEmpty { candidates = withoutOther }
        }
        if let i = selector.index {
            let n = candidates.count
            guard -n <= i && i < n else {
                return .failure(.notFound("index \(i) is out of range for \(n) candidates"))
            }
            return .success(candidates[i < 0 ? n + i : i])
        }
        if candidates.isEmpty { return .failure(.notFound("no match")) }
        if candidates.count > 1 { return .failure(.ambiguous(count: candidates.count)) }
        return .success(candidates[0])
    }

    private static let otherTrait = "other"

    /// `_collapse_identical_duplicates`: keyed on the same five fields, first occurrence kept.
    private static func collapseIdenticalDuplicates(
        _ indices: [Int], _ elements: [ResolvableElement]
    ) -> [Int] {
        var kept: [Int] = []
        for i in indices where !kept.contains(where: { sameContent(elements[$0], elements[i]) }) {
            kept.append(i)
        }
        return kept
    }

    private static func sameContent(_ a: ResolvableElement, _ b: ResolvableElement) -> Bool {
        sameText(a.identifier, b.identifier) && sameText(a.label, b.label)
            && sameText(a.value, b.value) && traitKey(a.traits) == traitKey(b.traits)
            && a.frame == b.frame
    }

    /// Python's `tuple(sorted(set(traits)))`, sorted by code point like Python's `str` ordering.
    private static func traitKey(_ traits: [String]) -> [[UInt32]] {
        Array(Set(traits.map(scalars))).sorted { $0.lexicographicallyPrecedes($1) }
    }
}

/// Python compares `str` by code point, while Swift's `String ==` is canonical equivalence (an
/// NFC "é" equals an NFD "e\u{301}"); every comparison goes through the scalars so both sides
/// agree on what "exact" means.
private func scalars(_ s: String) -> [UInt32] { s.unicodeScalars.map(\.value) }

/// Whether *needle*'s code points occur, in order and adjacent, in *haystack*'s: Python's `in` on
/// `str`, which Swift's `contains` answers by canonical equivalence instead.
func codePointsContain(_ haystack: String, _ needle: String) -> Bool {
    let h = scalars(haystack), n = scalars(needle)
    guard !n.isEmpty else { return true }
    guard n.count <= h.count else { return false }
    return (0...(h.count - n.count)).contains { start in h[start..<(start + n.count)].elementsEqual(n) }
}

func sameText(_ a: String?, _ b: String?) -> Bool {
    switch (a, b) {
    case (nil, nil): return true
    case let (x?, y?): return x.unicodeScalars.elementsEqual(y.unicodeScalars)
    default: return false
    }
}

/// One resolution's state: patterns compile lazily, as `_compile` does on the Python side, so an
/// uncompilable `labelMatches` fails only when an element actually reaches that check.
private final class Matcher {
    private var regexes: [[UInt32]: NSRegularExpression] = [:]

    func findAll(_ elements: [ResolvableElement], _ selector: SelectorSpec) throws -> [Int] {
        var found: [Int] = []
        for (i, el) in elements.enumerated() where try matches(el, selector) {
            found.append(i)
        }
        guard let within = selector.within?.selector else { return found }
        let scopes = try findAll(elements, within).map { elements[$0].frame }
        return found.filter { i in scopes.contains { contains($0, elements[i].frame) } }
    }

    /// `matches`: the AND of every per-element field; `within` and `index` are not read here.
    private func matches(_ el: ResolvableElement, _ sel: SelectorSpec) throws -> Bool {
        if let ids = sel.id, !ids.contains(where: { sameText($0, el.identifier) }) {
            return false
        }
        if let globs = sel.idMatches {
            guard let ident = el.identifier, globs.contains(where: { Glob.matches(ident, $0) })
            else { return false }
        }
        if let label = sel.label, !sameText(el.label, label) { return false }
        if let pattern = sel.labelMatches {
            guard let label = el.label else { return false }
            let regex = try compiled(pattern)
            let range = NSRange(label.startIndex..., in: label)
            if regex.firstMatch(in: label, options: [], range: range) == nil { return false }
        }
        if let traits = sel.traits,
            !traits.allSatisfy({ t in el.traits.contains { sameText($0, t) } })
        {
            return false
        }
        if let value = sel.value, !sameText(el.value, value) { return false }
        return true
    }

    private func compiled(_ pattern: String) throws -> NSRegularExpression {
        let key = scalars(pattern)
        if let hit = regexes[key] { return hit }
        // ICU otherwise treats \r, U+0085, U+2028 and U+2029 as line ends for `.`, `^`, `$`;
        // Python `re` recognises only \n.
        guard let regex = try? NSRegularExpression(pattern: pattern, options: [.useUnixLineSeparators])
        else { throw SelectorFailure.invalidPattern(pattern) }
        regexes[key] = regex
        return regex
    }

    /// `contains`: edges inclusive. A frame that is not four numbers contains and is contained by
    /// nothing, where Python would raise on the unpacking.
    private func contains(_ outer: [Double], _ inner: [Double]) -> Bool {
        guard outer.count == 4, inner.count == 4 else { return false }
        return inner[0] >= outer[0] && inner[1] >= outer[1]
            && inner[0] + inner[2] <= outer[0] + outer[2]
            && inner[1] + inner[3] <= outer[1] + outer[3]
    }
}

/// `fnmatch.fnmatchcase` evaluated directly over Unicode scalars (Python's code points) instead of
/// through a translated regex: the set parsing follows CPython 3.13's `fnmatch._translate`
/// step for step, including its range-chunking and empty-range removal.
private enum Glob {
    private enum Token {
        case star
        case any
        case literal(UInt32)
        case set(negated: Bool, singles: [UInt32], ranges: [ClosedRange<UInt32>])
        case anyChar
        case never
    }

    static func matches(_ text: String, _ pattern: String) -> Bool {
        match(scalars(text)[...], tokenize(scalars(pattern))[...])
    }

    private static func match(_ s: ArraySlice<UInt32>, _ p: ArraySlice<Token>) -> Bool {
        guard let first = p.first else { return s.isEmpty }
        if case .star = first {
            let rest = p.dropFirst()
            var tail = s
            while true {
                if match(tail, rest) { return true }
                if tail.isEmpty { return false }
                tail = tail.dropFirst()
            }
        }
        guard let c = s.first, accepts(first, c) else { return false }
        return match(s.dropFirst(), p.dropFirst())
    }

    private static func accepts(_ token: Token, _ c: UInt32) -> Bool {
        switch token {
        case .star, .any, .anyChar: return true
        case .never: return false
        case .literal(let l): return l == c
        case let .set(negated, singles, ranges):
            let hit = singles.contains(c) || ranges.contains { $0.contains(c) }
            return hit != negated
        }
    }

    private static let star = UInt32(UInt8(ascii: "*"))
    private static let question = UInt32(UInt8(ascii: "?"))
    private static let open = UInt32(UInt8(ascii: "["))
    private static let close = UInt32(UInt8(ascii: "]"))
    private static let bang = UInt32(UInt8(ascii: "!"))
    private static let hyphen = UInt32(UInt8(ascii: "-"))

    private static func tokenize(_ pat: [UInt32]) -> [Token] {
        var out: [Token] = []
        var i = 0
        let n = pat.count
        while i < n {
            let c = pat[i]
            i += 1
            if c == star {
                if case .star? = out.last {} else { out.append(.star) }
            } else if c == question {
                out.append(.any)
            } else if c == open {
                var j = i
                if j < n && pat[j] == bang { j += 1 }
                if j < n && pat[j] == close { j += 1 }
                while j < n && pat[j] != close { j += 1 }
                if j >= n {
                    out.append(.literal(open))
                } else {
                    out.append(setToken(pat, i, j))
                    i = j + 1
                }
            } else {
                out.append(.literal(c))
            }
        }
        return out
    }

    /// The body of `fnmatch._translate`'s `[` branch for `pat[start..<end]`.
    private static func setToken(_ pat: [UInt32], _ start: Int, _ end: Int) -> Token {
        var chunks: [[UInt32]]
        if !pat[start..<end].contains(hyphen) {
            chunks = [Array(pat[start..<end])]
        } else {
            chunks = []
            var i = start
            var k = pat[start] == bang ? start + 2 : start + 1
            while true {
                guard k < end, let h = pat[k..<end].firstIndex(of: hyphen) else { break }
                chunks.append(Array(pat[i..<h]))
                i = h + 1
                k = h + 3
            }
            let chunk = Array(pat[i..<end])
            if chunk.isEmpty {
                chunks[chunks.count - 1].append(hyphen)
            } else {
                chunks.append(chunk)
            }
            var k2 = chunks.count - 1
            while k2 > 0 {
                // CPython would raise IndexError on an emptied chunk here; an emptied chunk is
                // left as-is instead.
                if let a = chunks[k2 - 1].last, let b = chunks[k2].first, a > b {
                    chunks[k2 - 1] = Array(chunks[k2 - 1].dropLast()) + Array(chunks[k2].dropFirst())
                    chunks.remove(at: k2)
                }
                k2 -= 1
            }
        }
        let flat = Array(chunks.joined(separator: [hyphen]))
        if flat.isEmpty { return .never }
        if flat == [bang] { return .anyChar }
        var negated = false
        if chunks[0].first == bang {
            negated = true
            chunks[0].removeFirst()
        }
        // Adjacent chunks were joined by a range-forming hyphen: the last scalar of one chunk and
        // the first of the next bound a range; every other scalar (a hyphen included) is literal.
        var singles: [UInt32] = []
        var ranges: [ClosedRange<UInt32>] = []
        for (idx, chunk) in chunks.enumerated() {
            var body = chunk[...]
            if idx > 0, let lo = chunks[idx - 1].last, let hi = body.first {
                // A reversed range the merge pass missed makes CPython's `re.compile` raise; here it
                // matches nothing rather than trapping.
                if lo <= hi { ranges.append(lo...hi) }
                body = body.dropFirst()
            }
            if idx < chunks.count - 1, !body.isEmpty { body = body.dropLast() }
            singles.append(contentsOf: body)
        }
        return .set(negated: negated, singles: singles, ranges: ranges)
    }
}
