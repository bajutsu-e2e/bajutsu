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

    /// The window a touch's marks are drawn in: its scene's key window, and the touched window only
    /// when the scene has none.
    ///
    /// UIKit draws the edit menu in a window of its own above the app's,
    /// and on iOS 27 a layer added to that window stops the menu's Paste item from proving to the
    /// pasteboard that a person tapped it: a paste from another app then needs a consent the run
    /// never sees, and pastes nothing. Drawn in the key window, the mark of a menu tap sits under
    /// the menu and shows once the menu closes.
    ///
    /// The keyboard's marks stayed on its keys in a Simulator on iOS 26.5 and on iOS 27.3: its taps
    /// reached a window that is not the app's key window, and that window's scene reported no key
    /// window, so the touched window hosted them. UIKit does not promise this; if a later release
    /// gives the keyboard's scene a key window, its marks move under the keyboard. A window an app
    /// adds to its scene above the key window loses its marks the same way, the price of not
    /// naming UIKit's private menu window.
    internal static func hostWindow<Window: AnyObject>(touched: Window, sceneKey: Window?) -> Window {
        sceneKey ?? touched
    }

    /// Whether marks parented in `parent` must move to `host`, the host this event chose.
    internal static func needsReparenting<Layer: AnyObject>(parent: Layer?, host: Layer) -> Bool {
        parent !== host
    }
}
