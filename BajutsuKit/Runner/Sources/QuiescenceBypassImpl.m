// BE-0409 PoC EXPERIMENT — not for landing as-is. Depends on Apple PRIVATE API in XCUIAutomation
// (Xcode 27.2): XCUIApplicationProcess / XCUIApplication / XCAXClient_iOS quiescence methods,
// XCTRunnerDaemonSession's event synthesis, XCPointerEventPath and XCSynthesizedEventRecord.
// Any Xcode update may rename or remove them. Every entry point is env-gated and default off:
//
//   BAJUTSU_POC_TRACE_QUIESCENCE=1  wrap the quiescence / synthesis methods with timers only
//   BAJUTSU_POC_SKIP_QUIESCENCE=1   additionally turn the quiescence waits into no-ops
//                                   (WebDriverAgent's approach)
//   BAJUTSU_POC_TAP=eventpath       tapPoint synthesizes a raw XCPointerEventPath through
//                                   XCUIDevice.eventSynthesizer, bypassing XCUICoordinate.tap()
//
// Written in Objective-C because swizzling with the right arity and messaging private classes is
// direct here; Swift reaches it through NSClassFromString (no bridging header, so project.yml is
// untouched).

#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/runtime.h>
#import <objc/message.h>
#import <mach/mach_time.h>

static BOOL gSkip = NO;
static BOOL gInstalled = NO;
static NSLock *gLock;
static NSMutableArray<NSString *> *gTimeline;  // events of the current tap scope
static double gScopeStart = 0;
static BOOL gInScope = NO;

static double BJNowMs(void) {
    static mach_timebase_info_data_t tb;
    if (tb.denom == 0) mach_timebase_info(&tb);
    return (double)mach_absolute_time() * tb.numer / tb.denom / 1e6;
}

static void BJLog(NSString *msg) {
    NSString *line = [NSString stringWithFormat:@"bajutsu poc: %@\n", msg];
    [[NSFileHandle fileHandleWithStandardError] writeData:[line dataUsingEncoding:NSUTF8StringEncoding]];
}

static void BJRecord(NSString *name, double start, double end) {
    [gLock lock];
    if (gInScope) {
        [gTimeline addObject:[NSString stringWithFormat:@"%@@%.1f+%.1f", name, start - gScopeStart, end - start]];
        [gLock unlock];
    } else {
        [gLock unlock];
        // Outside a tap (e.g. a snapshot or query): one line per call so the log shows whether
        // reads pay a quiescence wait too.
        BJLog([NSString stringWithFormat:@"outside-tap %@ %.1fms", name, end - start]);
    }
}

static NSString *BJStripDigits(const char *enc) {
    NSMutableString *out = [NSMutableString string];
    for (const char *p = enc; p && *p; p++) {
        if (*p < '0' || *p > '9') [out appendFormat:@"%c", *p];
    }
    return out;
}

static Method BJFind(Class cls, SEL sel, NSString *expected) {
    Method m = class_getInstanceMethod(cls, sel);
    if (!m) {
        BJLog([NSString stringWithFormat:@"absent %s %s", class_getName(cls), sel_getName(sel)]);
        return NULL;
    }
    NSString *enc = BJStripDigits(method_getTypeEncoding(m));
    if (![enc isEqualToString:expected]) {
        BJLog([NSString stringWithFormat:@"skip %s %s: encoding %@ != expected %@",
               class_getName(cls), sel_getName(sel), enc, expected]);
        return NULL;
    }
    return m;
}

static void BJReport(Class cls, SEL sel, BOOL noop) {
    BJLog([NSString stringWithFormat:@"%@ -[%s %s]", noop ? @"replaced(no-op)" : @"wrapped(timed)",
           class_getName(cls), sel_getName(sel)]);
}

// -[XCUIApplicationProcess waitForQuiescenceIncludingAnimationsIdle:isPreEvent:]  v@:BB
static void BJHookWaitBB(Class cls, SEL sel, NSString *label) {
    Method m = BJFind(cls, sel, @"v@:BB");
    if (!m) return;
    typedef void (*Fn)(id, SEL, BOOL, BOOL);
    Fn orig = (Fn)method_getImplementation(m);
    BOOL noop = gSkip;
    method_setImplementation(m, imp_implementationWithBlock(^(id self_, BOOL anim, BOOL pre) {
        double t0 = BJNowMs();
        if (!noop) orig(self_, sel, anim, pre);
        BJRecord([NSString stringWithFormat:@"%@(anim=%d,pre=%d)", label, anim, pre], t0, BJNowMs());
    }));
    BJReport(cls, sel, noop);
}

