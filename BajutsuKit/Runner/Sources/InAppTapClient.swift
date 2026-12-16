import BajutsuRunner
import Foundation

/// The runner's end of the loopback line channel `BajutsuInAppTap` serves inside a Debug build of
/// the app under test (BE-0409's `inApp` mode): the runner asks the app to deliver a tap itself
/// rather than synthesizing one through the test daemon.
///
/// The port and the token come from the app's own launch environment, which the host fills for this
/// mode on every launch it makes, so the two sides never need configuring apart. One request line,
/// one reply line, over one connection that opens with the token.
internal final class InAppTapClient {
    internal struct Unavailable: Error, CustomStringConvertible {
        internal let description: String
    }

    internal static let portKey: String = "BAJUTSU_IN_APP_TAP_PORT"
    internal static let tokenKey: String = "BAJUTSU_IN_APP_TAP_TOKEN"
    /// The line protocol's version, which `ping` answers with; `BajutsuInAppTap.protocolVersion`.
    internal static let protocolVersion: Int = 2
    /// How long the app has to answer, past any hold the request itself asks for.
    ///
    /// An app whose main
    /// thread never comes back would otherwise hold the runner's main thread for good.
    internal static let replyTimeout: TimeInterval = 10
    /// The pause between tries of a bounded condition wait on the app opening the channel.
    internal static let retryPause: TimeInterval = 0.05

    internal let port: UInt16
    internal let token: String
    internal var descriptor: Int32 = -1

    /// Whether the app the channel lives in is running in the foreground.
    ///
    /// While it is not, a lost
    /// connection is not waited for. Set by the synthesizer, which holds the app.
    internal var appRunning: () -> Bool = { true }

    /// Whether the last request reached a connection at all, so a failure before it is told apart
    /// from one after the app may have acted on it.
    private var lastRequestSent: Bool = false

    /// Whether the app's end of the connection closed during the last request.
    private var lastPeerClosed: Bool = false

    /// Whether the app said `sent` for the last request: every press was in UIKit's queue and the
    /// last lift was going there.
    private var lastHandedOver: Bool = false

    /// Reads the port and token from the app's launch environment.
    ///
    /// Throws: `Unavailable` when either is missing, which is a run that did not launch the app
    /// for this mode (an attach, or a host predating it).
    internal init(launchEnvironment: [String: String]) throws {
        guard let raw = launchEnvironment[Self.portKey], let parsedPort = UInt16(raw),
            let parsedToken = launchEnvironment[Self.tokenKey], !parsedToken.isEmpty
        else {
            throw Unavailable(
                description:
                    "inApp needs the app launched with \(Self.portKey) and \(Self.tokenKey), which bajutsu sets for "
                    + "tapSynthesis: inApp; this launch lacked one or both"
            )
        }
        self.port = parsedPort
        self.token = parsedToken
    }

    /// Waits, a bounded number of tries, for the app to answer the channel.
    ///
    /// Throws: `Unavailable` when it never does: an app built without BajutsuKit's channel, built
    /// for Release, or not calling `BajutsuInAppTap.startIfRequested()`.
    internal func awaitAnswer(within timeout: TimeInterval) throws {
        let deadline: Date = .init(timeIntervalSinceNow: timeout)
        repeat {
            if self.descriptor < 0 { self.descriptor = self.connectWaiting(until: deadline) }
            if self.descriptor >= 0, let reply = self.request("ping") {
                if reply == "ok \(Self.protocolVersion)" {
                    return
                }
                // An app built against another BajutsuKit answers, but in another dialect; waiting
                // longer would not change it.
                throw Unavailable(
                    description:
                        "the app's in-app tap channel answered ping with \"\(reply)\", "
                        + "not \"ok \(Self.protocolVersion)\": "
                        + "rebuild the app against the BajutsuKit this runner was built from"
                )
            }
            // The app opens the channel while it launches; a short pause between tries is a bounded
            // condition wait on that, not a guess at how long it takes.
            Thread.sleep(forTimeInterval: Self.retryPause)
        } while Date() < deadline
        throw Unavailable(
            description:
                "the app did not answer the in-app tap channel on 127.0.0.1:\(self.port) within \(Int(timeout))s; "
                + "inApp needs a Debug build of the app that links BajutsuKit and calls "
                + "BajutsuInAppTap.startIfRequested(), "
                + "and the port free on the device (the app logs a failed listen)"
        )
    }

    /// Asks the app to tap (*pointX*, *pointY*), interface points, *taps* times, each touch held
    /// *duration* seconds.
    ///
    /// `delivered` once the app has handed the tap's last lift to UIKit's queue, by the rule
    /// `InAppTapAnswer` states; `outOfReach` when the app declined before sending anything, because
    /// the point is not on a view it draws or it is not the active app.
    internal func tap(x pointX: Double, y pointY: Double, taps: Int, duration: Double) -> TapDelivery {
        let reply: String? = self.request(
            String(format: "tap %.2f %.2f %d %.3f", pointX, pointY, max(taps, 1), max(duration, 0)),
            holding: Double(max(taps, 1)) * (max(duration, 0) + TapTiming.multiTapGap)
        )
        // A touch that stopped the app is not waited on here: XCUITest may still see the app running
        // while its crash report is written, and the next step meets the stopped app.
        let answer: InAppTapAnswer = .read(
            reply: reply,
            requestSent: self.lastRequestSent,
            handedOver: self.lastHandedOver,
            peerClosed: self.lastPeerClosed,
            appRunning: self.appRunning
        )
        if let note = answer.note { self.log(note) }
        return answer.delivery
    }

    /// Sends *line* and returns the app's reply, or nil.
    ///
    /// A connection the app's old process left behind (a relaunch, a crash) is found closed before
    /// anything is written on it, and replaced by a new one, waited for while the app is running:
    /// a relaunched app opens the channel from its entry point. A request is never sent twice: once
    /// written, a connection that closes or a reply that does not come in time is the answer.
    private func request(_ line: String, holding hold: TimeInterval = 0) -> String? {
        self.lastRequestSent = false
        self.lastHandedOver = false
        self.lastPeerClosed = false
        if self.descriptor >= 0, Self.peerClosed(self.descriptor) {
            close(self.descriptor)
            self.descriptor = -1
        }
        if self.descriptor < 0 {
            self.descriptor = self.connectWaiting(until: Date().addingTimeInterval(Self.replyTimeout))
        }
        guard self.descriptor >= 0 else {
            return nil
        }
        Self.setReplyTimeout(self.descriptor, Self.replyTimeout + hold)
        self.lastRequestSent = true
        switch Self.exchange(self.descriptor, line, handedOver: &self.lastHandedOver) {
        case .reply(let reply):
            return reply

        case .closed:
            self.lastPeerClosed = true
            self.log("the app closed the channel before answering \"\(line)\"")

        case .timedOut:
            self.log("the app did not answer \"\(line)\" within \(Int(Self.replyTimeout + hold))s")
        }
        close(self.descriptor)
        self.descriptor = -1
        return nil
    }

    private func log(_ message: String) {
        FileHandle.standardError.write(Data("bajutsu runner: inApp: \(message)\n".utf8))
    }

    deinit {
        if self.descriptor >= 0 { close(self.descriptor) }
    }
}
