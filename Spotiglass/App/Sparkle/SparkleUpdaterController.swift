import Foundation
import Sparkle

/// Owns Sparkle's standard updater; disabled during unit tests (test host must not check for updates)
/// and in screenshot mode (no update prompt in a capture).
final class SparkleUpdaterController {
    let standardController: SPUStandardUpdaterController
    /// Sparkle holds its user driver's delegate weakly.
    private let releaseNotesDelegate = SkippedVersionsReleaseNotesDelegate()

    init() {
        let startUpdater = !AppMetadata.isRunningUnitTests && !ScreenshotMode.isActive
        standardController = SPUStandardUpdaterController(
            startingUpdater: startUpdater,
            updaterDelegate: nil,
            userDriverDelegate: releaseNotesDelegate
        )
    }

    var updater: SPUUpdater {
        standardController.updater
    }
}
