#if !(DEBUG && canImport(UIKit))
    import Foundation

    /// The Release build's stand-in for the Debug-only in-app tap channel.
    public enum BajutsuInAppTap {
        /// Does nothing: the channel exists only in Debug builds.
        public static func startIfRequested(
            environment _: [String: String] = ProcessInfo.processInfo.environment
        ) {
            // Release builds never open the channel.
        }
    }
#endif
