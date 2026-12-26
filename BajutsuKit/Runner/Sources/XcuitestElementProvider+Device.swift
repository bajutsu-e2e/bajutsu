import BajutsuRunner
import CoreLocation
import XCTest

extension XcuitestElementProvider {
    private static let degreesPerHalfTurn: Double = 180
    private static let halfTravelDegrees: Double = 90

    internal func setLocation(lat: Double, lon: Double) -> LocationResult {
        self.assignLocation(CLLocation(latitude: lat, longitude: lon))
    }

    internal func clearLocation() -> LocationResult {
        self.assignLocation(nil)
    }

    internal func setOrientation(_ orientation: DeviceOrientationName) -> OrientationResult {
        let target: UIDeviceOrientation
        switch orientation {
        case .portrait:
            target = .portrait

        case .portraitUpsideDown:
            target = .portraitUpsideDown

        case .landscapeLeft:
            target = .landscapeLeft

        case .landscapeRight:
            target = .landscapeRight
        }
        let issues: [String] = RecordedIssues.shared.collect { XCUIDevice.shared.orientation = target }
        if let first = issues.first {
            return .failed(first)
        }
        return self.readOrientation()
    }

    internal func readOrientation() -> OrientationResult {
        // Dropped on every read, not only after the assignment: a read taken mid-rotation would
        // otherwise pin the old size for the rest of the lease (BE-0585).
        self.frameCache.invalidate()
        let name: String
        switch XCUIDevice.shared.orientation {
        case .portrait:
            name = DeviceOrientationName.portrait.rawValue

        case .portraitUpsideDown:
            name = DeviceOrientationName.portraitUpsideDown.rawValue

        case .landscapeLeft:
            name = DeviceOrientationName.landscapeLeft.rawValue

        case .landscapeRight:
            name = DeviceOrientationName.landscapeRight.rawValue

        default:
            name = "unknown"
        }
        // A warm runner's pre-launch reset rotates while the app is not running, and reading a
        // stopped app's frame records a test failure ("Failed to get matching snapshot") that ends
        // the request. The size is then unknown and answered as zero; only the orientation is read.
        let running: Bool = self.app.state == .runningForeground || self.app.state == .runningBackground
        let frame: CGRect = running ? self.appFrame : .zero
        self.frameCache.invalidate()
        return .ok(
            orientation: name,
            width: Double(frame.width),
            height: Double(frame.height),
            foldable: self.isFoldable,
            interface: self.interfaceOrientationName(),
            turnsUpsideDown: UIDevice.current.userInterfaceIdiom == .pad
        )
    }

    // The app's own UI orientation, which the app process reports to XCUITest once it turns. No
    // public API says this, so read `XCUIApplication`'s private property and report nothing when an
    // Xcode drops it: the host then judges the rotation without it.
    private func interfaceOrientationName() -> String? {
        let key: String = "interfaceOrientation"
        guard self.app.responds(to: NSSelectorFromString(key)),
            let raw = self.app.value(forKey: key) as? Int,
            let orientation = UIInterfaceOrientation(rawValue: raw)
        else { return nil }
        switch orientation {
        case .portrait:
            return DeviceOrientationName.portrait.rawValue

        case .portraitUpsideDown:
            return DeviceOrientationName.portraitUpsideDown.rawValue

        case .landscapeLeft:
            return DeviceOrientationName.landscapeLeft.rawValue

        case .landscapeRight:
            return DeviceOrientationName.landscapeRight.rawValue

        default:
            return nil
        }
    }

    internal func setPosture(angle: Double) -> PostureResult {
        // The compiler rejects a digit separator in a module version.
        // swiftlint:disable:next number_separator
        #if canImport(XCUIAutomation, _version: 25511)
            guard let hinge = XCUIDevice.shared.hinge else {
                return .unsupported("the device has no hinge")
            }
            // `hinge` is not nil on the iOS 27.2 runtime, whose setter and getter both record a failure,
            // so the runtime version decides availability and the failure only backs it up.
            guard #available(iOS 27.3, *) else {
                return .unsupported("the iOS runtime predates the hinge setter (it needs 27.3)")
            }
            // A runtime without the setter records an XCTest failure instead of raising, and the
            // resident runner keeps going after it; collect it so the reply does not read as success.
            let issues: [String] = RecordedIssues.shared.collect {
                hinge.angle = CGFloat(angle * .pi / Self.degreesPerHalfTurn)
            }
            if let first = issues.first {
                return first.contains("unsupported") ? .unsupported(first) : .failed(first)
            }
            return .ok(angle: Double(hinge.angle) * Self.degreesPerHalfTurn / .pi)
        #else
            return .unsupported("the runner was built without XCUIHinge")
        #endif
    }

    internal func readPosture() -> PostureResult {
        // The compiler rejects a digit separator in a module version.
        // swiftlint:disable:next number_separator
        #if canImport(XCUIAutomation, _version: 25511)
            guard let hinge = XCUIDevice.shared.hinge else {
                return .unsupported("the device has no hinge")
            }
            guard #available(iOS 27.3, *) else {
                return .unsupported("the iOS runtime predates the hinge getter (it needs 27.3)")
            }
            var degrees: Double = 0.0
            let issues: [String] = RecordedIssues.shared.collect {
                degrees = Double(hinge.angle) * Self.degreesPerHalfTurn / .pi
            }
            if let first = issues.first {
                return first.contains("unsupported") ? .unsupported(first) : .failed(first)
            }
            return .ok(angle: degrees)
        #else
            return .unsupported("the runner was built without XCUIHinge")
        #endif
    }

    internal func setPostureHID(angle: Double) -> PostureResult {
        do {
            // The sweep starts where the hinge reads now, so a jump across the travel is walked. A
            // read that fails assumes the far end, so the move is still swept rather than jumped.
            let from: Double =
                (try? HingeHID.readAngle()) ?? (angle < Self.halfTravelDegrees ? Self.degreesPerHalfTurn : 0)
            try HingeHID.send(angles: HingeSweep.angles(from: from, to: angle))
            return .ok(angle: try HingeHID.readAngle())
        } catch let failure as HingeHID.Failure {
            return .unsupported(failure.description)
        } catch {
            return .failed("\(error)")
        }
    }

    internal func readPostureHID() -> PostureResult {
        do {
            return .ok(angle: try HingeHID.readAngle())
        } catch let failure as HingeHID.Failure {
            return .unsupported(failure.description)
        } catch {
            return .failed("\(error)")
        }
    }

    /// `XCUIDevice.location` arrived with the iOS 16.4 SDK (Xcode 16.3).
    ///
    /// The runner builds in Swift
    /// 5.9 language mode, so `#if swift(>=6.1)` would compile the call out on every toolchain; the
    /// compiler check tracks the toolchain itself (BE-0475).
    private func assignLocation(_ location: CLLocation?) -> LocationResult {
        #if compiler(>=6.1)
            guard #available(iOS 16.4, *) else {
                return .unsupported
            }
            XCUIDevice.shared.location = location.map { XCUILocation(location: $0) }
            return .ok
        #else
            return .unsupported
        #endif
    }
}
