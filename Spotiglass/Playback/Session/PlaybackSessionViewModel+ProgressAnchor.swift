import Combine
import Foundation
import SwiftUI

/// Where the playing track is. Kept apart from ``PlaybackSessionViewModel`` because it changes
/// with every update from the player: only the views that show the position (the progress bar,
/// the lyrics) observe it, so a new position doesn't re-render the track list, the sidebar and
/// the menus (#409).
@MainActor
final class PlaybackProgressModel: ObservableObject {
    @Published var anchor: PlaybackProgressAnchor?
}

/// The in-app player's volume, 0...1. Kept apart from ``PlaybackSessionViewModel`` like
/// ``PlaybackProgressModel``: a click or drag in the volume slider changes it many times, and only
/// the slider shows it, so a new volume re-renders the slider, not the whole player bar and every
/// other view that observes the session (#798).
@MainActor
final class PlaybackVolumeModel: ObservableObject {
    @Published var value: Double = 1
}

/// Hands its content the current volume and re-renders only that content when it changes (#798).
struct PlaybackVolumeReader<Content: View>: View {
    @ObservedObject var volume: PlaybackVolumeModel
    @ViewBuilder let content: (Double) -> Content

    var body: some View {
        #if DEBUG
            let _ = ViewBodyTally.record("PlaybackVolumeReader")
        #endif
        content(volume.value)
    }
}

/// Hands its content the current position anchor and re-renders only that content when the
/// player reports a new position, not the view around it (#409).
struct PlaybackProgressReader<Content: View>: View {
    @ObservedObject var progress: PlaybackProgressModel
    @ViewBuilder let content: (PlaybackProgressAnchor?) -> Content

    var body: some View {
        content(progress.anchor)
    }
}

@MainActor
extension PlaybackSessionViewModel {
    func reanchorProgress(from nowPlaying: PlaybackNowPlaying?, isAdvancing: Bool) {
        guard let nowPlaying, nowPlaying.durationMilliseconds > 0 else {
            progressAnchor = nil
            return
        }
        progressAnchor = PlaybackProgressAnchor(
            positionMilliseconds: nowPlaying.positionMilliseconds,
            anchorDate: Date(),
            durationMilliseconds: nowPlaying.durationMilliseconds,
            isAdvancing: isAdvancing
        )
        progressAnchoredAt = clock.now
    }

    /// Where the song is now, timed by ``clock`` from when the position was last reported. A
    /// decision such as whether previous starts the song again (#707) then doesn't depend on how
    /// long the main thread took to get to it in a test, only on the time the clock says passed.
    var currentPositionMilliseconds: Int? {
        guard let anchor = progressAnchor, let anchoredAt = progressAnchoredAt else { return nil }
        let seconds = (clock.now - anchoredAt) / .seconds(1)
        return anchor.interpolatedPositionMs(at: anchor.anchorDate.addingTimeInterval(seconds))
    }

    func syncProgressAnchorWithConnectionState() {
        switch connectionState {
        case .playing(let nowPlaying):
            reanchorProgress(from: nowPlaying, isAdvancing: true)
        case .paused(let nowPlaying):
            reanchorProgress(from: nowPlaying, isAdvancing: false)
        case .disconnected, .connecting, .ready, .transferring, .unavailable, .error:
            progressAnchor = nil
        }
    }
}
