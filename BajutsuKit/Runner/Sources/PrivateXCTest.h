// The private XCUIAutomation surface the non-public tap synthesis modes reach (BE-0409). Every
// class and selector is resolved by name at run time and checked by the `...UnavailableReason`
// methods, which the runner calls before it serves, so an Xcode that renamed one fails the runner's
// startup with the missing name instead of a tap that silently does nothing.

#import <CoreGraphics/CoreGraphics.h>
#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

@interface BJPrivateXCTest : NSObject

/// Why XCUITest's own pre-event work (the idle wait and the interruption check) cannot be called
/// apart from its tap, or nil.
+ (nullable NSString *)preEventUnavailableReason;

/// XCUITest's wait for *application* to go idle before an event, the one `tap()` starts with.
+ (void)waitForIdleBeforeEventOf:(id)application NS_SWIFT_NAME(waitForIdleBeforeEvent(of:));

/// XCUITest's check for an interrupting element over *element*, read against *snapshot* (an
/// `XCElementSnapshot` of it), which hands any it finds to the registered interruption monitors as
/// `tap()` does before it synthesizes. NO, with *failure* set, when an interruption was left
/// unhandled or the call raised.
+ (BOOL)interruptionsClearFor:(id)element
                     snapshot:(id)snapshot
                      failure:(NSString *_Nullable *_Nullable)failure
    NS_SWIFT_NAME(interruptionsClear(for:snapshot:failure:));

/// The snapshot XCUITest last resolved *element* to, read from the whole app's tree, so its
/// ancestors are known: the interruption check needs them to tell an alert the element sits in from
/// one over it. Nil when the element has not been resolved or the call raised.
+ (nullable id)resolvedSnapshotOf:(id)element NS_SWIFT_NAME(resolvedSnapshot(of:));

/// Why XCUITest's own hit point cannot be read off an element snapshot, or nil.
+ (nullable NSString *)hitPointUnavailableReason;

/// Why the reduced-attribute snapshot cannot be requested, or nil.
+ (nullable NSString *)leanSnapshotUnavailableReason;

/// XCUITest's hit point for *snapshot* (an `XCElementSnapshot`) and whether it is hittable, the
/// pair `XCUIElement.isHittable` and `tap()` compute. NO, with *failure* set, when it cannot say.
+ (BOOL)hitPointOf:(id)snapshot
             point:(CGPoint *)point
          hittable:(BOOL *)hittable
           failure:(NSString *_Nullable *_Nullable)failure;

/// One snapshot of *application* holding only the attributes a selector reads, or nil.
+ (nullable id)leanSnapshotOf:(id)application;

/// Why an element cannot be snapshotted without XCUITest's resolution retries, or nil.
+ (nullable NSString *)snapshotNoRetryUnavailableReason;

/// *element*'s snapshot from one resolution of its query, recorded as the element's last snapshot as
/// `snapshot()` records it, or nil when the query matches nothing or the call raised: `snapshot()`
/// first retries a query that matches nothing for about two seconds.
+ (nullable id)snapshotNoRetryOf:(id)element NS_SWIFT_NAME(snapshotNoRetry(of:));

/// The interface orientation XCUITest last saw *application* in, as a `UIInterfaceOrientation`.
+ (NSInteger)interfaceOrientationOf:(id)application;

@end

NS_ASSUME_NONNULL_END
