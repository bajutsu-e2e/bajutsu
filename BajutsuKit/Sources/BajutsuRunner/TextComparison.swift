/// Python compares `str` by code point, while Swift's `String ==` is canonical equivalence (an
/// NFC "é" equals an NFD "e\u{301}"); every comparison goes through the scalars so both sides
/// agree on what "exact" means.
internal func scalars(_ text: String) -> [UInt32] { text.unicodeScalars.map(\.value) }

/// Whether *needle*'s code points occur, in order and adjacent, in *haystack*'s: Python's `in` on
/// `str`, which Swift's `contains` answers by canonical equivalence instead.
internal func codePointsContain(_ haystack: String, _ needle: String) -> Bool {
    let hay: [UInt32] = scalars(haystack)
    let sought: [UInt32] = scalars(needle)
    guard !sought.isEmpty else {
        return true
    }
    guard sought.count <= hay.count else {
        return false
    }
    return (0...(hay.count - sought.count)).contains { start in
        hay[start..<(start + sought.count)].elementsEqual(sought)
    }
}

/// Whether both are absent, or both present with the same code points.
internal func sameText(_ lhs: String?, _ rhs: String?) -> Bool {
    switch (lhs, rhs) {
    case (nil, nil):
        return true

    // swift-format's `UseLetInEveryBoundCaseVariable` requires the `let` on each binding.
    // swiftlint:disable:next pattern_matching_keywords
    case (let left?, let right?):
        return left.unicodeScalars.elementsEqual(right.unicodeScalars)

    default:
        return false
    }
}