// -[XCUIApplicationProcess waitForQuiescenceIncludingAnimationsIdle:usingActivity:isPreEvent:]
// v@:BBB in Xcode 27.2 (usingActivity is a BOOL, not an activity object).
static void BJHookWaitBBB(Class cls, SEL sel, NSString *label) {
    Method m = BJFind(cls, sel, @"v@:BBB");
    if (!m) return;
    typedef void (*Fn)(id, SEL, BOOL, BOOL, BOOL);
    Fn orig = (Fn)method_getImplementation(m);
    BOOL noop = gSkip;
    method_setImplementation(m, imp_implementationWithBlock(^(id self_, BOOL anim, BOOL activity, BOOL pre) {
        double t0 = BJNowMs();
        if (!noop) orig(self_, sel, anim, activity, pre);
        BJRecord([NSString stringWithFormat:@"%@(anim=%d,act=%d,pre=%d)", label, anim, activity, pre], t0,
                 BJNowMs());
    }));
    BJReport(cls, sel, noop);
}

// One-BOOL-argument methods returning void or BOOL; *noopAllowed* says whether skip mode may
// neutralize it (a no-op returning YES for the BOOL form).
static void BJHookB(Class cls, SEL sel, NSString *label, BOOL noopAllowed) {
    Method m = class_getInstanceMethod(cls, sel);
    if (!m) {
        BJLog([NSString stringWithFormat:@"absent %s %s", class_getName(cls), sel_getName(sel)]);
        return;
    }
    NSString *enc = BJStripDigits(method_getTypeEncoding(m));
    BOOL noop = gSkip && noopAllowed;
    if ([enc isEqualToString:@"v@:B"]) {
        typedef void (*Fn)(id, SEL, BOOL);
        Fn orig = (Fn)method_getImplementation(m);
        method_setImplementation(m, imp_implementationWithBlock(^(id self_, BOOL a) {
            double t0 = BJNowMs();
            if (!noop) orig(self_, sel, a);
            BJRecord([NSString stringWithFormat:@"%@(%d)", label, a], t0, BJNowMs());
        }));
    } else if ([enc isEqualToString:@"B@:B"]) {
        typedef BOOL (*Fn)(id, SEL, BOOL);
        Fn orig = (Fn)method_getImplementation(m);
        method_setImplementation(m, imp_implementationWithBlock(^BOOL(id self_, BOOL a) {
            double t0 = BJNowMs();
            BOOL r = noop ? YES : orig(self_, sel, a);
            BJRecord([NSString stringWithFormat:@"%@(%d)->%d", label, a, r], t0, BJNowMs());
            return r;
        }));
    } else {
        BJLog([NSString stringWithFormat:@"skip %s %s: encoding %@ unsupported", class_getName(cls),
               sel_getName(sel), enc]);
        return;
    }
    BJReport(cls, sel, noop);
}

// BAJUTSU_POC_CONFIRM_INTERVAL=<seconds>: overrides the daemon session's implicit event confirmation
// interval (how long testmanagerd waits to confirm a synthesized event) before each synthesis.
static void BJConfirmInterval(id session) {
    static BOOL logged = NO;
    SEL getSel = NSSelectorFromString(@"implicitEventConfirmationIntervalForCurrentContext");
    SEL setSel = NSSelectorFromString(@"setImplicitEventConfirmationIntervalForCurrentContextWithoutSideEffects:");
    Method getM = class_getInstanceMethod(object_getClass(session), getSel);
    Method setM = class_getInstanceMethod(object_getClass(session), setSel);
    NSString *want = NSProcessInfo.processInfo.environment[@"BAJUTSU_POC_CONFIRM_INTERVAL"];
    BOOL getOK = getM && [BJStripDigits(method_getTypeEncoding(getM)) isEqualToString:@"d@:"];
    BOOL setOK = setM && [BJStripDigits(method_getTypeEncoding(setM)) isEqualToString:@"v@:d"];
    if (!logged) {
        logged = YES;
        BJLog([NSString stringWithFormat:@"confirm interval getter %s / setter %s; current=%.3fs; override=%@",
               getM ? method_getTypeEncoding(getM) : "absent", setM ? method_getTypeEncoding(setM) : "absent",
               getOK ? ((double (*)(id, SEL))objc_msgSend)(session, getSel) : -1.0, want ?: @"none"]);
    }
    if (want && setOK) ((void (*)(id, SEL, double))objc_msgSend)(session, setSel, want.doubleValue);
}

