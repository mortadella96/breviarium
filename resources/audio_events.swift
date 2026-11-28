import CoreMedia
import Foundation
import SoundAnalysis

final class Observer: NSObject, SNResultsObserving {
    var windows: [[String: Double]] = []
    var failure: Error?

    func request(_ request: SNRequest, didProduce result: SNResult) {
        guard let result = result as? SNClassificationResult else { return }
        let scores = Dictionary(uniqueKeysWithValues: result.classifications.map {
            ($0.identifier, $0.confidence)
        })
        windows.append([
            "start": result.timeRange.start.seconds,
            "end": CMTimeRangeGetEnd(result.timeRange).seconds,
            "speech": ["speech", "conversation", "narration_monologue"]
                .compactMap { scores[$0] }.max() ?? 0,
            "singing": ["singing", "choir", "rapping", "yodeling"]
                .compactMap { scores[$0] }.max() ?? 0,
            "music": scores["music"] ?? 0
        ])
    }

    func request(_ request: SNRequest, didFailWithError error: Error) {
        failure = error
    }
}

guard CommandLine.arguments.count == 2 else { exit(2) }
let file = URL(fileURLWithPath: CommandLine.arguments[1])
let analyzer = try SNAudioFileAnalyzer(url: file)
let request = try SNClassifySoundRequest(classifierIdentifier: .version1)
request.windowDuration = CMTime(seconds: 1.5, preferredTimescale: 600)
request.overlapFactor = 0.5
let observer = Observer()
try analyzer.add(request, withObserver: observer)
analyzer.analyze()
guard observer.failure == nil else { exit(1) }
let data = try JSONSerialization.data(withJSONObject: observer.windows)
FileHandle.standardOutput.write(data)
