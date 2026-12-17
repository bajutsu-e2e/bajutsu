import Foundation
import UIKit

/// Taps by dispatching digitizer events into the Simulator's HID event system from the runner.
///
/// The client route is the one `HingeHID` already uses for the hinge, so the touch never passes
/// through the test daemon (BE-0409's `hid` mode). Private IOKit API, resolved by name.
///
/// A real device's HID event system refuses a client without the entitlement the system's own
/// processes hold, so there the dispatch would vanish; `make()` refuses the mode up front instead.
internal final class SimulatorHIDTouch {
    internal typealias CreateClient = @convention(c) (CFAllocator?, Int32, CFDictionary?) -> UnsafeMutableRawPointer?
    internal typealias Dispatch = @convention(c) (UnsafeMutableRawPointer, UnsafeMutableRawPointer) -> Void
    internal typealias CreateHand =
        @convention(c) (
            CFAllocator?, UInt64, UInt32, UInt32, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double,
            Bool, Bool, UInt32
        ) -> UnsafeMutableRawPointer?
    internal typealias CreateFinger =
        @convention(c) (
            CFAllocator?, UInt64, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double, Bool, Bool, UInt32
        ) -> UnsafeMutableRawPointer?
    internal typealias Append = @convention(c) (UnsafeMutableRawPointer, UnsafeMutableRawPointer, UInt32) -> Void
    internal typealias SetInt = @convention(c) (UnsafeMutableRawPointer, UInt32, Int) -> Void
    internal typealias SetSender = @convention(c) (UnsafeMutableRawPointer, UInt64) -> Void
    internal typealias Release = @convention(c) (UnsafeMutableRawPointer) -> Void
    internal typealias CopyServices = @convention(c) (UnsafeMutableRawPointer) -> Unmanaged<CFArray>?
    internal typealias CopyProperty = @convention(c) (UnsafeRawPointer, CFString) -> Unmanaged<CFTypeRef>?
    internal typealias RegistryID = @convention(c) (UnsafeRawPointer) -> Unmanaged<CFTypeRef>?

    internal struct Unavailable: Error, CustomStringConvertible {
        internal let description: String
    }

    private static let kTransducerHand: UInt32 = 3
    private static let kEventRange: UInt32 = 0x1
    private static let kEventTouch: UInt32 = 0x2
    private static let digitizerEventType: UInt32 = 11
    private static let displayIntegratedOffset: UInt32 = 25
    private static let eventTypeShift: UInt32 = 16
    private static let kFieldIsDisplayIntegrated: UInt32 =
        (digitizerEventType << eventTypeShift) | displayIntegratedOffset
    private static let fingerIndex: UInt32 = 1
    private static let fingerIdentity: UInt32 = 2

    private let client: UnsafeMutableRawPointer
    private let dispatch: Dispatch
    private let createHand: CreateHand
    private let createFinger: CreateFinger
    private let append: Append
    private let setInt: SetInt
    private let setSender: SetSender
    private let release: Release
    /// The touch screen's own service, named as the events' sender so the event system routes them
    /// as that screen's touches.
    private let digitizer: UInt64

    internal init(
        client: UnsafeMutableRawPointer,
        dispatch: Dispatch,
        createHand: CreateHand,
        createFinger: CreateFinger,
        append: Append,
        setInt: SetInt,
        setSender: SetSender,
        release: Release,
        digitizer: UInt64
    ) {
        self.client = client
        self.dispatch = dispatch
        self.createHand = createHand
        self.createFinger = createFinger
        self.append = append
        self.setInt = setInt
        self.setSender = setSender
        self.release = release
        self.digitizer = digitizer
    }

    /// A display-integrated digitizer reports fractions of its own portrait panel, so an interface
    /// point is turned back to the panel's axes first.
    internal static func panelFraction(
        x pointX: Double,
        y pointY: Double,
        size: (width: Double, height: Double),
        orientation: Int
    ) -> (Double, Double) {
        let fractionX: Double = pointX / max(size.width, 1)
        let fractionY: Double = pointY / max(size.height, 1)
        switch UIInterfaceOrientation(rawValue: orientation) {
        case .portraitUpsideDown:
            return (1 - fractionX, 1 - fractionY)

        case .landscapeRight:  // the panel's top edge is on the left
            return (1 - fractionY, fractionX)

        case .landscapeLeft:  // the panel's top edge is on the right
            return (fractionY, 1 - fractionX)

        default:
            return (fractionX, fractionY)
        }
    }

    /// Dispatches a touch down at (*pointX*, *pointY*), interface points on a screen *size* points
    /// large in *orientation* (a `UIInterfaceOrientation`), holds it *hold* seconds, and lifts it.
    ///
    /// Returns once both are dispatched; the event system delivers them after and reports nothing back.
    /// False when an event could not be built, in which case no lift is owed: a down is only sent
    /// once its event exists, and a lift that cannot be built after it is retried once.
    internal func press(
        x pointX: Double,
        y pointY: Double,
        size: (width: Double, height: Double),
        orientation: Int,
        hold: Double
    ) -> Bool {
        let (panelX, panelY) = Self.panelFraction(x: pointX, y: pointY, size: size, orientation: orientation)
        guard self.sendTouch(panelX, panelY, touching: true) else {
            return false
        }
        // The hold is the gesture itself, the press duration a step asks for, not a wait on state.
        if hold > 0 { Thread.sleep(forTimeInterval: hold) }
        return self.sendTouch(panelX, panelY, touching: false) || self.sendTouch(panelX, panelY, touching: false)
    }

    private func sendTouch(_ panelX: Double, _ panelY: Double, touching: Bool) -> Bool {
        let time: UInt64 = mach_absolute_time()
        let mask: UInt32 = Self.kEventRange | Self.kEventTouch
        guard
            let hand = self.createHand(
                nil,
                time,
                Self.kTransducerHand,
                0,
                0,
                mask,
                0,
                panelX,
                panelY,
                0,
                0,
                0,
                touching,
                touching,
                0
            )
        else { return false }
        defer { self.release(hand) }
        self.setInt(hand, Self.kFieldIsDisplayIntegrated, 1)
        guard
            let finger = self.createFinger(
                nil,
                time,
                Self.fingerIndex,
                Self.fingerIdentity,
                mask,
                panelX,
                panelY,
                0,
                touching ? 1 : 0,
                0,
                touching,
                touching,
                0
            )
        else { return false }
        self.setInt(finger, Self.kFieldIsDisplayIntegrated, 1)
        self.append(hand, finger, 0)
        self.release(finger)
        self.setSender(hand, self.digitizer)
        self.dispatch(self.client, hand)
        return true
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