// -[XCTRunnerDaemonSession synthesizeEvent:completion:] — timed for its synchronous part only; the
// completion's block signature is not in the method encoding, so it is passed through untouched.
static void BJHookSynth(Class cls, SEL sel, NSString *label) {
    Method m = class_getInstanceMethod(cls, sel);
    if (!m) {
        BJLog([NSString stringWithFormat:@"absent %s %s", class_getName(cls), sel_getName(sel)]);
        return;
    }
    NSString *enc = BJStripDigits(method_getTypeEncoding(m));
    if ([enc isEqualToString:@"v@:@@?"]) {
        typedef void (*Fn)(id, SEL, id, id);
        Fn orig = (Fn)method_getImplementation(m);
        method_setImplementation(m, imp_implementationWithBlock(^(id self_, id ev, id completion) {
            double t0 = BJNowMs();
            orig(self_, sel, ev, completion);
            BJRecord(label, t0, BJNowMs());
        }));
    } else if ([enc isEqualToString:@"@@:@@?"]) {
        typedef id (*Fn)(id, SEL, id, id);
        Fn orig = (Fn)method_getImplementation(m);
        method_setImplementation(m, imp_implementationWithBlock(^id(id self_, id ev, id completion) {
            BJConfirmInterval(self_);
            double t0 = BJNowMs();
            id r = orig(self_, sel, ev, completion);
            BJRecord(label, t0, BJNowMs());
            return r;
        }));
    } else {
        BJLog([NSString stringWithFormat:@"skip %s %s: encoding %@ unsupported", class_getName(cls),
               sel_getName(sel), enc]);
        return;
    }
    BJReport(cls, sel, NO);
}

static void BJDiscover(void) {
    unsigned int nClasses = 0;
    Class *classes = objc_copyClassList(&nClasses);
    NSUInteger hits = 0;
    for (unsigned int i = 0; i < nClasses; i++) {
        const char *cname = class_getName(classes[i]);
        if (strncmp(cname, "XC", 2) != 0 && strncmp(cname, "_XC", 3) != 0) continue;
        for (int meta = 0; meta < 2; meta++) {
            Class c = meta ? object_getClass(classes[i]) : classes[i];
            unsigned int nMethods = 0;
            Method *methods = class_copyMethodList(c, &nMethods);
            for (unsigned int j = 0; j < nMethods; j++) {
                const char *s = sel_getName(method_getName(methods[j]));
                if (strstr(s, "uiescence") || strstr(s, "ynthesizeEvent")) {
                    BJLog([NSString stringWithFormat:@"found %c[%s %s] %s", meta ? '+' : '-', cname, s,
                           method_getTypeEncoding(methods[j])]);
                    hits++;
                }
            }
            free(methods);
        }
    }
    free(classes);
    BJLog([NSString stringWithFormat:@"discovery: %lu selectors matching *uiescence* / *ynthesizeEvent*",
           (unsigned long)hits]);
}

@interface BJQuiescenceBypass : NSObject
@end

@implementation BJQuiescenceBypass

+ (NSNumber *)installWithSkip:(NSNumber *)skip {
    if (gInstalled) return @YES;
    gInstalled = YES;
    gSkip = skip.boolValue;
    gLock = [NSLock new];
    gTimeline = [NSMutableArray array];
    BJLog([NSString stringWithFormat:@"QuiescenceBypass PoC (private API) installing, skip=%d", gSkip]);
    BJDiscover();

    Class proc = NSClassFromString(@"XCUIApplicationProcess");
    Class app = NSClassFromString(@"XCUIApplication");
    Class ax = NSClassFromString(@"XCAXClient_iOS");
    Class daemon = NSClassFromString(@"XCTRunnerDaemonSession");
    if (proc) {
        BJHookWaitBB(proc, NSSelectorFromString(@"waitForQuiescenceIncludingAnimationsIdle:isPreEvent:"),
                     @"proc.waitQ");
        BJHookWaitBBB(proc,
                      NSSelectorFromString(@"waitForQuiescenceIncludingAnimationsIdle:usingActivity:isPreEvent:"),
                      @"proc.waitQActivity");
        BJHookB(proc, NSSelectorFromString(@"_initiateQuiescenceChecksIncludingAnimationsIdle:"),
                @"proc.initiateQ", NO);
    }
    if (app) BJHookB(app, NSSelectorFromString(@"_waitForQuiescenceAsPreEvent:"), @"app.waitQ", NO);
    if (ax) {
        BJHookB(ax, NSSelectorFromString(@"waitForQuiescenceOnAllForegroundApplicationsAsPreEvent:"),
                @"ax.waitQAllFg", YES);
    }
    if (daemon) BJHookSynth(daemon, NSSelectorFromString(@"synthesizeEvent:completion:"), @"daemon.synth");
    return @YES;
}

