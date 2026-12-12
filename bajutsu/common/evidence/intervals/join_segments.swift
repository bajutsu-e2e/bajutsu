// Joins screen-recording segments into one mp4, keeping each at its own place on the timeline, so a
// report's step offsets still land after the recording moved to another display (BE-0582).
//
// usage: swift join_segments.swift <output.mp4> (<segment.mp4> <start-seconds> <duration-seconds>)+
//
// Frames are decoded and written one by one, and the session is ended at the stated instant. An
// export session would instead drop the still tail of a recording, whose last frame holds no
// further sample.
import AVFoundation
import CoreImage
import Foundation

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

struct Segment {
    let asset: AVURLAsset
    let track: AVAssetTrack
    let start: Double
    let duration: Double
}

let arguments = Array(CommandLine.arguments.dropFirst())
guard arguments.count >= 4, arguments.count % 3 == 1 else {
    fail("usage: join_segments.swift <output.mp4> (<segment.mp4> <start> <duration>)+")
}
let segments = stride(from: 1, to: arguments.count, by: 3).map { index -> Segment in
    let asset = AVURLAsset(url: URL(fileURLWithPath: arguments[index]))
    guard let track = asset.tracks(withMediaType: .video).first,
        let start = Double(arguments[index + 1]),
        let duration = Double(arguments[index + 2])
    else { fail("could not read \(arguments[index])") }
    return Segment(asset: asset, track: track, start: start, duration: duration)
}

// One canvas for displays of different sizes: the largest segment, with the others scaled to fit.
let canvas = segments.map(\.track.naturalSize).max { $0.width * $0.height < $1.width * $1.height }!
let output = URL(fileURLWithPath: arguments[0])
try? FileManager.default.removeItem(at: output)
guard let writer = try? AVAssetWriter(outputURL: output, fileType: .mp4) else {
    fail("could not create a writer")
}
let input = AVAssetWriterInput(
    mediaType: .video,
    outputSettings: [
        AVVideoCodecKey: AVVideoCodecType.h264,
        AVVideoWidthKey: Int(canvas.width),
        AVVideoHeightKey: Int(canvas.height),
    ])
input.expectsMediaDataInRealTime = false
let adaptor = AVAssetWriterInputPixelBufferAdaptor(
    assetWriterInput: input,
    sourcePixelBufferAttributes: [
        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
        kCVPixelBufferWidthKey as String: Int(canvas.width),
        kCVPixelBufferHeightKey as String: Int(canvas.height),
    ])
writer.add(input)
guard writer.startWriting() else { fail("could not start writing: \(String(describing: writer.error))") }
writer.startSession(atSourceTime: .zero)

let context = CIContext()
let black = CIImage(color: .black).cropped(to: CGRect(origin: .zero, size: canvas))
var written = -1.0
var held: CVPixelBuffer?

func append(_ buffer: CVPixelBuffer, at seconds: Double) {
    while !input.isReadyForMoreMediaData {
        if writer.status != .writing { fail("writing failed: \(String(describing: writer.error))") }
        Thread.sleep(forTimeInterval: 0.005)
    }
    // Strictly increasing, or the writer rejects the frame: an offset measured a few frames short
    // must not step back over footage already written.
    written = max(seconds, written + 1.0 / 600)
    if !adaptor.append(buffer, withPresentationTime: CMTime(seconds: written, preferredTimescale: 600)) {
        fail("could not append a frame: \(String(describing: writer.error))")
    }
    held = buffer
}

func fitted(_ source: CVPixelBuffer) -> CVPixelBuffer {
    var image = CIImage(cvPixelBuffer: source)
    let scale = min(canvas.width / image.extent.width, canvas.height / image.extent.height)
    image = image.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
    image = image.transformed(
        by: CGAffineTransform(
            translationX: (canvas.width - image.extent.width) / 2,
            y: (canvas.height - image.extent.height) / 2))
    var target: CVPixelBuffer?
    guard let pool = adaptor.pixelBufferPool,
        CVPixelBufferPoolCreatePixelBuffer(nil, pool, &target) == kCVReturnSuccess,
        let buffer = target
    else { fail("could not allocate a frame") }
    context.render(image.composited(over: black), to: buffer)
    return buffer
}

for segment in segments {
    guard let reader = try? AVAssetReader(asset: segment.asset) else { fail("could not read a segment") }
    let frames = AVAssetReaderTrackOutput(
        track: segment.track,
        outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
    reader.add(frames)
    guard reader.startReading() else { fail("could not decode: \(String(describing: reader.error))") }
    var first = true
    while let sample = frames.copyNextSampleBuffer() {
        // The reader also yields empty marker buffers, which hold no image.
        guard let image = CMSampleBufferGetImageBuffer(sample) else { continue }
        let at = segment.start + CMSampleBufferGetPresentationTimeStamp(sample).seconds
        // A segment whose first frame comes late still starts on its own instant, not on the
        // previous display's last frame.
        append(fitted(image), at: first ? segment.start : at)
        first = false
    }
}

guard let last = held else { fail("no segment held a frame") }
let end = segments.map { $0.start + $0.duration }.max()!
// The last frame once more just short of the end, so players that stop at the last sample agree.
if end - 1.0 / 30 > written { append(last, at: end - 1.0 / 30) }
input.markAsFinished()
writer.endSession(atSourceTime: CMTime(seconds: end, preferredTimescale: 600))
let done = DispatchSemaphore(value: 0)
writer.finishWriting { done.signal() }
done.wait()
guard writer.status == .completed else { fail("writing failed: \(String(describing: writer.error))") }
