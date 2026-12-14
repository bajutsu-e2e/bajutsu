import Foundation

/// Taps by dispatching digitizer events into the Simulator's HID event system from the runner, the
/// client route `HingeHID` already uses for the hinge, so the touch never passes through the test
/// daemon (BE-0409's `hid` mode). Private IOKit API, resolved by name.
///
/// A real device's HID event system refuses a client without the entitlement the system's own
/// processes hold, so there the dispatch would vanish; `make()` refuses the mode up front instead.
final class SimulatorHIDTouch {
    struct Unavailable: Error, CustomStringConvertible {
        let description: String
    }

    private typealias CreateClient = @convention(c) (CFAllocator?, Int32, CFDictionary?) -> UnsafeMutableRawPointer?
    private typealias Dispatch = @convention(c) (UnsafeMutableRawPointer, UnsafeMutableRawPointer) -> Void
    private typealias CreateHand = @convention(c) (
        CFAllocator?, UInt64, UInt32, UInt32, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double,
        Bool, Bool, UInt32
    ) -> UnsafeMutableRawPointer?
    private typealias CreateFinger = @convention(c) (
        CFAllocator?, UInt64, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double, Bool, Bool, UInt32
    ) -> UnsafeMutableRawPointer?
    private typealias Append = @convention(c) (UnsafeMutableRawPointer, UnsafeMutableRawPointer, UInt32) -> Void
    private typealias SetInt = @convention(c) (UnsafeMutableRawPointer, UInt32, Int) -> Void
    private typealias SetSender = @convention(c) (UnsafeMutableRawPointer, UInt64) -> Void
    private typealias Release = @convention(c) (UnsafeMutableRawPointer) -> Void
    private typealias CopyServices = @convention(c) (UnsafeMutableRawPointer) -> Unmanaged<CFArray>?
    private typealias CopyProperty = @convention(c) (UnsafeRawPointer, CFString) -> Unmanaged<CFTypeRef>?
    private typealias RegistryID = @convention(c) (UnsafeRawPointer) -> Unmanaged<CFTypeRef>?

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

    private static let kIOHIDEventSystemClientTypeSimple: Int32 = 4
    private static let kTransducerHand: UInt32 = 3
    private static let kEventRange: UInt32 = 0x1
    private static let kEventTouch: UInt32 = 0x2
    private static let kFieldIsDisplayIntegrated: UInt32 = (11 << 16) | 25

