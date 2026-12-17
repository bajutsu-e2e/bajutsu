import BajutsuRunner
import Foundation

/// Whether *object*, a raw XCTest snapshot, carries the back button's trait bit (`BackButton`).
internal func isMarkedBackButton(_ object: NSObject) -> Bool {
    guard object.responds(to: NSSelectorFromString("traits")),
        let mask = object.value(forKey: "traits") as? UInt64
    else { return false }
    return BackButton.isMarked(rawTraits: mask)
}
