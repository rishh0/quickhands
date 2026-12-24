// Streams on-device partial transcripts to the agent as JSON lines over localhost TCP.
// It is a separate app because macOS only grants Speech Recognition to bundles that declare why.
import AppKit
import AVFoundation
import Network
import Speech

final class Ears {
    let link: NWConnection
    let engine = AVAudioEngine()
    let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-IN"))!
    var request: SFSpeechAudioBufferRecognitionRequest?
    var task: SFSpeechRecognitionTask?
    var last = "", changed = Date(), turn = 0
    let lock = NSLock()

    init(port: UInt16) {
        link = NWConnection(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: port)!, using: .tcp)
        link.stateUpdateHandler = { if case .failed = $0 { exit(0) } }
        link.start(queue: .main)
        watch()
    }
    func watch() {   // exit when the agent goes away
        link.receive(minimumIncompleteLength: 1, maximumLength: 64) { _, _, done, err in
            if done || err != nil { exit(0) }
            self.watch()
        }
    }
    func send(_ m: [String: Any]) {
        guard var d = try? JSONSerialization.data(withJSONObject: m) else { return }
        d.append(10)
        link.send(content: d, completion: .idempotent)
    }
    func listen() {
        turn += 1
        let mine = turn
        let r = SFSpeechAudioBufferRecognitionRequest()
        r.shouldReportPartialResults = true
        r.requiresOnDeviceRecognition = true
        r.contextualStrings = ["Scogo", "Scogo AI", "Safari", "Notes", "Calculator", "Google"]
        lock.lock(); request = r; lock.unlock()
        last = ""
        task = recognizer.recognitionTask(with: r) { result, error in
            DispatchQueue.main.async {
                guard mine == self.turn else { return }
                if let text = result?.bestTranscription.formattedString, !text.isEmpty, text != self.last {
                    self.last = text; self.changed = Date()
                    self.send(["text": text])
                }
                if error != nil || result?.isFinal == true {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { if mine == self.turn { self.listen() } }
                }
            }
        }
    }
    func start() {
        let input = engine.inputNode
        input.installTap(onBus: 0, bufferSize: 1024, format: input.outputFormat(forBus: 0)) { buf, _ in
            self.lock.lock(); let r = self.request; self.lock.unlock()
            r?.append(buf)
        }
        do { try engine.start() } catch { send(["error": "microphone: \(error.localizedDescription)"]); return }
        listen()
        send(["ready": true])
        Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { _ in
            // 1.2 s of silence ends the utterance; a fresh request keeps transcripts short
            if !self.last.isEmpty && Date().timeIntervalSince(self.changed) > 1.2 {
                self.send(["end": self.last])
                let old = self.task
                self.request?.endAudio()
                self.listen()
                old?.cancel()
            }
        }
    }
}

let args = CommandLine.arguments
let ears = Ears(port: UInt16(args.last ?? "") ?? 8765)
SFSpeechRecognizer.requestAuthorization { status in
    AVCaptureDevice.requestAccess(for: .audio) { mic in
        DispatchQueue.main.async {
            if status == .authorized && mic { ears.start() }
            else { ears.send(["error": "allow Microphone and Speech Recognition for QuickEars in System Settings > Privacy & Security"]) }
        }
    }
}
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
app.run()
