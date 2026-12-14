import Foundation

/// The reply of `querySystemAlertButtons`, split into the tappable buttons and the titles of the
/// alerts they sit on.
internal struct SpringboardAlert {
    internal let buttons: [ElementSnapshot]
    internal let titles: [String]

    internal init(_ entries: [ElementSnapshot]) {
        buttons = entries.filter { $0.identifier != systemAlertTitleIdentifier }
        titles = entries.compactMap { $0.identifier == systemAlertTitleIdentifier ? $0.label : nil }
    }
}
