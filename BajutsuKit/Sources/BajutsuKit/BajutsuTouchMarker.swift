import Foundation

/// Tuning shared by the model and the renderer.
public enum BajutsuTouchMarker {
    /// Radius of the contact circle, in points.
    ///
    /// Deliberately small: the marker has to say where the touch landed without covering the control it
    /// landed on, and the frames it appears in are the app's own screenshots, which a reader is looking at
    /// for the app rather than for the marker.
    public static let radius: Double = 4
    /// A `.moved` this close to the previous trail point records nothing.
    ///
    /// UIKit delivers moves far more finely than a drawn route needs, so the filter bounds a trail's
    /// density without shortening the route it shows.
    internal static let minimumTrailSpacing: Double = 2
    /// Hard ceiling on one trail, past which the oldest point is dropped.
    ///
    /// No real gesture comes near it; the ceiling exists because the hook also runs under the crawl and a
    /// long session, where an unbounded trail would grow without limit.
    internal static let maximumTrailPoints: Int = 2_048
}
