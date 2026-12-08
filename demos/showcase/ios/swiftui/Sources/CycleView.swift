import SwiftUI

// BE-0562: the repeating screens (SPEC §5.4), reached only under SHOWCASE_CYCLE=<kind>. Each holds
// one moving region and is driven from a timeline rather than an animation, so a device with
// animations disabled cannot freeze it.
struct CycleView: View {
    let kind: String

    var body: some View {
        VStack(spacing: 24) {
            Text("Cycle: \(kind)").accessibilityID("cycle.title")
            switch kind {
            case "blink": BlinkingBanner()
            case "pulse": PulsingButton()
            case "progress": FillingBar()
            default: FadingButton()
            }
            Spacer()
        }
        .padding(16)
    }
}

/// Whole steps of `length` seconds since `start`; rounded, so a tick delivered a hair early counts.
private func step(_ date: Date, since start: Date, length: Double) -> Int {
    max(0, Int((date.timeIntervalSince(start) / length).rounded()))
}

/// Switches on and off once a second without a fade, over about a tenth of the screen.
private struct BlinkingBanner: View {
    @State private var start = Date()

    var body: some View {
        TimelineView(.periodic(from: start, by: 0.5)) { context in
            let on = step(context.date, since: start, length: 0.5) % 2 == 0
            Text("Service notice")
                .frame(maxWidth: .infinity)
                .frame(height: 90)
                .background(on ? Color.orange : Color.clear)
                .accessibilityID("cycle.banner")
                .accessibilityStateValue(on ? "on" : "off")
        }
    }
}

/// Four fixed opacity levels, a quarter second each.
private struct PulsingButton: View {
    @State private var start = Date()
    private let levels: [Double] = [1.0, 0.75, 0.5, 0.25]

    var body: some View {
        TimelineView(.periodic(from: start, by: 0.25)) { context in
            let level = levels[step(context.date, since: start, length: 0.25) % levels.count]
            CycleButtonFace()
                .opacity(level)
        }
    }
}

/// Fades without steps, for measurement alone.
private struct FadingButton: View {
    @State private var start = Date()

    var body: some View {
        TimelineView(.animation) { context in
            let phase = context.date.timeIntervalSince(start).truncatingRemainder(dividingBy: 2)
            CycleButtonFace()
                .opacity(0.25 + 0.75 * abs(phase - 1))
        }
    }
}

private struct CycleButtonFace: View {
    var body: some View {
        Button {} label: {
            Text("Continue")
                .foregroundStyle(.white)
                .frame(width: 280, height: 90)
                .background(Color.blue)
        }
        .buttonStyle(.plain)
        .accessibilityID("cycle.button")
    }
}

/// Fills over eight seconds once started, then rests. Tall, so each capture of a filling bar differs
/// from the last by more than the quiet area, and mirrored in thousandths, so each tree read differs
/// too: neither wait's still-screen rule can close early.
private struct FillingBar: View {
    @State private var start: Date?
    private let seconds = 8.0

    var body: some View {
        VStack(spacing: 16) {
            Button("Start") { start = Date() }
                .accessibilityID("cycle.start")
            TimelineView(.periodic(from: .now, by: 0.02)) { context in
                let fraction = start.map { min(1, max(0, context.date.timeIntervalSince($0) / seconds)) } ?? 0
                GeometryReader { area in
                    Rectangle()
                        .fill(Color.green)
                        .frame(width: area.size.width * fraction)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(height: 240)
                .background(Color.gray.opacity(0.2))
                .accessibilityElement()
                .accessibilityLabel("Progress")
                .accessibilityID("cycle.progress")
                .accessibilityStateValue(String(Int(fraction * 1000)))
            }
        }
    }
}
