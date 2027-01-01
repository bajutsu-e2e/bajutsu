import Foundation

// The whole channel is compiled out unless this condition selects it, and that is the point rather
// than a convenience: without it a release binary that still calls `startIfEnabled()` would let a
// launch environment variable turn on remote control of the app's own behaviour. Every other
// BajutsuKit feature is guarded by its launch-env key alone; this one is guarded twice, so the
// launch env is never the only thing standing between a shipped app and an inbound command
// (BE-0365 unit 2). Build with `-Xswiftc -DBAJUTSU_ENABLE_CONTROL_CHANNEL` to select it.
#if BAJUTSU_ENABLE_CONTROL_CHANNEL

    /// The app-side half of bajutsu's in-app control channel (BE-0365).
    ///
    /// Everything else BajutsuKit does is outbound: the app reports what happened and bajutsu listens.
    /// This is the one direction that runs the other way, so that a capability bajutsu put inside the
    /// app can change *within* a scenario rather than only at launch. It opens no socket. The app polls
    /// the collector it already reports to over the authenticated `GET /commands` the collector serves,
    /// applies what it drains, and reports the result on `/commands/ack` — so the channel needs no new
    /// server, no new port, and no authentication scheme beyond the per-run token bajutsu already
    /// injected.
    ///
    /// **What it may carry.** Commands address bajutsu's own in-app instrumentation — the touch
    /// visualization, the stub table — and never the application's own state. A command that seeded app
    /// data or drove navigation would move per-app knowledge into the tool, which prime directive 3
    /// keeps out. Nothing here influences whether a step passes, and no assertion reads from it.
    ///
    /// **Test/debug only**, and gated twice: compiled out unless `BAJUTSU_ENABLE_CONTROL_CHANNEL`
    /// selects it, and inert when compiled in unless `BAJUTSU_CONTROL_CHANNEL` is `1` on the launch
    /// environment.
    internal enum BajutsuControlChannel {
        /// The two endpoints and the credential that reaches them — resolved once at start, then
        /// carried through the poll round as a value so no shared mutable state is read off `queue`.
        internal struct Endpoint {
            internal let commands: URL
            internal let acknowledge: URL
            internal let credential: CollectorCredential
        }

        /// The launch environment variable that turns the channel on, once it is compiled in.
        ///
        /// Off on any other value and on its absence, so an app that never sees it behaves as it does
        /// today.
        internal static let activationKey: String = "BAJUTSU_CONTROL_CHANNEL"

        /// The wire spelling of `InAppCapability.TOUCH_VISUALIZATION` in
        /// `bajutsu/common/evidence/network/in_app_capability.py`.
        ///
        /// The two sides share no generated schema, so this string is the contract; changing one without
        /// the other makes every command land in `apply`'s unsupported branch.
        internal static let touchVisualizationCapability: String = "touch_visualization"

        /// The wire spelling of `InAppCapability.STUB_TABLE`, under the same contract as the one above.
        internal static let stubTableCapability: String = "stub_table"

        /// How long the app waits between drains.
        ///
        /// Polling buys the absence of a listener at the price of latency: a command takes effect no
        /// sooner than the next poll, and bajutsu pays that once per command, serialized behind its
        /// acknowledgement wait. Short enough that the wait is not dominated by it, long enough that an
        /// idle channel is not a busy loop inside the app whose timing a test is measuring.
        internal static let pollInterval: TimeInterval = 0.15

        private static let unauthorizedStatus: Int = 401
        private static let notFoundStatus: Int = 404
        private static let successStatus: Int = 200

        /// Serial, and every mutation below happens on it.
        ///
        /// The poll round hops between this queue, a `URLSession` completion, and the main thread, so
        /// confining the state to one queue is what keeps that from being a race.
        private static let queue = DispatchQueue(label: "com.bajutsu.control-channel")
        private static var endpoint: Endpoint?
        /// Bumped by every start and every stop, and carried through a poll round so a round started
        /// before a `stop()` cannot schedule the next one after a later `start` — which would leave two
        /// loops draining the same queue, one of them against the endpoint the stopped run resolved.
        private static var currentGeneration: Int = 0

        /// Whether a poll loop is live.
        ///
        /// Read through `queue`, so a caller that has just started or stopped the channel sees the settled
        /// answer rather than a half-applied one.
        internal static var isRunning: Bool { queue.sync { endpoint != nil } }

        /// The endpoints a collector root serves, split out so the paths are checkable without a run.
        internal static func endpoints(collector: URL, credential: CollectorCredential) -> Endpoint {
            let commands: URL = collector.appendingPathComponent("commands")
            return Endpoint(
                commands: commands,
                acknowledge: commands.appendingPathComponent("ack"),
                credential: credential
            )
        }

        /// Start polling when the launch env asks for the channel and a collector is there to poll.
        ///
        /// The collector is passed in rather than read back off `BajutsuNet` so the dependency is one
        /// direction only: this type never reaches into the observation half it is unrelated to.
        ///
        /// Args are the app's launch environment, the collector root `BajutsuNet` resolved, and the
        /// per-run credential; a nil collector or credential leaves the channel inert, because a command
        /// nobody can acknowledge is worse than no channel at all.
        internal static func startIfEnabled(
            environment: [String: String],
            collector: URL?,
            credential: CollectorCredential?
        ) {
            guard environment[activationKey] == "1" else {
                return
            }
            guard let collector, let credential else {
                return
            }
            let resolved: Endpoint = endpoints(collector: collector, credential: credential)
            queue.async {
                // Idempotent, like every other startIfEnabled.
                guard endpoint == nil else {
                    return
                }
                endpoint = resolved
                currentGeneration += 1
                poll(resolved, generation: currentGeneration)
            }
        }

        /// Stop polling.
        ///
        /// Idempotent, and synchronous so a caller can rely on no further drain landing.
        internal static func stop() {
            queue.sync {
                endpoint = nil
                currentGeneration += 1
            }
        }

        /// Whether a drain answered with something no later poll could recover from.
        ///
        /// A rejected token and a path the collector does not serve are both misconfiguration, not
        /// weather: retrying either cannot turn it into a working channel, and unit 1 answers 404 on an
        /// unknown `GET` precisely so a version-skewed poll is legible rather than a silent hang.
        /// Everything else — a transport error, a 5xx — keeps polling, since a collector can be busy.
        /// So does a 409 (BE-0459): a copy of this poll reached the collector first, which says nothing
        /// about the next one, and ending the channel on it would let one forwarded poll silence every
        /// later scenario.
        internal static func isTerminal(status: Int?) -> Bool {
            status == unauthorizedStatus || status == notFoundStatus
        }

        // --- the poll round ---

        private static func poll(_ channel: Endpoint, generation: Int) {
            var request = URLRequest(url: channel.commands)
            request.httpMethod = "GET"
            // The channel's only `GET`, and the report session carries a cache. Unit 1's 200 sends no
            // cache directive and no validator, so the policy is pinned here rather than left to
            // CFNetwork's heuristics: a cached empty drain is a channel that silently never delivers,
            // which the acknowledgement wait can report only as a blind timeout.
            request.cachePolicy = .reloadIgnoringLocalCacheData
            let nonce: String? = channel.credential.authorize(&request)
            let drain: URLSessionDataTask = BajutsuNet.reportSession.dataTask(with: request) { data, response, _ in
                let http: HTTPURLResponse? = response as? HTTPURLResponse
                // Every step below runs on `queue`, applying included: a drain still in flight when
                // `stop()` lands must not reach the app or acknowledge against the stopped run's
                // endpoint, which is what `stop()` promises its caller.
                queue.async {
                    finishRound(data: data, response: http, nonce: nonce, channel: channel, generation: generation)
                }
            }
            drain.resume()
        }

        /// Act on one drain's answer.
        ///
        /// Call on `queue`.
        private static func finishRound(
            data: Data?,
            response http: HTTPURLResponse?,
            nonce: String?,
            channel: Endpoint,
            generation: Int
        ) {
            // The next round is scheduled from this round's completion rather than by a
            // repeating timer, so a slow or unreachable collector cannot stack polls on top of
            // each other.
            guard generation == currentGeneration else {
                return
            }
            // Ending the loop here rather than hammering an answer that will never change: an
            // unrecoverable drain would otherwise leave a 150 ms timer running inside the app
            // under test for the rest of the process's life, which is the perturbation the
            // channel is supposed to avoid. bajutsu still learns of it, through the
            // acknowledgement wait's own loud timeout (unit 3).
            guard !isTerminal(status: http?.statusCode) else {
                endpoint = nil
                currentGeneration += 1
                return
            }
            queue.asyncAfter(deadline: .now() + pollInterval) {
                guard generation == currentGeneration else {
                    return
                }
                poll(channel, generation: generation)
            }
            guard let data, http?.statusCode == successStatus else {
                return
            }
            // Before anything is decoded: an answer rewritten on the route must apply nothing.
            // bajutsu's acknowledgement wait then times out naming the command (BE-0459).
            guard channel.credential.accepts(http, body: data, nonce: nonce) else {
                NSLog("BajutsuKit: discarded a /commands answer whose signature did not verify")
                return
            }
            let drained: [BajutsuAppCommand] = commands(from: data)
            // An empty drain is the overwhelmingly common case, and it stops here: an idle
            // channel never schedules main-thread work, so it cannot perturb the app's own
            // timing — the very thing the test around it is measuring.
            guard !drained.isEmpty else {
                return
            }
            DispatchQueue.main.async {
                for command in drained {
                    acknowledge(command, apply(command), to: channel)
                }
            }
        }

        /// The commands in one drained response, in the order bajutsu queued them.
        ///
        /// A response that is not a JSON array, and an element that is not an object carrying a
        /// non-empty string `id`, yield nothing: an id is the only thing that ties a command to the
        /// wait expecting it, so a command without one cannot be acknowledged and reporting it would
        /// mean inventing the id to report it under. Everything else survives decoding on purpose and
        /// is refused by `apply` instead, where the refusal reaches bajutsu with its reason.
        internal static func commands(from data: Data) -> [BajutsuAppCommand] {
            let parsed: Any? = try? JSONSerialization.jsonObject(with: data)
            guard let items = parsed as? [Any] else {
                return []
            }
            return items.compactMap { item in
                guard let object = item as? [String: Any],
                    let id = object["id"] as? String, !id.isEmpty
                else {
                    return nil
                }
                return BajutsuAppCommand(
                    id: id,
                    capability: object["capability"] as? String ?? "",
                    payload: object
                )
            }
        }

        /// Apply one command, on the main thread — the same thread the instrumentation it addresses
        /// already runs on.
        internal static func apply(_ command: BajutsuAppCommand) -> BajutsuCommandOutcome {
            switch command.capability {
            case touchVisualizationCapability:
                guard let enabled = command.payload["enabled"] as? Bool else {
                    return .refused("\(touchVisualizationCapability) command carries no boolean 'enabled'")
                }
                BajutsuTouch.setMarkersVisible(enabled)
                return .accepted

            case stubTableCapability:
                // The whole table or nothing: a payload whose `mocks` is not an array of objects is
                // refused rather than applied in part, so bajutsu never proceeds on a table the app
                // only half installed.
                guard let mocks = command.payload["mocks"] as? [[String: Any]] else {
                    return .refused("\(stubTableCapability) command carries no 'mocks' array of objects")
                }
                if let problem = BajutsuMocks.problem(in: mocks) {
                    return .refused("\(stubTableCapability) \(problem)")
                }
                BajutsuMocks.shared.replace(with: mocks)
                return .accepted

            case "":
                return .refused("command names no capability")

            default:
                // Version skew, not corruption: a newer bajutsu naming a capability this build predates.
                // Refusing it by name is what turns that into a legible failure on the bajutsu side.
                return .refused("unsupported capability '\(command.capability)'")
            }
        }

        /// The acknowledgement body for one applied-or-refused command, shaped for the collector's
        /// `AppCommandReport` (`id`, `applied`, `reason`).
        internal static func report(
            for command: BajutsuAppCommand,
            outcome: BajutsuCommandOutcome
        ) -> [String: Any] {
            ["id": command.id, "applied": outcome.applied, "reason": outcome.reason]
        }

        private static func acknowledge(
            _ command: BajutsuAppCommand,
            _ outcome: BajutsuCommandOutcome,
            to channel: Endpoint
        ) {
            // The report goes out on the session the exchange and transition reports already use, so
            // the channel adds no second way for the app to reach the collector.
            BajutsuNet.postJSON(
                report(for: command, outcome: outcome),
                to: channel.acknowledge,
                credential: channel.credential,
                session: BajutsuNet.reportSession
            )
        }
    }

#endif
