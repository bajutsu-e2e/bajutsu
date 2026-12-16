/// One bundled step of `POST /scenario` (BE-0408 stage 4), decoded out of the generated types so
/// the executor stays free of both XCTest and the generator.
internal enum ExecutorStep: Equatable {
    case assert(AssertSpec)
    case tap(selector: SelectorSpec, taps: Int, duration: Double)
    case type(text: String)
    case wait(WaitSpec)
}