+ (void)beginTap {
    if (!gInstalled) return;
    [gLock lock];
    [gTimeline removeAllObjects];
    gScopeStart = BJNowMs();
    gInScope = YES;
    [gLock unlock];
}

+ (void)endTap:(NSString *)label {
    if (!gInstalled) return;
    [gLock lock];
    double total = BJNowMs() - gScopeStart;
    NSString *events = [gTimeline componentsJoinedByString:@" "];
    gInScope = NO;
    [gLock unlock];
    BJLog([NSString stringWithFormat:@"tap %@ total=%.1fms events=[%@]", label, total, events]);
}

/// Taps (x, y) — screen points, portrait — with a raw touch event record, the route WebDriverAgent's
/// FBXCTestDaemonsProxy takes. Returns @YES when the synthesizer called back without an error.
+ (NSNumber *)tapEventPathX:(NSNumber *)x y:(NSNumber *)y {
    Class pathCls = NSClassFromString(@"XCPointerEventPath");
    Class recCls = NSClassFromString(@"XCSynthesizedEventRecord");
    Class devCls = NSClassFromString(@"XCUIDevice");
    if (!pathCls || !recCls || !devCls) {
        BJLog(@"eventpath: private classes missing");
        return @NO;
    }
    CGPoint pt = CGPointMake(x.doubleValue, y.doubleValue);
    id path = ((id (*)(id, SEL, CGPoint, double))objc_msgSend)(
        [pathCls alloc], NSSelectorFromString(@"initForTouchAtPoint:offset:"), pt, 0.0);
    NSString *hold = NSProcessInfo.processInfo.environment[@"BAJUTSU_POC_TAP_HOLD"];  // seconds
    ((void (*)(id, SEL, double))objc_msgSend)(path, NSSelectorFromString(@"liftUpAtOffset:"),
                                              hold ? hold.doubleValue : 0.05);
    id rec = ((id (*)(id, SEL, id, long long))objc_msgSend)(
        [recCls alloc], NSSelectorFromString(@"initWithName:interfaceOrientation:"), @"bajutsu-poc-tap",
        (long long)1 /* UIInterfaceOrientationPortrait */);
    ((void (*)(id, SEL, id))objc_msgSend)(rec, NSSelectorFromString(@"addPointerEventPath:"), path);
    id device = ((id (*)(id, SEL))objc_msgSend)((id)devCls, NSSelectorFromString(@"sharedDevice"));
    id synth = ((id (*)(id, SEL))objc_msgSend)(device, NSSelectorFromString(@"eventSynthesizer"));
    if (!synth) {
        BJLog(@"eventpath: no eventSynthesizer");
        return @NO;
    }
    __block BOOL done = NO;
    __block BOOL failed = NO;
    double t0 = BJNowMs();
    // XCUIEventSynthesizing's completion is (BOOL, NSError *) per WDA's headers; the error is only
    // compared with nil, never retained, in case this Xcode's signature differs.
    void (^completion)(BOOL, __unsafe_unretained id) = ^(BOOL ok, __unsafe_unretained id err) {
        failed = (err != nil);
        done = YES;
    };
    ((void (*)(id, SEL, id, id))objc_msgSend)(synth, NSSelectorFromString(@"synthesizeEvent:completion:"),
                                              rec, completion);
    double sent = BJNowMs();
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:5];
    while (!done && [deadline timeIntervalSinceNow] > 0) {
        [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode
                                 beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.002]];
    }
    BJRecord([NSString stringWithFormat:@"eventpath.callback(done=%d,err=%d,sync=%.1f)", done, failed,
              sent - t0],
             t0, BJNowMs());
    return @(done && !failed);
}

@end
