// Private XCUIAutomation API (Xcode 27.2), reached for the non-public tap synthesis modes (BE-0409).
// Objective-C because messaging private classes with struct arguments is direct here; the Swift
// side reaches it through the target's bridging header.

#import "PrivateXCTest.h"

#import <objc/message.h>
#import <objc/runtime.h>

static NSString *BJMissing(NSString *what) {
    return [NSString stringWithFormat:@"this Xcode's XCUIAutomation has no %@", what];
}

static id BJSharedDevice(void) {
    Class device = NSClassFromString(@"XCUIDevice");
    SEL shared = NSSelectorFromString(@"sharedDevice");
    if (!device || ![device respondsToSelector:shared]) return nil;
    return ((id (*)(id, SEL))objc_msgSend)((id)device, shared);
}

static id BJAccessibilityInterface(void) {
    id device = BJSharedDevice();
    SEL getter = NSSelectorFromString(@"accessibilityInterface");
    return [device respondsToSelector:getter] ? ((id (*)(id, SEL))objc_msgSend)(device, getter) : nil;
}

// XCUITest's own snapshot request minus the size classes, window ids, focus and placeholder, which
// no selector reads; traits carry enabled and selected.
static NSArray<NSString *> *BJLeanAttributes(void) {
    return @[
        @"XC_kAXXCAttributeElementBaseType", @"XC_kAXXCAttributeValue", @"XC_kAXXCAttributeAutomationType",
        @"XC_kAXXCAttributeIdentifier", @"XC_kAXXCAttributeTraits", @"XC_kAXXCAttributeFrame",
        @"XC_kAXXCAttributeLabel", @"XC_kAXXCAttributeElementType"
    ];
}

@implementation BJPrivateXCTest

+ (NSString *)preEventUnavailableReason {
    Class app = NSClassFromString(@"XCUIApplication");
    Class element = NSClassFromString(@"XCUIElement");
    if (![app instancesRespondToSelector:NSSelectorFromString(@"_waitForQuiescenceAsPreEvent:")]) {
        return BJMissing(@"-[XCUIApplication _waitForQuiescenceAsPreEvent:]");
    }
    if (![element instancesRespondToSelector:NSSelectorFromString(@"_allUIInterruptionsHandledForElementSnapshot:error:")]) {
        return BJMissing(@"-[XCUIElement _allUIInterruptionsHandledForElementSnapshot:error:]");
    }
    if (![element instancesRespondToSelector:NSSelectorFromString(@"lastSnapshot")]) {
        return BJMissing(@"-[XCUIElement lastSnapshot]");
    }
    return nil;
}

+ (id)resolvedSnapshotOf:(id)element {
    @try {
        return [element valueForKey:@"lastSnapshot"];
    } @catch (NSException *exception) {
        return nil;
    }
}

+ (void)waitForIdleBeforeEventOf:(id)application {
    ((void (*)(id, SEL, BOOL))objc_msgSend)(application, NSSelectorFromString(@"_waitForQuiescenceAsPreEvent:"), YES);
}

+ (BOOL)interruptionsClearFor:(id)element snapshot:(id)snapshot failure:(NSString **)failure {
    NSError *error = nil;
    BOOL clear = NO;
    @try {
        clear = ((BOOL (*)(id, SEL, id, NSError **))objc_msgSend)(
            element, NSSelectorFromString(@"_allUIInterruptionsHandledForElementSnapshot:error:"), snapshot, &error);
    } @catch (NSException *exception) {
        if (failure) *failure = [NSString stringWithFormat:@"the interruption check raised %@: %@", exception.name, exception.reason];
        return NO;
    }
    if (!clear && failure) {
        *failure = error ? error.localizedDescription : @"an interruption was left unhandled";
    }
    return clear;
}

+ (NSString *)hitPointUnavailableReason {
    Class snapshot = NSClassFromString(@"XCElementSnapshot");
    Class result = NSClassFromString(@"XCUIHitPointResult");
    if (!snapshot || ![snapshot instancesRespondToSelector:NSSelectorFromString(@"hitPoint:")]) {
        return BJMissing(@"-[XCElementSnapshot hitPoint:]");
    }
    if (!result || ![result instancesRespondToSelector:NSSelectorFromString(@"hitPoint")] ||
        ![result instancesRespondToSelector:NSSelectorFromString(@"isHittable")]) {
        return BJMissing(@"XCUIHitPointResult's hitPoint and isHittable");
    }
    return nil;
}

+ (NSString *)leanSnapshotUnavailableReason {
    Class app = NSClassFromString(@"XCUIApplication");
    if (![app instancesRespondToSelector:NSSelectorFromString(@"accessibilityElement")]) {
        return BJMissing(@"-[XCUIApplication accessibilityElement]");
    }
    id ax = BJAccessibilityInterface();
    if (![ax respondsToSelector:NSSelectorFromString(@"requestSnapshotForElement:attributes:parameters:error:")]) {
        return BJMissing(@"-[XCUIAccessibilityInterface requestSnapshotForElement:attributes:parameters:error:]");
    }
    return nil;
}

