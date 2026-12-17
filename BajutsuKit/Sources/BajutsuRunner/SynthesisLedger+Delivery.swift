// swift-format's `NoAccessLevelOnExtensionDeclaration` forbids the modifier this rule wants.
// swiftlint:disable:next extension_access_modifier
extension SynthesisLedger {
    /// Runs *send* in one actuation window, closing it as aborted unless *send* delivered.
    public func markDelivery(_ send: () -> TapDelivery) -> TapDelivery {
        do {
            return try self.mark {
                let delivery: TapDelivery = send()
                guard delivery == .delivered else {
                    throw TapNotSent(delivery)
                }
                return delivery
            }
            .value
        } catch let notSent as TapNotSent {
            return notSent.delivery
        } catch {
            return .failed("\(error)")
        }
    }
}
