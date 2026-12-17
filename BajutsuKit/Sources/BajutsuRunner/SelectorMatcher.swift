import Foundation

/// One resolution's state: patterns compile lazily, as `_compile` does on the Python side, so an
/// uncompilable `labelMatches` fails only when an element actually reaches that check.
internal final class SelectorMatcher {
    /// x, y, width, height.
    private static let frameCount: Int = 4
    private static let widthAt: Int = 2
    private static let heightAt: Int = 3

    private var regexes: [[UInt32]: NSRegularExpression] = [:]

    internal func findAll(_ elements: [ResolvableElement], _ selector: SelectorSpec) throws -> [Int] {
        var found: [Int] = []
        for (index, element) in elements.enumerated() where try self.matches(element, selector) {
            found.append(index)
        }
        guard let within = selector.within?.selector else {
            return found
        }
        let scopes: [[Double]] = try self.findAll(elements, within).map { elements[$0].frame }
        return found.filter { index in scopes.contains { self.contains($0, elements[index].frame) } }
    }

    /// `matches`: the AND of every per-element field; `within` and `index` are not read here.
    private func matches(_ element: ResolvableElement, _ selector: SelectorSpec) throws -> Bool {
        if let ids = selector.id, !ids.contains(where: { sameText($0, element.identifier) }) {
            return false
        }
        if let globs = selector.idMatches {
            guard let identifier = element.identifier, globs.contains(where: { Glob.matches(identifier, $0) })
            else {
                return false
            }
        }
        if let label = selector.label, !sameText(element.label, label) {
            return false
        }
        if let pattern = selector.labelMatches {
            guard let label = element.label else {
                return false
            }
            let regex: NSRegularExpression = try self.compiled(pattern)
            let range = NSRange(label.startIndex..., in: label)
            if regex.firstMatch(in: label, options: [], range: range) == nil {
                return false
            }
        }
        if let traits = selector.traits,
            !traits.allSatisfy({ trait in element.traits.contains { sameText($0, trait) } })
        {
            return false
        }
        if let value = selector.value, !sameText(element.value, value) {
            return false
        }
        return true
    }

    private func compiled(_ pattern: String) throws -> NSRegularExpression {
        let key: [UInt32] = scalars(pattern)
        if let hit = self.regexes[key] {
            return hit
        }
        // ICU otherwise treats \r, U+0085, U+2028 and U+2029 as line ends for `.`, `^`, `$`;
        // Python `re` recognises only \n.
        guard let regex = try? NSRegularExpression(pattern: pattern, options: [.useUnixLineSeparators])
        else {
            throw SelectorFailure.invalidPattern(pattern)
        }
        self.regexes[key] = regex
        return regex
    }

    /// `contains`: edges inclusive.
    ///
    /// A frame that is not four numbers contains and is contained by
    /// nothing, where Python would raise on the unpacking.
    private func contains(_ outer: [Double], _ inner: [Double]) -> Bool {
        guard outer.count == Self.frameCount, inner.count == Self.frameCount else {
            return false
        }
        let box: ElementFrame = (outer[0], outer[1], outer[Self.widthAt], outer[Self.heightAt])
        let item: ElementFrame = (inner[0], inner[1], inner[Self.widthAt], inner[Self.heightAt])
        return item.x >= box.x && item.y >= box.y
            && item.x + item.width <= box.x + box.width
            && item.y + item.height <= box.y + box.height
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
