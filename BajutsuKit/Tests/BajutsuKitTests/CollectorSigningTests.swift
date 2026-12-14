import Foundation
import XCTest

@testable import BajutsuKit

/// The app side of BE-0459's signed scheme: the canonical forms against the vectors the collector's
/// own tests read, and the credential's request and answer handling.
internal final class CollectorSigningTests: XCTestCase {
    /// The fixture file the Python suite reads too, found from this source file's own location.
    private func vectors() throws -> CollectorSigningVectors {
        let root: URL = .init(fileURLWithPath: #filePath)
            .deletingLastPathComponent()  // BajutsuKitTests
            .deletingLastPathComponent()  // Tests
            .deletingLastPathComponent()  // BajutsuKit
            .deletingLastPathComponent()  // the repository
        let url: URL = root.appendingPathComponent("tests/fixtures/be0459/collector_hmac_vectors.json")
        return try JSONDecoder().decode(CollectorSigningVectors.self, from: Data(contentsOf: url))
    }

    // --- the canonical forms ---

    internal func testRequestVectorsSignToTheSignatureTheCollectorPinned() throws {
        for vector in try self.vectors().requests {
            XCTAssertEqual(
                CollectorSigning.requestSignature(
                    token: vector.token,
                    method: vector.method,
                    path: vector.path,
                    nonce: vector.nonce,
                    body: Data(vector.body.utf8)
                ),
                vector.signature,
                "\(vector.method) \(vector.path)"
            )
        }
    }

    internal func testAnswerVectorsSignToTheSignatureTheCollectorPinned() throws {
        for vector in try self.vectors().answers {
            XCTAssertEqual(
                CollectorSigning.answerSignature(
                    token: vector.token,
                    nonce: vector.nonce,
                    status: vector.status,
                    body: Data(vector.body.utf8)
                ),
                vector.signature,
                "\(vector.status)"
            )
        }
    }

    internal func testTheCanonicalPathMatchesTheCollectorsForEveryVectorTarget() throws {
        for vector in try self.vectors().paths where !vector.target.isEmpty {
            let url: URL = try XCTUnwrap(URL(string: "http://192.0.2.7:6801\(vector.target)"))
            XCTAssertEqual(CollectorSigning.canonicalPath(url), vector.path, vector.target)
        }
        // The bare report URL a collector is offered as has no path at all.
        let bare: URL = try XCTUnwrap(URL(string: "http://192.0.2.7:6801"))
        XCTAssertEqual(CollectorSigning.canonicalPath(bare), "/")
    }

    internal func testNoncesAreFreshSixteenBytesUnpadded() {
        let nonces: Set<String> = Set((0..<64).map { _ in CollectorSigning.newNonce() })
        XCTAssertEqual(nonces.count, 64)
        XCTAssertTrue(nonces.allSatisfy { $0.count == 22 && !$0.contains("=") })
    }

    internal func testSignaturesMatchOnlyWhenEqual() {
        XCTAssertTrue(CollectorSigning.matches("abc", "abc"))
        XCTAssertFalse(CollectorSigning.matches("abc", "abd"))
        XCTAssertFalse(CollectorSigning.matches("abc", "abcd"))
    }

    // --- the announcement ---

    internal func testTheKitSignsOnlyWhenTheHostAnnouncesTheScheme() {
        XCTAssertEqual(CollectorCredential(token: "t", auth: "hmac")?.signs, true)
        XCTAssertEqual(CollectorCredential(token: "t", auth: nil)?.signs, false)
        XCTAssertEqual(CollectorCredential(token: "t", auth: "something-newer")?.signs, false)
        XCTAssertNil(CollectorCredential(token: nil, auth: "hmac"))
        XCTAssertNil(CollectorCredential(token: "", auth: "hmac"))
    }

    internal func testTheCredentialIsReadFromTheKeysTheHostInjects() {
        // The pool's own test pins the same two keys and the `hmac` value on the Python side.
        let signed: CollectorCredential? = CollectorCredential(
            environment: ["BAJUTSU_COLLECTOR_TOKEN": "t", "BAJUTSU_COLLECTOR_AUTH": "hmac"]
        )
        XCTAssertEqual(signed, CollectorCredential(token: "t", signs: true))
        XCTAssertEqual(
            CollectorCredential(environment: ["BAJUTSU_COLLECTOR_TOKEN": "t"]),
            .bearer("t")
        )
        XCTAssertNil(CollectorCredential(environment: ["BAJUTSU_COLLECTOR_AUTH": "hmac"]))
    }

    internal func testTheKitSendsTheBearerHeaderWhenTheSchemeIsNotAnnounced() throws {
        let credential: CollectorCredential = try XCTUnwrap(CollectorCredential(token: "run-token", auth: nil))
        var request: URLRequest = .init(url: try XCTUnwrap(URL(string: "http://127.0.0.1:6801/ping")))
        XCTAssertNil(credential.authorize(&request))
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer run-token")
    }

    internal func testASignedRequestCarriesNoTokenAndASignatureOverItsBody() throws {
        let credential: CollectorCredential = .init(token: "run-token", signs: true)
        var request: URLRequest = .init(url: try XCTUnwrap(URL(string: "http://192.0.2.7:6801")))
        request.httpMethod = "POST"
        request.httpBody = Data(#"{"url":"https://example.test"}"#.utf8)
        let nonce: String = try XCTUnwrap(credential.authorize(&request))
        let header: String = try XCTUnwrap(request.value(forHTTPHeaderField: "Authorization"))
        XCTAssertFalse(header.contains("run-token"))
        XCTAssertEqual(
            header,
            CollectorSigning.authorization(
                token: "run-token",
                method: "POST",
                path: "/",
                nonce: nonce,
                body: try XCTUnwrap(request.httpBody)
            )
        )
    }

    // --- the answers ---

    private func answer(_ status: Int, signature: String?) throws -> HTTPURLResponse {
        var headers: [String: String] = [:]
        if let signature { headers[CollectorSigning.answerHeader] = signature }
        let url: URL = try XCTUnwrap(URL(string: "http://192.0.2.7:6801/ping"))
        return try XCTUnwrap(
            HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers)
        )
    }

    internal func testTheProbeTakesASignedAnswerBoundToItsNonce() throws {
        let credential: CollectorCredential = .init(token: "run-token", signs: true)
        let signature: String = CollectorSigning.answerSignature(
            token: "run-token",
            nonce: "n1",
            status: 204,
            body: Data()
        )
        XCTAssertTrue(
            BajutsuNet.probeAnswered(
                try self.answer(204, signature: signature),
                body: nil,
                credential: credential,
                nonce: "n1"
            )
        )
        // The same answer replayed against a later probe's nonce.
        XCTAssertFalse(
            BajutsuNet.probeAnswered(
                try self.answer(204, signature: signature),
                body: nil,
                credential: credential,
                nonce: "n2"
            )
        )
    }

    internal func testTheProbeRejectsACandidateThatAnswersAnUnsigned204() throws {
        let credential: CollectorCredential = .init(token: "run-token", signs: true)
        XCTAssertFalse(
            BajutsuNet.probeAnswered(
                try self.answer(204, signature: nil),
                body: nil,
                credential: credential,
                nonce: "n1"
            )
        )
    }

    internal func testTheProbeTreatsA409AsNotAnswered() throws {
        let credential: CollectorCredential = .init(token: "run-token", signs: true)
        XCTAssertFalse(
            BajutsuNet.probeAnswered(
                try self.answer(409, signature: nil),
                body: nil,
                credential: credential,
                nonce: "n1"
            )
        )
    }

    internal func testASignedCredentialRejectsAnAnswerWhenTheNonceIsMissing() throws {
        let credential: CollectorCredential = .init(token: "run-token", signs: true)
        let signature: String = CollectorSigning.answerSignature(
            token: "run-token",
            nonce: "n1",
            status: 204,
            body: Data()
        )
        XCTAssertFalse(credential.accepts(try self.answer(204, signature: signature), body: nil, nonce: nil))
    }

    internal func testABearerProbeTakesAPlain204AsItAlwaysDid() throws {
        XCTAssertTrue(
            BajutsuNet.probeAnswered(
                try self.answer(204, signature: nil),
                body: nil,
                credential: .bearer("t"),
                nonce: nil
            )
        )
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}

extension CollectorCredential {
    /// The credential an older host yields: it announces no signed scheme.
    internal static func bearer(_ token: String) -> CollectorCredential {
        CollectorCredential(token: token, signs: false)
    }
}
