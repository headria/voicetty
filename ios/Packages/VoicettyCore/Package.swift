// swift-tools-version:5.9
// Platform-independent logic shared by the iOS app, kept apart so it can be unit-tested
// with `swift test` on a Mac, no simulator needed.
import PackageDescription

let package = Package(
    name: "VoicettyCore",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [.library(name: "VoicettyCore", targets: ["VoicettyCore"])],
    targets: [
        .target(name: "VoicettyCore"),
        .testTarget(name: "VoicettyCoreTests", dependencies: ["VoicettyCore"]),
    ]
)
