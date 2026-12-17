import XCTest

@testable import BajutsuRunner

/// The banner half of the interruption monitor (BE-0416).
///
/// Recognition is what keeps a notification banner off the alert path entirely — reaching
/// `label(for:)` is what used to fail an otherwise passing step — and the store is what carries the
/// swipe into the run's report.
internal final class NotificationBannerTests: XCTestCase {
    override internal func setUp() {
        super.setUp()
        InterruptionPolicyStore.shared.setPolicy(InterruptionPolicy())
    }

    override internal func tearDown() {
        // Leaves the process-wide store clean for whichever test runs next.
        InterruptionPolicyStore.shared.setPolicy(InterruptionPolicy())
        super.tearDown()
    }

    internal func testRecognizesSpringBoardsBannerIdentifier() {
        // Measured identical on iOS 18.6 and 26.5 (BE-0416 Unit 1).
        XCTAssertTrue(isNotificationBanner(identifier: "NotificationShortLookView"))
    }

    internal func testDoesNotRecognizeAnAlertOrAnEmptyIdentifier() {
        XCTAssertFalse(isNotificationBanner(identifier: ""))
        XCTAssertFalse(isNotificationBanner(identifier: "ShortLook.Platter.Content.Seamless"))
    }

    internal func testABannersOwnButtonCanNeverIdentifyARule() {
        // Why recognition has to happen before the policy is consulted: a banner's only button is
        // the notification's own text, so a governed run reached `label(for:)`, found nothing, and
        // recorded an undeclared interruption that failed the step (BE-0416 Unit 1, measured).
        let policy = InterruptionPolicy(
            rules: [InterruptionRule(identify: ["Allow", "Don't Allow"], tap: "Don't Allow")],
            governs: true
        )
        XCTAssertNil(policy.label(for: ["now, Probe Banner 1, some notification body."]))
    }

    internal func testDrainReportsSwipedBannersApartFromTappedLabels() {
        let store: InterruptionPolicyStore = .shared
        store.record("Not Now")
        store.recordBanner("Ready for Apple Intelligence")
        let drained: InterruptionRecords = store.drain()
        XCTAssertEqual(drained.tapped, ["Not Now"])
        XCTAssertEqual(drained.banners, ["Ready for Apple Intelligence"])
        XCTAssertTrue(drained.declined.isEmpty)
    }

    internal func testDrainClearsTheBannersItReported() {
        let store: InterruptionPolicyStore = .shared
        store.recordBanner("first")
        XCTAssertEqual(store.drain().banners, ["first"])
        XCTAssertTrue(store.drain().banners.isEmpty)
    }

    internal func testSettingAPolicyDropsBannersQueuedUnderThePreviousOne() {
        // Same reason the tapped and declined queues are cleared: what is pending belongs to
        // whichever scenario set the policy it happened under.
        let store: InterruptionPolicyStore = .shared
        store.recordBanner("from the previous scenario")
        store.setPolicy(InterruptionPolicy(rules: [], governs: true))
        XCTAssertTrue(store.drain().banners.isEmpty)
    }

    internal func testBannersAreOrderedOldestFirst() {
        let store: InterruptionPolicyStore = .shared
        store.recordBanner("first")
        store.recordBanner("second")
        XCTAssertEqual(store.drain().banners, ["first", "second"])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
