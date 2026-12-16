import Foundation

#if BAJUTSU_ENABLE_CONTROL_CHANNEL

    /// One command bajutsu asked this app to apply (BE-0365).
    internal struct BajutsuAppCommand {
        internal let id: String

        /// The capability exactly as bajutsu spelled it, deliberately not an enum case.
        ///
        /// An app built against an older BajutsuKit than the bajutsu driving it must be able to *report* a
        /// capability it does not know, and an enum would have dropped the command at decode time — leaving
        /// the acknowledgement wait to time out with nothing to say about why.
        internal let capability: String

        /// The whole command object, so each capability reads its own fields.
        ///
        /// The channel's payload is not one shape: a toggle carries `enabled`, and the mid-scenario stub
        /// table (unit 4) arrives as a sibling shape discriminated on `capability`, so decoding to a fixed
        /// struct here would have to be widened for every capability that follows.
        internal let payload: [String: Any]
    }

#endif
