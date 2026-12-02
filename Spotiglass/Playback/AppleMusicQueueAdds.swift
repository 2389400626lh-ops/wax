import Combine
import Foundation
import MusicKit

/// Waits for MusicKit's queue to change instead of reading it on a timer (#625).
///
/// MusicKit announces each change to its queue before it makes it, so a change is looked at on
/// the next turn of the main queue, once it has landed.
@MainActor
struct AppleMusicQueueChanges {
    /// The ids of the entries the queue holds now.
    let entryIDs: @MainActor () -> [String]
    /// Calls `changed` after every change MusicKit makes to the queue, until the token is dropped.
    let observe: @MainActor (_ changed: @escaping @MainActor () -> Void) -> AnyCancellable
    let clock: any PlaybackClock

    init(
        entryIDs: @escaping @MainActor () -> [String],
        observe: @escaping @MainActor (_ changed: @escaping @MainActor () -> Void) -> AnyCancellable,
        clock: any PlaybackClock = ContinuousClock()
    ) {
        self.entryIDs = entryIDs
        self.observe = observe
        self.clock = clock
    }

    init(player: ApplicationMusicPlayer) {
        self.init(
            entryIDs: { player.queue.entries.map(\.id) },
            observe: { changed in
                // A play hands MusicKit a new queue object; the one it holds now is the one to watch.
                player.queue.objectWillChange.sink { _ in
                    DispatchQueue.main.async { MainActor.assumeIsolated { changed() } }
                }
            }
        )
    }

    /// Returns once `done` holds, checked now and after every change MusicKit makes to the queue,
    /// or once `limit` has passed. Returns whether `done` held.
    @discardableResult
    func wait(until done: @escaping @MainActor () -> Bool, limit: Duration) async -> Bool {
        guard !done() else { return true }
        let deadline = clock.now.advanced(by: limit)
        let (ended, end) = AsyncStream<Void>.makeStream()
        let token = observe { if done() { end.finish() } }
        let timer = Task { [clock] in
            // try?: cancelled once the wait ended some other way.
            try? await clock.sleep(until: deadline, tolerance: nil)
            end.finish()
        }
        await withTaskCancellationHandler {
            for await _ in ended {}
        } onCancel: {
            end.finish()
        }
        timer.cancel()
        token.cancel()
        return done()
    }
}

/// Lets each add to MusicKit's queue in only once MusicKit has taken in the one before it.
///
/// MusicKit takes an added entry in after `insert` returns: the entry keeps a stand-in UUID as
/// its id until MusicKit gives it its own (measured in #389). Five adds within 3 ms stopped the
/// playing song (#613, macOS 27), so an add waits for the add before it, whether that was
/// Autoplay's or one made by hand (#625). Entries already waiting before an add don't hold it
/// up, and no wait runs longer than ``limit``.
@MainActor
final class AppleMusicQueueAdds {
    static let limit: Duration = .seconds(2)

    private let changes: AppleMusicQueueChanges
    /// Ends once the last add has been taken in (or gave up waiting).
    private var lastAdd: Task<Void, Never>?

    init(changes: AppleMusicQueueChanges) {
        self.changes = changes
    }

    /// Runs `insert` once the add before it has been taken in. `waitingForIt`: returns only once
    /// this add has been taken in too (Autoplay, whose next add follows right away).
    func add(waitingForIt: Bool, _ insert: @MainActor () async throws -> Void) async throws {
        let previous = lastAdd
        let (taken, takenIn) = AsyncStream<Void>.makeStream()
        lastAdd = Task { for await _ in taken {} }
        await previous?.value
        let waitingBefore = Set(changes.entryIDs().filter(Self.isStandIn))
        do {
            try await insert()
        } catch {
            takenIn.finish()
            throw error
        }
        let wait = Task { [changes] in
            let start = changes.clock.now
            let done = await changes.wait(
                until: { !changes.entryIDs().contains { Self.isStandIn($0) && !waitingBefore.contains($0) } },
                limit: Self.limit
            )
            PlaybackTrace.shared.command(
                "queue add taken in", "after \(start.duration(to: changes.clock.now))\(done ? "" : " (limit reached)")")
            takenIn.finish()
        }
        if waitingForIt {
            await withTaskCancellationHandler {
                await wait.value
            } onCancel: {
                wait.cancel()
            }
        }
    }

    /// An entry MusicKit hasn't given its own id yet.
    private static func isStandIn(_ id: String) -> Bool { UUID(uuidString: id) != nil }
}
