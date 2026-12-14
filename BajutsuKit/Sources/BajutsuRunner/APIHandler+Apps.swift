import Foundation
import ObjCExceptionCatcher

extension APIHandler {
    internal func queryAppState(
        _: Operations.queryAppState.Input
    ) async -> Operations.queryAppState.Output {
        // `.unknown` as the fallback, not `.notRunning`: a handler that raised tells us nothing about
        // the app, and answering "it crashed" on that would be the exact misdiagnosis this route
        // exists to remove (BE-0424).
        let state: AppRunState = await self.caught(AppRunState.unknown) { self.provider.appState() }
        return .ok(.init(body: .json(.init(status: .ok, state: self.appStatePayload(state)))))
    }

    /// Activate a named app and make it the target of every following route until a matching
    /// `/app/leave`.
    internal func enterApp(
        _ input: Operations.enterApp.Input
    ) async -> Operations.enterApp.Output {
        let request: Components.Schemas.AppRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let bundleId: String = request.bundleId
        let result: AppActivationResult = await self.caught(AppActivationResult.notForeground) {
            self.provider.enterApp(bundleId: bundleId)
        }
        return .ok(.init(body: .json(self.appActivationReply(result))))
    }

    /// Leave the most recently entered app and re-activate the one beneath it.
    internal func leaveApp(
        _: Operations.leaveApp.Input
    ) async -> Operations.leaveApp.Output {
        let result: AppActivationResult = await self.caught(AppActivationResult.notForeground, self.provider.leaveApp)
        return .ok(.init(body: .json(self.appActivationReply(result))))
    }

    /// Hand a URL to the operating system for the app every other route addresses (BE-0487).
    ///
    /// Not routed through `caught`, whose fallback drops the raised message: here that message is
    /// the step's failure reason, so a raise becomes `not-opened` carrying it.
    internal func openUrl(
        _ input: Operations.openUrl.Input
    ) async -> Operations.openUrl.Output {
        let request: Components.Schemas.OpenUrlRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let url: String = request.url
        let result: AppOpenResult = await self.serialized {
            var result = AppOpenResult.notOpened("open(_:) did not return")
            do {
                try ObjCExceptionCatcher.catchException { result = self.provider.openUrl(url) }
            } catch {
                return .notOpened(error.localizedDescription)
            }
            return result
        }
        let reply: Components.Schemas.ActuationReply
        switch result {
        case .ok:
            reply = .init(status: .ok)

        case .notOpened(let reason):
            reply = .init(status: .not_hyphen_opened, reason: reason)

        case .notForeground:
            reply = .init(status: .not_hyphen_foreground)

        case .unsupported:
            reply = .init(status: .unsupported)
        }
        return .ok(.init(body: .json(reply)))
    }

    /// Make a named app the base every following route addresses, without activating it (BE-0447).
    internal func targetApp(
        _ input: Operations.targetApp.Input
    ) async -> Operations.targetApp.Output {
        let request: Components.Schemas.AppRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let bundleId: String = request.bundleId
        let result: AppActivationResult = await self.caught(AppActivationResult.notForeground) {
            self.provider.targetApp(bundleId: bundleId)
            return AppActivationResult.ok
        }
        return .ok(.init(body: .json(self.appActivationReply(result))))
    }

    internal func appStatePayload(
        _ state: AppRunState
    ) -> Components.Schemas.AppStateReply.statePayload {
        switch state {
        case .notRunning:
            return .notRunning

        case .runningBackgroundSuspended:
            return .runningBackgroundSuspended

        case .runningBackground:
            return .runningBackground

        case .runningForeground:
            return .runningForeground

        case .unknown:
            return .unknown
        }
    }
}
