import Foundation

/// The shape of `tests/fixtures/be0459/collector_hmac_vectors.json`.
internal struct CollectorSigningVectors: Decodable {
    internal struct Request: Decodable {
        internal let token: String
        internal let method: String
        internal let path: String
        internal let nonce: String
        internal let body: String
        internal let signature: String
    }

    internal struct Answer: Decodable {
        internal let token: String
        internal let nonce: String
        internal let body: String
        internal let signature: String
        internal let status: Int
    }

    internal struct Path: Decodable {
        internal let target: String
        internal let path: String
    }

    internal let requests: [Request]
    internal let answers: [Answer]
    internal let paths: [Path]
}