    /// Resolves the symbols and finds the touch-screen service.
    ///
    /// Throws: `Unavailable`, naming what is missing.
    static func make() throws -> SimulatorHIDTouch {
        #if targetEnvironment(simulator)
        _ = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW)
        func find<T>(_ name: String, as _: T.Type) throws -> T {
            guard let symbol = dlsym(UnsafeMutableRawPointer(bitPattern: -2), name) else {
                throw Unavailable(description: "the Simulator's IOKit has no \(name)")
            }
            return unsafeBitCast(symbol, to: T.self)
        }
        let createClient = try find("IOHIDEventSystemClientCreateWithType", as: CreateClient.self)
        let copyServices = try find("IOHIDEventSystemClientCopyServices", as: CopyServices.self)
        let copyProperty = try find("IOHIDServiceClientCopyProperty", as: CopyProperty.self)
        let registryID = try find("IOHIDServiceClientGetRegistryID", as: RegistryID.self)
        guard let client = createClient(nil, kIOHIDEventSystemClientTypeSimple, nil) else {
            throw Unavailable(description: "the Simulator's HID event system refused a client")
        }
        let services = copyServices(client)?.takeRetainedValue() as? [AnyObject] ?? []
        // Usage page 0x0D (digitizer), usage 0x04 (touch screen).
        let digitizer = services.lazy.compactMap { service -> UInt64? in
            let pointer = UnsafeRawPointer(Unmanaged.passUnretained(service).toOpaque())
            func number(_ key: String) -> Int? {
                (copyProperty(pointer, key as CFString)?.takeRetainedValue() as? NSNumber)?.intValue
            }
            guard number("PrimaryUsagePage") == 0x0D, number("PrimaryUsage") == 0x04 else { return nil }
            return (registryID(pointer)?.takeUnretainedValue() as? NSNumber)?.uint64Value
        }.first
        guard let digitizer else {
            throw Unavailable(description: "the Simulator's HID event system lists no touch-screen digitizer")
        }
        return SimulatorHIDTouch(
            client: client,
            dispatch: try find("IOHIDEventSystemClientDispatchEvent", as: Dispatch.self),
            createHand: try find("IOHIDEventCreateDigitizerEvent", as: CreateHand.self),
            createFinger: try find("IOHIDEventCreateDigitizerFingerEvent", as: CreateFinger.self),
            append: try find("IOHIDEventAppendEvent", as: Append.self),
            setInt: try find("IOHIDEventSetIntegerValue", as: SetInt.self),
            setSender: try find("IOHIDEventSetSenderID", as: SetSender.self),
            release: try find("CFRelease", as: Release.self),
            digitizer: digitizer
        )
        #else
        throw Unavailable(description: "hid needs the iOS Simulator; a real device's HID event system refuses the runner")
        #endif
    }

    private init(
        client: UnsafeMutableRawPointer, dispatch: Dispatch, createHand: CreateHand, createFinger: CreateFinger,
        append: Append, setInt: SetInt, setSender: SetSender, release: Release, digitizer: UInt64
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

    /// Dispatches a touch down at (*x*, *y*), interface points on a screen *size* points large in
    /// *orientation* (a `UIInterfaceOrientation`), holds it *hold* seconds, and lifts it. Returns
    /// once both are dispatched; the event system delivers them after and reports nothing back.
    /// False when an event could not be built, in which case no lift is owed: a down is only sent
    /// once its event exists, and a lift that cannot be built after it is retried once.
    func press(x: Double, y: Double, size: (width: Double, height: Double), orientation: Int, hold: Double) -> Bool {
        let (hx, hy) = Self.panelFraction(x: x, y: y, size: size, orientation: orientation)
        guard sendTouch(hx, hy, touching: true) else { return false }
        // The hold is the gesture itself, the press duration a step asks for, not a wait on state.
        if hold > 0 { Thread.sleep(forTimeInterval: hold) }
        return sendTouch(hx, hy, touching: false) || sendTouch(hx, hy, touching: false)
    }

    private func sendTouch(_ hx: Double, _ hy: Double, touching: Bool) -> Bool {
        let time = mach_absolute_time()
        let mask = Self.kEventRange | Self.kEventTouch
        guard let hand = createHand(
            nil, time, Self.kTransducerHand, 0, 0, mask, 0, hx, hy, 0, 0, 0, touching, touching, 0
        ) else { return false }
        defer { release(hand) }
        setInt(hand, Self.kFieldIsDisplayIntegrated, 1)
        guard let finger = createFinger(nil, time, 1, 2, mask, hx, hy, 0, touching ? 1 : 0, 0, touching, touching, 0)
        else { return false }
        setInt(finger, Self.kFieldIsDisplayIntegrated, 1)
        append(hand, finger, 0)
        release(finger)
        setSender(hand, digitizer)
        dispatch(client, hand)
        return true
    }

    /// A display-integrated digitizer reports fractions of its own portrait panel, so an interface
    /// point is turned back to the panel's axes first.
    static func panelFraction(
        x: Double, y: Double, size: (width: Double, height: Double), orientation: Int
    ) -> (Double, Double) {
        let fx = x / max(size.width, 1)
        let fy = y / max(size.height, 1)
        switch orientation {
        case 2: return (1 - fx, 1 - fy)  // portraitUpsideDown
        case 3: return (1 - fy, fx)  // landscapeRight: the panel's top edge is on the left
        case 4: return (fy, 1 - fx)  // landscapeLeft: the panel's top edge is on the right
        default: return (fx, fy)
        }
    }
}
