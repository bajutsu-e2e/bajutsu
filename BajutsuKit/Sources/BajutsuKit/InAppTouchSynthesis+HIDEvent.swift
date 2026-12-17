#if DEBUG && canImport(UIKit)
    import Foundation
    import UIKit

    extension InAppTouchSynthesis {
        private typealias CreateHand =
            @convention(c) (
                CFAllocator?, UInt64, UInt32, UInt32, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double,
                Bool, Bool, UInt32
            ) -> UnsafeMutableRawPointer?
        private typealias CreateFinger =
            @convention(c) (
                CFAllocator?, UInt64, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double, Bool, Bool, UInt32
            ) -> UnsafeMutableRawPointer?
        private typealias Append = @convention(c) (UnsafeMutableRawPointer, UnsafeMutableRawPointer, UInt32) -> Void
        private typealias SetInt = @convention(c) (UnsafeMutableRawPointer, UInt32, Int) -> Void
        private typealias SetFloat = @convention(c) (UnsafeMutableRawPointer, UInt32, Double) -> Void
        private typealias SetSender = @convention(c) (UnsafeMutableRawPointer, UInt64) -> Void
        private typealias SetDigitizerInfo =
            @convention(c) (
                UnsafeMutableRawPointer, UInt32, Bool, Bool, CFString?, Double, Float
            ) -> Void

        private static let iokit: String = "/System/Library/Frameworks/IOKit.framework/IOKit"
        private static let backboard: String =
            "/System/Library/PrivateFrameworks/BackBoardServices.framework/BackBoardServices"
        private static let createHand: CreateHand? = symbol(iokit, "IOHIDEventCreateDigitizerEvent", CreateHand.self)
        private static let createFinger: CreateFinger? = symbol(
            iokit,
            "IOHIDEventCreateDigitizerFingerEvent",
            CreateFinger.self
        )
        private static let append: Append? = symbol(iokit, "IOHIDEventAppendEvent", Append.self)
        private static let setInt: SetInt? = symbol(iokit, "IOHIDEventSetIntegerValue", SetInt.self)
        private static let setFloat: SetFloat? = symbol(iokit, "IOHIDEventSetFloatValue", SetFloat.self)
        private static let setSender: SetSender? = symbol(iokit, "IOHIDEventSetSenderID", SetSender.self)
        private static let setDigitizerInfo: SetDigitizerInfo? = symbol(
            backboard,
            "BKSHIDEventSetDigitizerInfo",
            SetDigitizerInfo.self
        )

        private static let transducerHand: UInt32 = 3
        private static let eventRange: UInt32 = 0x1
        private static let eventTouch: UInt32 = 0x2
        /// IOHID field numbers carry their event type, the digitizer's 11, in the upper half.
        private static let fieldIsDisplayIntegrated: UInt32 = 0x000B_0019
        private static let fieldMajorRadius: UInt32 = 0x000B_0014
        private static let fieldMinorRadius: UInt32 = 0x000B_0015
        private static let fingerIndex: UInt32 = 1
        private static let fingerIdentity: UInt32 = 2
        private static let fingerRadius: Double = 5
        /// Any fixed id: UIKit keys a touch stream on it, and a system digitizer's id never reaches an app.
        private static let senderID: UInt64 = 0x0000_0000_BA70_7500

        /// What is missing for this route, or nil.
        internal static var missingSymbol: String? {
            let found: [(String, Bool)] = [
                ("IOHIDEventCreateDigitizerEvent", createHand != nil),
                ("IOHIDEventCreateDigitizerFingerEvent", createFinger != nil),
                ("IOHIDEventAppendEvent", append != nil), ("IOHIDEventSetIntegerValue", setInt != nil),
                ("IOHIDEventSetFloatValue", setFloat != nil), ("IOHIDEventSetSenderID", setSender != nil),
                ("BKSHIDEventSetDigitizerInfo", setDigitizerInfo != nil),
                (
                    "-[UIApplication _enqueueHIDEvent:]",
                    UIApplication.shared.responds(to: NSSelectorFromString("_enqueueHIDEvent:"))
                ),
                ("-[UIWindow _contextId]", UIWindow.instancesRespond(to: NSSelectorFromString("_contextId"))),
            ]
            return found.first { !$0.1 }?.0
        }

        /// A retained digitizer event for one finger at `point`, screen points, touching or lifted,
        /// addressed to the window with `contextID`.
        internal static func hidEvent(
            _ point: CGPoint,
            touching: Bool,
            contextID: UInt32
        ) -> UnsafeMutableRawPointer? {
            guard let createHand, let append, let setInt, let setFloat, let setSender,
                let setDigitizerInfo
            else {
                return nil
            }
            let timestamp: UInt64 = mach_absolute_time()
            let mask: UInt32 = eventRange | eventTouch
            guard
                let hand = createHand(
                    kCFAllocatorDefault,
                    timestamp,
                    transducerHand,
                    0,
                    0,
                    mask,
                    0,
                    Double(point.x),
                    Double(point.y),
                    0,
                    0,
                    0,
                    touching,
                    touching,
                    0
                )
            else {
                return nil
            }
            setInt(hand, fieldIsDisplayIntegrated, 1)
            setSender(hand, senderID)
            guard let finger = fingerEvent(point, touching: touching, timestamp: timestamp, mask: mask) else {
                // A hand with no finger in it carries no touch; the caller reports the tap unsent.
                Unmanaged<AnyObject>.fromOpaque(hand).release()
                return nil
            }
            setFloat(finger, fieldMajorRadius, fingerRadius)
            setFloat(finger, fieldMinorRadius, fingerRadius)
            append(hand, finger, 0)
            Unmanaged<AnyObject>.fromOpaque(finger).release()
            setDigitizerInfo(hand, contextID, false, false, nil, 0, 0)
            return hand
        }

        private static func fingerEvent(
            _ point: CGPoint,
            touching: Bool,
            timestamp: UInt64,
            mask: UInt32
        ) -> UnsafeMutableRawPointer? {
            createFinger?(
                kCFAllocatorDefault,
                timestamp,
                fingerIndex,
                fingerIdentity,
                mask,
                Double(point.x),
                Double(point.y),
                0,
                touching ? 1 : 0,
                0,
                touching,
                touching,
                0
            )
        }

        private static func symbol<T>(_ library: String, _ name: String, _: T.Type) -> T? {
            guard let handle = dlopen(library, RTLD_NOW), let address = dlsym(handle, name) else {
                return nil
            }
            return unsafeBitCast(address, to: T.self)
        }
    }
#endif
