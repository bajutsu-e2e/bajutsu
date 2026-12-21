import Foundation
import XCTest

@testable import BajutsuKit

/// A host app may call `startIfEnabled()` from more than one launch hook, and exchanging the
/// `protocolClasses` getter a second time would restore the original.
internal final class BajutsuURLProtocolInstallTests: XCTestCase {
    internal func testInstallingTwiceKeepsCustomSessionsIntercepted() throws {
        // The flag is sticky, so an earlier install elsewhere would let this pass without the guard.
        XCTAssertFalse(BajutsuURLProtocol.installed, "another test installed the swizzle first")
        BajutsuURLProtocol.installIntoDefaultConfigurations()
        BajutsuURLProtocol.installIntoDefaultConfigurations()
        let classes: [AnyClass] = try XCTUnwrap(URLSessionConfiguration.ephemeral.protocolClasses)
        XCTAssertTrue(classes.contains { $0 == BajutsuURLProtocol.self })
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
