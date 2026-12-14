// The private XCUIAutomation surface the non-public tap synthesis modes reach (BE-0409). Every
// class and selector is resolved by name at run time and checked by the `...UnavailableReason`
// methods, which the runner calls before it serves, so an Xcode that renamed one fails the runner's
// startup with the missing name instead of a tap that silently does nothing.

#import <CoreGraphics/CoreGraphics.h>
#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

@interface BJPrivateXCTest : NSObject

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

/// The interface orientation XCUITest last saw *application* in, as a `UIInterfaceOrientation`.
+ (NSInteger)interfaceOrientationOf:(id)application;

@end

NS_ASSUME_NONNULL_END
