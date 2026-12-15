import XCTest
@testable import BajutsuRunner

/// How the runner reads the app's answer to an `inApp` tap (BE-0409): once the app has handed the
/// last lift to UIKit's queue, the tap is never reported unsent, so the host never sends it again.
final class InAppTapAnswerTests: XCTestCase {
    private func read(
        _ reply: String?, requestSent: Bool = true, handedOver: Bool = false, peerClosed: Bool = false,
        appRunning: Bool = true
    ) -> InAppTapAnswer {
        InAppTapAnswer.read(
            reply: reply, requestSent: requestSent, handedOver: handedOver, peerClosed: peerClosed,
            appRunning: { appRunning })
    }

    func testOkIsDeliveredWithNothingToLog() {
        XCTAssertEqual(read("ok", handedOver: true), InAppTapAnswer(delivery: .delivered, note: nil))
    }

    func testAnUnconfirmedDispatchIsDeliveredAndSaysWhatARunLoses() {
        for reply in ["ok unconfirmed", "ok unwaited"] {
            let answer = read(reply, handedOver: true)
            XCTAssertEqual(answer.delivery, .delivered)
            XCTAssertTrue(
                answer.note?.hasSuffix("a read right after this tap can see the screen from before it") == true, reply)
        }
        XCTAssertNotEqual(read("ok unconfirmed", handedOver: true).note, read("ok unwaited", handedOver: true).note)
    }

    func testAnOutIsOutOfReachWithItsReason() {
        XCTAssertEqual(read("out the app is not the active app").delivery, .outOfReach("the app is not the active app"))
    }

    func testAnErrorAfterTheHandOverIsDelivered() {
        let answer = read("err UIKit did not dispatch the touch within 2s", handedOver: true)
        XCTAssertEqual(answer.delivery, .delivered)
        XCTAssertEqual(
            answer.note,
            "the app answered \"err UIKit did not dispatch the touch within 2s\" after the tap's last lift went to "
                + "UIKit's queue; counted as delivered")
    }

    func testNoAnswerAfterTheHandOverIsDelivered() {
        XCTAssertEqual(read(nil, handedOver: true).delivery, .delivered)
        XCTAssertEqual(read(nil, handedOver: true, peerClosed: true).delivery, .delivered)
        XCTAssertTrue(read(nil, handedOver: true, peerClosed: true).note?.hasPrefix("the app stopped") == true)
    }

    func testAnErrorBeforeTheHandOverFails() {
        XCTAssertEqual(
            read("err the window has no context id").delivery,
            .failed("the app answered the tap with \"err the window has no context id\""))
        XCTAssertEqual(read(nil, peerClosed: true).delivery, .failed("the app answered the tap with nothing"))
    }

    func testNothingWrittenToAStoppedAppGoesThroughXCUITest() {
        XCTAssertEqual(
            read(nil, requestSent: false, appRunning: false).delivery,
            .outOfReach("the app is not running in the foreground"))
        XCTAssertEqual(
            read(nil, requestSent: false, appRunning: true).delivery,
            .failed("the app answered the tap with nothing"))
    }
}
