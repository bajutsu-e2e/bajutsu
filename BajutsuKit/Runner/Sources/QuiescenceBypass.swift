import Foundation

/// BE-0409 PoC EXPERIMENT (private Apple API; env-gated, default off). Swift face of
/// `BJQuiescenceBypass` in `QuiescenceBypassImpl.m`: measures where `XCUICoordinate.tap()` spends
/// its time and, on request, removes XCUITest's quiescence wait or bypasses `tap()` altogether.
/// See that file's header for the variables.
enum QuiescenceBypass {
    private static let env = ProcessInfo.processInfo.environment
    static let skip = env["BAJUTSU_POC_SKIP_QUIESCENCE"] == "1"
    static let trace = skip || env["BAJUTSU_POC_TRACE_QUIESCENCE"] == "1"
    static let eventPathTap = env["BAJUTSU_POC_TAP"] == "eventpath"

    private static var impl: NSObject.Type? { NSClassFromString("BJQuiescenceBypass") as? NSObject.Type }

    /// Installs the swizzles once, at runner startup, only when an experiment variable is set.
    static func installIfRequested() {
        guard trace || eventPathTap else { return }
        guard let impl else {
            FileHandle.standardError.write(Data("bajutsu poc: BJQuiescenceBypass missing\n".utf8))
            return
        }
        _ = impl.perform(NSSelectorFromString("installWithSkip:"), with: NSNumber(value: skip))
    }

    /// Runs *tap* inside a timing scope, so the log line shows each quiescence wait's offset and
    /// duration within the tap.
    static func timedTap(_ label: String, _ tap: () -> Void) {
        guard trace || eventPathTap, let impl else { return tap() }
        _ = impl.perform(NSSelectorFromString("beginTap"))
        tap()
        _ = impl.perform(NSSelectorFromString("endTap:"), with: label)
    }

    /// Raw `XCPointerEventPath` tap through `XCUIDevice.eventSynthesizer`; false when unavailable.
    static func eventPathTap(x: Double, y: Double) -> Bool {
        guard let impl else { return false }
        let r = impl.perform(
            NSSelectorFromString("tapEventPathX:y:"), with: NSNumber(value: x), with: NSNumber(value: y))
        return (r?.takeUnretainedValue() as? NSNumber)?.boolValue ?? false
    }
}
