import Foundation
import Vision

// One process for all frames; preserve blank frames and input order.
var texts: [String] = []
for path in CommandLine.arguments.dropFirst() {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = false
    let handler = VNImageRequestHandler(url: URL(fileURLWithPath: path), options: [:])
    try handler.perform([request])
    let text = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
    texts.append(text)
}
let data = try JSONSerialization.data(withJSONObject: texts)
print(String(data: data, encoding: .utf8)!)
