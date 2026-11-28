import Foundation
import Vision
import AppKit

var output: [[String: Any]] = []
for path in CommandLine.arguments.dropFirst() {
    autoreleasepool {
        do {
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.recognitionLanguages = ["it-IT", "en-US"]
            request.usesLanguageCorrection = false
            let handler = VNImageRequestHandler(url: URL(fileURLWithPath: path), options: [:])
            try handler.perform([request])
            let observations = request.results ?? []
            let candidates = observations.compactMap { $0.topCandidates(1).first }
            let text = candidates.map { $0.string }.joined(separator: "\n")
            let boxes=observations.map { observation -> [Double] in
                let b=observation.boundingBox
                return [Double(b.minX),Double(b.minY),Double(b.width),Double(b.height)]
            }
            let confidence = candidates.isEmpty ? 1.0 : candidates.reduce(0.0) { $0 + Double($1.confidence) } / Double(candidates.count)
            var hash: UInt64 = 0
            if let image = NSImage(contentsOfFile: path), let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) {
                var pixels = [UInt8](repeating: 0, count: 72)
                pixels.withUnsafeMutableBytes { buffer in
                    if let context = CGContext(data: buffer.baseAddress, width: 9, height: 8, bitsPerComponent: 8,
                                               bytesPerRow: 9, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: 0) {
                        context.draw(cg, in: CGRect(x: 0, y: 0, width: 9, height: 8))
                    }
                }
                for y in 0..<8 { for x in 0..<8 {
                    hash = (hash << 1) | (pixels[y*9+x] > pixels[y*9+x+1] ? 1 : 0)
                }}
            }
            output.append(["file": path, "text": text, "confidence": confidence, "hash": String(hash),"boxes":boxes])
        } catch {
            output.append(["file": path, "text": "", "confidence": 0, "hash": "0", "error": "Testo non leggibile"])
        }
    }
}
let data = try JSONSerialization.data(withJSONObject: output, options: [.sortedKeys])
print(String(data: data, encoding: .utf8)!)
