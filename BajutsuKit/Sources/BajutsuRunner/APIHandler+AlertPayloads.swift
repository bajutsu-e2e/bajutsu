import Foundation

extension APIHandler {
    internal func alertSurface(_ payload: Components.Schemas.AlertSurface) -> AlertSurface {
        switch payload {
        case .native:
            return .native

        case .inTree:
            return .inTree
        }
    }

    internal func surfacePayload(_ surface: AlertSurface) -> Components.Schemas.AlertSurface {
        switch surface {
        case .native:
            return .native

        case .inTree:
            return .inTree
        }
    }

    internal func resolvePayload(
        _ status: SystemAlertResolution
    ) -> Components.Schemas.SystemAlertResolveReply.statusPayload {
        switch status {
        case .answered:
            return .answered

        case .changed:
            return .changed

        case .absent:
            return .absent

        case .unidentified:
            return .unidentified

        case .pending:
            return .pending
        }
    }

    internal func gaveUpPayload(_ record: GaveUpRecord) -> Components.Schemas.GaveUpRecord {
        .init(identify: record.identify, surface: self.surfacePayload(record.surface), tap: record.tap)
    }
}
