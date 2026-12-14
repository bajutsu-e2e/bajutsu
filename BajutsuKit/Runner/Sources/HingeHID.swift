import BajutsuRunner
import Foundation
import ObjectiveC

/// Pose and read the hinge of a foldable Simulator without `XCUIDevice.hinge` (BE-0582).
///
/// Device Hub poses the device by sending a vendor-defined HID event (usage page `0xFF61`, usage
/// `0x5B`) that carries a binary-serialized dictionary, which `locationd` turns into a hinge angle.
/// This sends the same event from inside the Simulator, through the private HID and IOKit
/// frameworks. It is a private interface, so every symbol is looked up at run time and a missing
/// one answers `unsupported` instead of crashing the runner; Apple may change it in any Xcode
/// update, which the host's version allow-list guards.
internal enum HingeHID {
    private typealias CreateClient = @convention(c) (CFAllocator?, Int32, CFDictionary?) -> UnsafeMutableRawPointer?
    private typealias Dispatch = @convention(c) (UnsafeMutableRawPointer, UnsafeMutableRawPointer) -> Void
    private typealias CreateVendor =
        @convention(c) (
            CFAllocator?, UInt64, UInt32, UInt32, UInt32, UnsafePointer<UInt8>?, CFIndex, UInt32
        ) -> UnsafeMutableRawPointer?
    private typealias Release = @convention(c) (UnsafeMutableRawPointer) -> Void
    private typealias Serialize = @convention(c) (CFTypeRef, UInt) -> Unmanaged<CFData>?

    internal enum Failure: Error, CustomStringConvertible {
        case unavailable(String)

        internal var description: String {
            switch self {
            case .unavailable(let why):
                return why
            }
        }
    }

    private struct Symbols {
        let createClient: CreateClient
        let dispatch: Dispatch
        let createVendor: CreateVendor
        let serialize: Serialize
        // `CFRelease` is unavailable to Swift on the raw handles these private calls return, which are
        // +1 Core Foundation objects with no bridged type to let ARC own them.
        let release: Release
    }

    private static let usagePage: UInt32 = 0xFF61
    private static let usage: UInt32 = 0x5B
    private static let serializeBinary: UInt = 1
    private static let simpleClient: Int32 = 4
    // Device Hub's provider name differs between CoreSimulator versions. Every event carries an
    // absolute value, so sending it under both names is harmless and each version takes its own.
    private static let providers: [String] = [
        "com.apple.Virtualization.VirtualMachines", "com.apple.Virtualization",
    ]
    private static let angleTimeout: TimeInterval = 2
    // The `RTLD_DEFAULT` pseudo-handle, which Swift does not import.
    private static let defaultHandle: Int = -2

