/// A snapshot that answers its own hit point; `own` stands for `el.snapshot()`.
internal struct AimSnapshot: Equatable {
    internal let name: String
    internal let hit: (x: Double, y: Double)?

    internal static func == (lhs: Self, rhs: Self) -> Bool { lhs.name == rhs.name }
}
