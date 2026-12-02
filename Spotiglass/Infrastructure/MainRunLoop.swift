import Foundation

enum MainRunLoop {
    /// Runs `work` once the frame this pass of the main run loop is building has been committed.
    /// `DispatchQueue.main.async` isn't enough: the run loop drains the main queue before it
    /// commits the frame, so the work still lands in it. A timer fires only after the run loop
    /// has committed and gone to wait. For work that doesn't change what this frame shows but
    /// costs a render of its own, like the menu bar's titles (#672).
    static func afterThisFrame(_ work: @escaping @MainActor () -> Void) {
        let timer = Timer(timeInterval: 0, repeats: false) { _ in
            MainActor.assumeIsolated { work() }
        }
        RunLoop.main.add(timer, forMode: .common)
    }

    /// Runs `work` once, right after Core Animation commits the frame being built now. Core
    /// Animation commits it in a run loop observer at order 2000000 before the run loop sleeps (or
    /// leaves a nested run); this one runs after it. Unlike ``afterThisFrame(_:)`` it can't land
    /// before that commit: a timer that is due fires on the run loop's next poll, and after it
    /// handled an event the run loop polls once more before it commits. That put a new shortcut's
    /// save back into the frame that shows it about one try in three (#815).
    static func afterThisFrameIsCommitted(_ work: @escaping @MainActor () -> Void) {
        let observer = CFRunLoopObserverCreateWithHandler(
            kCFAllocatorDefault,
            CFRunLoopActivity.beforeWaiting.rawValue | CFRunLoopActivity.exit.rawValue,
            false,
            2_000_001
        ) { observer, _ in
            CFRunLoopObserverInvalidate(observer)
            MainActor.assumeIsolated { work() }
        }
        CFRunLoopAddObserver(CFRunLoopGetMain(), observer, .commonModes)
    }
}
