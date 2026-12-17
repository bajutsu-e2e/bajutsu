import Foundation

extension APIHandler {
    /// Simulate the device's location (BE-0475).
    ///
    /// An out-of-range coordinate is the caller's error,
    /// so it answers 400 rather than reaching `XCUIDevice`.
    internal func setLocation(
        _ input: Operations.setLocation.Input
    ) async -> Operations.setLocation.Output {
        let request: Components.Schemas.LocationRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let lat: Double = request.lat
        let lon: Double = request.lon
        guard (-Self.maxLatitude...Self.maxLatitude).contains(lat),
            (-Self.maxLongitude...Self.maxLongitude).contains(lon)
        else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "latitude or longitude out of range")))
            )
        }
        let result: LocationResult = await self.caught(LocationResult.failed) {
            self.provider.setLocation(lat: lat, lon: lon)
        }
        return .ok(.init(body: .json(self.locationReply(result))))
    }

    /// Stop simulating the device's location (BE-0475); the host's lease-start reset.
    internal func clearLocation(
        _: Operations.clearLocation.Input
    ) async -> Operations.clearLocation.Output {
        let result: LocationResult = await self.caught(LocationResult.failed, self.provider.clearLocation)
        return .ok(.init(body: .json(self.locationReply(result))))
    }

    /// Rotate the device (BE-0585).
    ///
    /// An unknown name never decodes, so it cannot reach `XCUIDevice`.
    internal func setOrientation(
        _ input: Operations.setOrientation.Input
    ) async -> Operations.setOrientation.Output {
        let request: Components.Schemas.OrientationRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        guard let orientation = DeviceOrientationName(rawValue: request.orientation.rawValue) else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "unknown orientation")))
            )
        }
        let result: OrientationResult = await self.caught(OrientationResult.failed("the rotation call raised")) {
            self.provider.setOrientation(orientation)
        }
        return .ok(.init(body: .json(self.orientationReply(result))))
    }

    /// Read the orientation and window size (BE-0585).
    internal func getOrientation(
        _: Operations.getOrientation.Input
    ) async -> Operations.getOrientation.Output {
        let result: OrientationResult = await self.caught(
            OrientationResult.failed("the rotation call raised"),
            self.provider.readOrientation
        )
        return .ok(.init(body: .json(self.orientationReply(result))))
    }

    /// Pose the hinge (BE-0582).
    ///
    /// An angle outside 0…180 is the caller's error, so it answers 400
    /// rather than reaching `XCUIDevice`.
    internal func setPosture(
        _ input: Operations.setPosture.Input
    ) async -> Operations.setPosture.Output {
        let request: Components.Schemas.PostureRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let angle: Double = request.angle
        guard (0...Self.maxHingeAngle).contains(angle) else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "angle out of range")))
            )
        }
        let result: PostureResult = await self.caught(PostureResult.failed("the hinge call raised")) {
            self.provider.setPosture(angle: angle)
        }
        return .ok(.init(body: .json(self.postureReply(result))))
    }

    /// Read the hinge angle (BE-0582).
    internal func getPosture(
        _: Operations.getPosture.Input
    ) async -> Operations.getPosture.Output {
        let result: PostureResult = await self.caught(
            PostureResult.failed("the hinge call raised"),
            self.provider.readPosture
        )
        return .ok(.init(body: .json(self.postureReply(result))))
    }

    /// Pose the hinge through the HID route (BE-0582 unit 4).
    ///
    /// The range check matches `setPosture`.
    internal func setPostureHID(
        _ input: Operations.setPostureHID.Input
    ) async -> Operations.setPostureHID.Output {
        let request: Components.Schemas.PostureRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let angle: Double = request.angle
        guard (0...Self.maxHingeAngle).contains(angle) else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "angle out of range")))
            )
        }
        let result: PostureResult = await self.caught(PostureResult.failed("the hinge call raised")) {
            self.provider.setPostureHID(angle: angle)
        }
        return .ok(.init(body: .json(self.postureReply(result))))
    }

    /// Read the hinge angle through the HID route's read-back (BE-0582 unit 4).
    internal func getPostureHID(
        _: Operations.getPostureHID.Input
    ) async -> Operations.getPostureHID.Output {
        let result: PostureResult = await self.caught(
            PostureResult.failed("the hinge call raised"),
            self.provider.readPostureHID
        )
        return .ok(.init(body: .json(self.postureReply(result))))
    }
}
