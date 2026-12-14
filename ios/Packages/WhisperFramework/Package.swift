// swift-tools-version:5.9
// whisper.cpp's prebuilt XCFramework from its official GitHub release, pinned by checksum
// (the SHA-256 GitHub records for the release asset), so a changed download fails the build.
import PackageDescription

let package = Package(
    name: "WhisperFramework",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [.library(name: "WhisperFramework", targets: ["whisper"])],
    targets: [
        .binaryTarget(
            name: "whisper",
            url: "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-b5907-xcframework.zip",
            checksum: "2482ad38f3c8f25a0521d284c9ad3e5838aaa812f57c936f32624b9b7b1bc36c"
        ),
    ]
)
