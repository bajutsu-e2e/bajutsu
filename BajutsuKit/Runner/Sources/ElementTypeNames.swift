import XCTest

/// The trait token each `XCUIElement.ElementType` is reported as.
internal enum ElementTypeNames {
    private static let byType: [XCUIElement.ElementType: String] = [
        .button: "button",
        .staticText: "staticText",
        .cell: "cell",
        .tabBar: "tabBar",
        .navigationBar: "navigationBar",
        .toolbar: "toolbar",
        .image: "image",
        .textField: "textField",
        .secureTextField: "secureTextField",
        .searchField: "searchField",
        .textView: "textView",
        .switch: "switch",
        .link: "link",
        .slider: "slider",
        .table: "table",
        .collectionView: "collectionView",
        .scrollView: "scrollView",
        .alert: "alert",
        .sheet: "sheet",
        .pageIndicator: "pageIndicator",
        .segmentedControl: "segmentedControl",
        .picker: "picker",
        .pickerWheel: "pickerWheel",
        .keyboard: "keyboard",
        .other: "other",
    ]

    /// Map `XCUIElement.ElementType` to the backend-agnostic trait vocabulary's token.
    ///
    /// The token is lower-camel (`AXButton` -> `button`), so a `traits:` selector resolves identically across backends.
    internal static func token(for type: XCUIElement.ElementType) -> String {
        byType[type] ?? "other"
    }
}
