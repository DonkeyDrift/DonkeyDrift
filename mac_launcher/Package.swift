// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "DonkeyLauncher",
    platforms: [
        .macOS(.v13)
    ],
    targets: [
        .executableTarget(
            name: "DonkeyLauncher",
            path: "Sources/DonkeyLauncher"
        ),
        .testTarget(
            name: "DonkeyLauncherTests",
            dependencies: ["DonkeyLauncher"],
            path: "Tests/DonkeyLauncherTests"
        ),
    ]
)
