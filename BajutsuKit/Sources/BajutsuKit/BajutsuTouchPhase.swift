/// A touch phase, mirroring the `UITouch.Phase` cases the visualization reacts to.
public enum BajutsuTouchPhase {
    /// The contact has just touched down.
    case began
    /// The system cancelled the touch.
    case cancelled
    /// The contact lifted.
    case ended
    /// The contact moved.
    case moved
    /// The contact is down and has not moved.
    case stationary
}
