import Foundation

extension SimulatorHIDTouch {
    #if targetEnvironment(simulator)
        private static let kIOHIDEventSystemClientTypeSimple: Int32 = 4
        private static let digitizerUsagePage: Int = 0x0D
        private static let touchScreenUsage: Int = 0x04
        // The `RTLD_DEFAULT` pseudo-handle, which Swift does not import.
        private static let defaultHandle: Int = -2
    #endif

    /// Resolves the symbols and finds the touch-screen service.
    ///
    /// Throws: `Unavailable`, naming what is missing.
    internal static func make() throws -> SimulatorHIDTouch {
        #if targetEnvironment(simulator)
            _ = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW)
            let createClient: CreateClient = try Self.find(
                "IOHIDEventSystemClientCreateWithType",
                as: CreateClient.self
            )
            guard let client = createClient(nil, Self.kIOHIDEventSystemClientTypeSimple, nil) else {
                throw Unavailable(description: "the Simulator's HID event system refused a client")
            }
            let digitizer: UInt64 = try Self.touchScreenID(client: client)
            return SimulatorHIDTouch(
                client: client,
                dispatch: try Self.find("IOHIDEventSystemClientDispatchEvent", as: Dispatch.self),
                createHand: try Self.find("IOHIDEventCreateDigitizerEvent", as: CreateHand.self),
                createFinger: try Self.find("IOHIDEventCreateDigitizerFingerEvent", as: CreateFinger.self),
                append: try Self.find("IOHIDEventAppendEvent", as: Append.self),
                setInt: try Self.find("IOHIDEventSetIntegerValue", as: SetInt.self),
                setSender: try Self.find("IOHIDEventSetSenderID", as: SetSender.self),
                release: try Self.find("CFRelease", as: Release.self),
                digitizer: digitizer
            )
        #else
            throw Unavailable(
                description: "hid needs the iOS Simulator; a real device's HID event system refuses the runner"
            )
        #endif
    }

    #if targetEnvironment(simulator)
        private static func find<T>(_ name: String, as _: T.Type) throws -> T {
            guard let symbol = dlsym(UnsafeMutableRawPointer(bitPattern: Self.defaultHandle), name) else {
                throw Unavailable(description: "the Simulator's IOKit has no \(name)")
            }
            return unsafeBitCast(symbol, to: T.self)
        }

        private static func touchScreenID(client: UnsafeMutableRawPointer) throws -> UInt64 {
            let copyServices: CopyServices = try Self.find(
                "IOHIDEventSystemClientCopyServices",
                as: CopyServices.self
            )
            let copyProperty: CopyProperty = try Self.find(
                "IOHIDServiceClientCopyProperty",
                as: CopyProperty.self
            )
            let registryID: RegistryID = try Self.find("IOHIDServiceClientGetRegistryID", as: RegistryID.self)
            let services: [AnyObject] = copyServices(client)?.takeRetainedValue() as? [AnyObject] ?? []
            // Usage page 0x0D (digitizer), usage 0x04 (touch screen).
            let found: UInt64? = services.lazy.compactMap { service -> UInt64? in
                let pointer: UnsafeRawPointer = .init(Unmanaged.passUnretained(service).toOpaque())
                func number(_ key: String) -> Int? {
                    copyProperty(pointer, key as CFString)?.takeRetainedValue() as? Int
                }
                guard number("PrimaryUsagePage") == Self.digitizerUsagePage,
                    number("PrimaryUsage") == Self.touchScreenUsage
                else { return nil }
                return registryID(pointer)?.takeUnretainedValue() as? UInt64
            }
            .first
            guard let found else {
                throw Unavailable(description: "the Simulator's HID event system lists no touch-screen digitizer")
            }
            return found
        }
    #endif
}