+ (BOOL)hitPointOf:(id)snapshot point:(CGPoint *)point hittable:(BOOL *)hittable failure:(NSString **)failure {
    SEL hitPoint = NSSelectorFromString(@"hitPoint:");
    if (![snapshot respondsToSelector:hitPoint]) {
        if (failure) *failure = [NSString stringWithFormat:@"%@ has no hitPoint:", [snapshot class]];
        return NO;
    }
    NSError *error = nil;
    id result = ((id (*)(id, SEL, NSError **))objc_msgSend)(snapshot, hitPoint, &error);
    if (!result) {
        // XCUITest reports an element it cannot compute a point for as not hittable, which is
        // what `isHittable` answers for it too.
        *point = CGPointZero;
        *hittable = NO;
        return YES;
    }
    *point = ((CGPoint (*)(id, SEL))objc_msgSend)(result, NSSelectorFromString(@"hitPoint"));
    *hittable = ((BOOL (*)(id, SEL))objc_msgSend)(result, NSSelectorFromString(@"isHittable"));
    return YES;
}

// The app's accessibility element, cached across reads so a read skips XCUITest's per-snapshot
// application lookup; dropped on a failed read so a relaunched app is looked up again.
static id gLeanElement;
static __weak id gLeanApplication;

+ (id)leanSnapshotOf:(id)application {
    id ax = BJAccessibilityInterface();
    SEL request = NSSelectorFromString(@"requestSnapshotForElement:attributes:parameters:error:");
    SEL elementGetter = NSSelectorFromString(@"accessibilityElement");
    if (![ax respondsToSelector:request] || ![application respondsToSelector:elementGetter]) return nil;
    if (!gLeanElement || gLeanApplication != application) {
        gLeanElement = ((id (*)(id, SEL))objc_msgSend)(application, elementGetter);
        gLeanApplication = application;
    }
    NSError *error = nil;
    id result = nil;
    @try {
        result = ((id (*)(id, SEL, id, id, id, NSError **))objc_msgSend)(
            ax, request, gLeanElement, BJLeanAttributes(), nil, &error);
    } @catch (NSException *exception) {
        result = nil;
    }
    // The request answers with a wrapper on some Xcodes; the tree is its root.
    for (NSString *name in @[ @"rootElementSnapshot", @"elementSnapshot" ]) {
        SEL inner = NSSelectorFromString(name);
        if (result && ![result respondsToSelector:NSSelectorFromString(@"children")] &&
            [result respondsToSelector:inner]) {
            result = ((id (*)(id, SEL))objc_msgSend)(result, inner);
        }
    }
    if (!result || ![result respondsToSelector:NSSelectorFromString(@"children")]) {
        gLeanElement = nil;
        return nil;
    }
    return result;
}

+ (NSInteger)interfaceOrientationOf:(id)application {
    SEL getter = NSSelectorFromString(@"interfaceOrientation");
    if (![application respondsToSelector:getter]) return 1;  // UIInterfaceOrientationPortrait
    NSInteger orientation = ((NSInteger (*)(id, SEL))objc_msgSend)(application, getter);
    return orientation == 0 ? 1 : orientation;
}

+ (NSString *)snapshotNoRetryUnavailableReason {
    Class element = NSClassFromString(@"XCUIElement");
    Class query = NSClassFromString(@"XCUIElementQuery");
    if (![element instancesRespondToSelector:NSSelectorFromString(@"query")]) {
        return BJMissing(@"-[XCUIElement query]");
    }
    if (![element instancesRespondToSelector:NSSelectorFromString(@"setLastSnapshot:")]) {
        return BJMissing(@"-[XCUIElement setLastSnapshot:]");
    }
    if (![query instancesRespondToSelector:NSSelectorFromString(@"uniqueMatchingSnapshotWithError:")]) {
        return BJMissing(@"-[XCUIElementQuery uniqueMatchingSnapshotWithError:]");
    }
    return nil;
}

+ (id)snapshotNoRetryOf:(id)element {
    @try {
        id query = ((id (*)(id, SEL))objc_msgSend)(element, NSSelectorFromString(@"query"));
        NSError *error = nil;
        id snapshot = ((id (*)(id, SEL, NSError **))objc_msgSend)(
            query, NSSelectorFromString(@"uniqueMatchingSnapshotWithError:"), &error);
        if (snapshot) {
            ((void (*)(id, SEL, id))objc_msgSend)(element, NSSelectorFromString(@"setLastSnapshot:"), snapshot);
        }
        return snapshot;
    } @catch (NSException *exception) {
        return nil;
    }
}

@end