    private static func symbols() throws -> Symbols {
        guard dlopen("/System/Library/PrivateFrameworks/HID.framework/HID", RTLD_NOW) != nil,
            dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW) != nil
        else { throw Failure.unavailable("the HID frameworks cannot be loaded in this runtime") }
        func find<T>(_ name: String, as _: T.Type) throws -> T {
            guard let raw = dlsym(UnsafeMutableRawPointer(bitPattern: defaultHandle), name) else {
                throw Failure.unavailable("the runtime has no \(name)")
            }
            return unsafeBitCast(raw, to: T.self)
        }
        return Symbols(
            createClient: try find("IOHIDEventSystemClientCreateWithType", as: CreateClient.self),
            dispatch: try find("IOHIDEventSystemClientDispatchEvent", as: Dispatch.self),
            createVendor: try find("IOHIDEventCreateVendorDefinedEvent", as: CreateVendor.self),
            serialize: try find("IOCFSerialize", as: Serialize.self),
            release: try find("CFRelease", as: Release.self)
        )
    }

    /// Send the hinge to each of *angles* in turn, pacing the events by `HingeSweep.stepInterval`.
    internal static func send(angles: [Double]) throws {
        let sym: Self.Symbols = try symbols()
        guard let client = sym.createClient(nil, simpleClient, nil) else {
            throw Failure.unavailable("a HID event system client cannot be created")
        }
        defer { sym.release(client) }
        for (index, angle) in angles.enumerated() {
            for provider in providers {
                let event: UnsafeMutableRawPointer = try vendorEvent(provider: provider, angle: angle, symbols: sym)
                sym.dispatch(client, event)
                sym.release(event)
            }
            if index < angles.count - 1 {
                Thread.sleep(forTimeInterval: HingeSweep.stepInterval)
            }
        }
    }

    /// Build the event Device Hub sends for one angle under *provider*; the caller releases it.
    private static func vendorEvent(
        provider: String,
        angle: Double,
        symbols sym: Symbols
    ) throws -> UnsafeMutableRawPointer {
        let payload: [String: Any] = [
            "provider": provider, "source": "hinge-slider-control", "type": "range",
            "value": angle,
        ]
        guard let data = sym.serialize(payload as CFDictionary, serializeBinary)?.takeRetainedValue()
        else {
            throw Failure.unavailable("the hinge payload cannot be serialized")
        }
        let bytes = [UInt8](data as Data)
        guard
            let event = bytes.withUnsafeBufferPointer({ buffer in
                sym.createVendor(
                    nil,
                    mach_absolute_time(),
                    usagePage,
                    usage,
                    0,
                    buffer.baseAddress,
                    CFIndex(buffer.count),
                    0
                )
            })
        else {
            throw Failure.unavailable("the hinge event cannot be created")
        }
        return event
    }

    /// The hinge angle in degrees as CoreMotion's private angle manager reports it.
    ///
    /// It is the source UIKit's `UIHinge` reads, and it delivers the current value as soon as updates start.
    internal static func readAngle() throws -> Double {
        guard let managerClass = NSClassFromString("CMAngleManager") else {
            throw Failure.unavailable("the runtime has no CMAngleManager")
        }
        typealias IsAvailable = @convention(c) (AnyClass, Selector) -> Bool
        typealias Start =
            @convention(c) (
                AnyObject, Selector, OperationQueue, @escaping @convention(block) (AnyObject?) -> Void
            ) -> Void
        typealias Stop = @convention(c) (AnyObject, Selector) -> Void
        typealias Degrees = @convention(c) (AnyObject, Selector) -> Float
        func imp<T>(_ method: Method?, as _: T.Type) throws -> T {
            guard let method else { throw Failure.unavailable("CMAngleManager changed shape") }
            return unsafeBitCast(method_getImplementation(method), to: T.self)
        }
        let availableSel: Selector = NSSelectorFromString("isAvailable")
        let startSel: Selector = NSSelectorFromString("startAngleUpdatesToQueue:handler:")
        let stopSel: Selector = NSSelectorFromString("stopAngleUpdates")
        let degreesSel: Selector = NSSelectorFromString("angleDegrees")
        let isAvailable: IsAvailable = try imp(class_getClassMethod(managerClass, availableSel), as: IsAvailable.self)
        guard isAvailable(managerClass, availableSel) else {
            throw Failure.unavailable("this Simulator reports no hinge")
        }
        guard let object = (managerClass as? NSObject.Type)?.init() else {
            throw Failure.unavailable("CMAngleManager cannot be created")
        }
        let start: Start = try imp(class_getInstanceMethod(managerClass, startSel), as: Start.self)
        let stop: Stop = try imp(class_getInstanceMethod(managerClass, stopSel), as: Stop.self)
        let degrees: Degrees = try imp(
            class_getInstanceMethod(NSClassFromString("CMAngle"), degreesSel),
            as: Degrees.self
        )

        return try firstReading { deliver in
            start(object, startSel, OperationQueue()) { angle in
                guard let angle else {
                    return
                }
                deliver(Double(degrees(angle, degreesSel)))
            }
        } stop: {
            stop(object, stopSel)
        }
    }

    /// Run *start*, keep the first value it delivers, and give up after `angleTimeout`.
    private static func firstReading(
        start: (@escaping (Double) -> Void) -> Void,
        stop: () -> Void
    ) throws -> Double {
        let done = DispatchSemaphore(value: 0)
        let lock = NSLock()
        var reading: Double?
        start { value in
            lock.lock()
            defer { lock.unlock() }
            if reading == nil {
                reading = value
                done.signal()
            }
        }
        defer { stop() }
        guard done.wait(timeout: .now() + angleTimeout) == .success else {
            throw Failure.unavailable("the hinge angle did not arrive within \(angleTimeout) seconds")
        }
        lock.lock()
        defer { lock.unlock() }
        return reading ?? 0
    }
}
