/// One tap route, chosen once at startup, that every runner tap goes through: `/tap` by point,
/// `/tap` by handle, and the `/scenario` executor.
public protocol TapSynthesizing: AnyObject {
    /// The mode this route serves.
    var mode: TapSynthesisMode { get }

    /// Taps *taps* times at (*x*, *y*), in the app window's points, each touch held *duration*
    /// seconds. Only a touch the route actually sent is marked in the synthesis ledger; one it
    /// refused or never sent is closed with an abort marker, so the host never judges it delivered.
    func tap(x pointX: Double, y pointY: Double, taps: Int, duration: Double) -> TapDelivery
}
