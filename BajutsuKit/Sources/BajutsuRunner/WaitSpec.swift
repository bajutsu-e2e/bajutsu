/// One bundled wait.
internal struct WaitSpec: Equatable {
    internal enum Mode: String {
        case `for` = "for"
        case gone = "gone"
        case screenChanged = "screenChanged"
        case settled = "settled"
    }

    internal var mode: Mode
    internal var selector: SelectorSpec?
    internal var timeoutMs: Int
}
