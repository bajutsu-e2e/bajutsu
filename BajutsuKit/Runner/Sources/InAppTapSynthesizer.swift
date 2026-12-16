import BajutsuRunner
import XCTest

/// A touch the app synthesizes in its own process, asked for over `InAppTapClient`.
///
/// The app delivers it only to a view it draws itself, in the window a real touch would reach, and
/// only while it is the active app. Anything else it answers as out of reach without delivering,
/// and the provider sends that tap through XCUITest (`XcuitestElementProvider.routeSynthesizer`). The touch
/// never passes the system's touch pipeline, so no drop can happen for the host to judge; its
/// ledger window spans the app's own reply.
internal final class InAppTapSynthesizer: TapSynthesizing {
    internal let mode: TapSynthesisMode = .inApp
    private let client: InAppTapClient

    internal init(client: InAppTapClient, app: @escaping () -> XCUIApplication) {
        self.client = client
        client.appRunning = { app().state == .runningForeground }
    }

    /// Throws: `TapSynthesisUnavailable` when the launched app never answers the channel.
    internal func awaitApp(within timeout: TimeInterval) throws {
        do {
            try self.client.awaitAnswer(within: timeout)
        } catch let failure as InAppTapClient.Unavailable {
            throw TapSynthesisUnavailable(mode: self.mode, reason: failure.description)
        }
    }

    internal func tap(x pointX: Double, y pointY: Double, taps: Int, duration: Double) -> TapDelivery {
        SynthesisLedger.shared.markDelivery {
            self.client.tap(x: pointX, y: pointY, taps: taps, duration: duration)
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
