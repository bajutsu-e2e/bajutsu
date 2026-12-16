import XCTest

@testable import BajutsuRunner

/// How the runner reads the app's answer to an `inApp` tap (BE-0409): once the app has handed the
/// last lift to UIKit's queue, the tap is never reported unsent, so the host never sends it again.
internal final class InAppTapAnswerTests: XCTestCase {
    private func read(_ reply: String?) -> InAppTapAnswer {
        self.read(reply, handedOver: false)
    }

    private func read(_ reply: String?, handedOver: Bool) -> InAppTapAnswer {
        self.read(reply, handedOver: handedOver, peerClosed: false)
    }

    private func read(_ reply: String?, handedOver: Bool, peerClosed: Bool) -> InAppTapAnswer {
        InAppTapAnswer.read(
            reply: reply,
            requestSent: true,
            handedOver: handedOver,
            peerClosed: peerClosed
        ) { true }
    }

    private func readUnsent(appRunning: Bool) -> InAppTapAnswer {
        InAppTapAnswer.read(
            reply: nil,
            requestSent: false,
            handedOver: false,
            peerClosed: false
        ) { appRunning }
    }

    internal func testOkIsDeliveredWithNothingToLog() {
        XCTAssertEqual(self.read("ok", handedOver: true), InAppTapAnswer(delivery: .delivered, note: nil))
    }

    internal func testAnUnconfirmedDispatchIsDeliveredAndSaysWhatARunLoses() {
        for reply in ["ok unconfirmed", "ok unwaited"] {
            let answer: InAppTapAnswer = self.read(reply, handedOver: true)
            XCTAssertEqual(answer.delivery, .delivered)
            XCTAssertEqual(
                answer.note?.hasSuffix("a read right after this tap can see the screen from before it"),
                true,
                reply
            )
        }
        XCTAssertNotEqual(
            self.read("ok unconfirmed", handedOver: true).note,
            self.read("ok unwaited", handedOver: true).note
        )
    }

    internal func testAnOutIsOutOfReachWithItsReason() {
        XCTAssertEqual(
            self.read("out the app is not the active app").delivery,
            .outOfReach("the app is not the active app")
        )
    }

    internal func testAnErrorAfterTheHandOverIsDelivered() {
        let answer: InAppTapAnswer = self.read("err UIKit did not dispatch the touch within 2s", handedOver: true)
        XCTAssertEqual(answer.delivery, .delivered)
        XCTAssertEqual(
            answer.note,
            "the app answered \"err UIKit did not dispatch the touch within 2s\" after the tap's last lift went to "
                + "UIKit's queue; counted as delivered"
        )
    }

    internal func testNoAnswerAfterTheHandOverIsDelivered() {
        XCTAssertEqual(self.read(nil, handedOver: true).delivery, .delivered)
        XCTAssertEqual(self.read(nil, handedOver: true, peerClosed: true).delivery, .delivered)
        XCTAssertEqual(
            self.read(nil, handedOver: true, peerClosed: true).note?.hasPrefix("the app stopped"),
            true
        )
    }

    internal func testAnErrorBeforeTheHandOverFails() {
        XCTAssertEqual(
            self.read("err the window has no context id").delivery,
            .failed("the app answered the tap with \"err the window has no context id\"")
        )
        XCTAssertEqual(
            self.read(nil, handedOver: false, peerClosed: true).delivery,
            .failed("the app answered the tap with nothing")
        )
    }

    internal func testNothingWrittenToAStoppedAppGoesThroughXCUITest() {
        XCTAssertEqual(
            self.readUnsent(appRunning: false).delivery,
            .outOfReach("the app is not running in the foreground")
        )
        XCTAssertEqual(
            self.readUnsent(appRunning: true).delivery,
            .failed("the app answered the tap with nothing")
        )
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
