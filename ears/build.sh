#!/bin/sh
# Builds ears/QuickEars.app (needs Xcode Command Line Tools)
set -e
cd "$(dirname "$0")"
APP=QuickEars.app/Contents
mkdir -p "$APP/MacOS"
cat > "$APP/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>dev.quickhands.ears</string>
<key>CFBundleName</key><string>QuickEars</string>
<key>CFBundleExecutable</key><string>QuickEars</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSUIElement</key><true/>
<key>NSMicrophoneUsageDescription</key><string>QuickEars listens for your spoken instructions.</string>
<key>NSSpeechRecognitionUsageDescription</key><string>QuickEars turns your speech into text on this Mac.</string>
</dict></plist>
P
swiftc -O Ears.swift -o "$APP/MacOS/QuickEars"
codesign --force --sign - QuickEars.app
echo "built ears/QuickEars.app"
