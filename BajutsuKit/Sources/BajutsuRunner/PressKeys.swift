import Foundation

/// The key names a `press` step may send (BE-0527), the scenario vocabulary verbatim.
///
/// Both transports
/// check a request against it, so a provider only ever sees a name it has a mapping for.
public enum PressKeys {
    /// Every accepted key name.
    public static let names: Set<String> = [
        "Enter", "Escape", "Tab", "Space", "Backspace", "Delete",
        "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown",
    ]
}
