import Foundation

extension APIHandler {
    internal func typeText(_ input: Operations.typeText.Input) async -> Operations.typeText.Output {
        let request: Components.Schemas.TypeRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let text: String = request.text
        let result: TapResult = await self.appActuation { self.provider.typeText(text) }
        return .ok(.init(body: .json(self.actuationReply(result))))
    }

    internal func deleteText(
        _ input: Operations.deleteText.Input
    ) async -> Operations.deleteText.Output {
        let request: Components.Schemas.DeleteTextRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let count: Int = request.count
        guard count > 0 else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "missing or non-positive count")))
            )
        }
        let result: TapResult = await self.appActuation { self.provider.deleteText(count: count) }
        return .ok(.init(body: .json(self.actuationReply(result))))
    }

    internal func pressKey(
        _ input: Operations.pressKey.Input
    ) async -> Operations.pressKey.Output {
        let request: Components.Schemas.PressKeyRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let key: String = request.key
        guard PressKeys.names.contains(key) else {
            return .badRequest(.init(body: .json(.init(status: .error, message: "missing or unknown key"))))
        }
        let count: Int = request.count
        guard count > 0 else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "missing or non-positive count")))
            )
        }
        let result: TapResult = await self.appActuation { self.provider.pressKey(key, count: count) }
        return .ok(.init(body: .json(self.actuationReply(result))))
    }

    /// Move a picker wheel to the row carrying `value` (BE-0356).
    ///
    /// Unlike the other actuations this
    /// can report `value-not-found`: the wheel resolved and moved, but never showed the value.
    internal func setPickerValue(
        _ input: Operations.setPickerValue.Input
    ) async -> Operations.setPickerValue.Output {
        let request: Components.Schemas.PickerValueRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let value: String = request.value
        return .ok(
            .init(
                body: .json(
                    await self.actOnHandle(self.store, request.handle, rearms: true) { snapshot in
                        self.provider.setPickerValue(backingElement: snapshot.backingElement, value: value)
                    }
                )
            )
        )
    }
}
