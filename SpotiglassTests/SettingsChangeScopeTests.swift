import AppKit
import Combine
import Observation
import SwiftUI
import XCTest

@testable import Spotiglass

/// Clicking Light, Dark or another language in Settings took 160-180 ms before anything showed
/// (#796). Every settings edit re-ran the app's scenes and rebuilt the whole menu bar in the
/// click's frame, and Light or Dark went from each window's content up to the window through a
/// second update of every scene. These check what a settings edit sets off now.
@MainActor
final class SettingsChangeScopeTests: XCTestCase {
    private var subscription: AnyCancellable?

    /// Another suite may have left a Light or Dark edit on the app's appearance.
    override func setUp() {
        super.setUp()
        NSApp.appearance = nil
    }

    override func tearDown() {
        subscription = nil
        NSApp.appearance = nil
        SpotiglassL10n.settingsStore = nil
        super.tearDown()
    }

    /// The scenes and the menu bar observe the language signal, not the store: an edit other than
    /// the language rebuilds neither, and a new language does, once.
    func testOnlyALanguageChangeRebuildsTheScenesAndTheMenuBar() throws {
        let store = try ViewTestHost.makeSettingsStore()
        try store.mutate { $0.appearance.language = .english }
        SpotiglassL10n.settingsStore = store
        // Taking on the store's language (another test may have left another one) rebuilds once.
        try waitForTheNextFrame()
        var rebuilds = 0
        subscription = SpotiglassL10n.languageSignal.objectWillChange.sink { rebuilds += 1 }

        try store.mutate { $0.appearance.colorScheme = .dark }
        try store.mutate { $0.appearance.colorScheme = .light }
        try store.mutate { $0.commandPalette.backdropBlur.toggle() }
        try store.mutate { $0.appearance.lyricsTextScale = 1.2 }
        XCTAssertEqual(rebuilds, 0, "an edit other than the language rebuilt the scenes and the menu bar")

        // A rebuild one of the edits above held for later would go out no later than this one.
        try store.mutate { $0.appearance.language = .german }
        XCTAssertTrue(
            AppKitTestSupport.pumpRunLoop(until: { rebuilds > 0 }),
            "the menu bar never followed the new language"
        )
        XCTAssertEqual(rebuilds, 1, "an edit other than the language rebuilt the scenes and the menu bar")
    }

    /// The menu bar is rebuilt after the frame that shows the new language in the windows, not in
    /// it: views read the language at once, the scenes hear about it only afterwards.
    func testTheMenuBarFollowsTheLanguageAfterTheWindowsDo() throws {
        let store = try ViewTestHost.makeSettingsStore()
        try store.mutate { $0.appearance.language = .english }
        SpotiglassL10n.settingsStore = store
        // Taking on the store's language (another test may have left another one) rebuilds once.
        try waitForTheNextFrame()
        var rebuilds = 0
        subscription = SpotiglassL10n.languageSignal.objectWillChange.sink { rebuilds += 1 }

        try store.mutate { $0.appearance.language = .german }
        XCTAssertEqual(SpotiglassL10n.languageSignal.locale?.identifier, "de", "views don't see the new language")
        XCTAssertEqual(rebuilds, 0, "the menu bar was rebuilt in the click's own frame")
        XCTAssertTrue(AppKitTestSupport.pumpRunLoop(until: { rebuilds == 1 }))
    }

    /// The menu bar's own text never reads the language as views do: that read alone made SwiftUI
    /// rebuild the whole menu bar in the click's frame, ahead of the hold above.
    func testTheMenuBarDoesNotReadTheLanguageAsViewsDo() throws {
        let store = try ViewTestHost.makeSettingsStore()
        try store.mutate { $0.appearance.language = .english }
        SpotiglassL10n.settingsStore = store
        try waitForTheNextFrame()
        let manager = CommandPaletteManager(keymapStore: CommandPaletteKeymapStore(settingsStore: store))
        let registry = SpotiglassSceneRegistry()
        registry.activate(SpotiglassSceneHost(commandPaletteManager: manager))
        let commands = SpotiglassMenuCommands(
            sceneRegistry: registry,
            mainWindowFront: registry.mainWindowFront,
            keymapStore: manager.keymapStore,
            settingsStore: store,
            serviceStore: MusicServiceStore(
                storage: InMemoryMusicServiceSelectionStorage(services: [.spotify], active: .spotify)
            ),
            isSignedIn: true
        )
        var readTheLanguage = false
        withObservationTracking {
            Self.build(commands)
        } onChange: {
            readTheLanguage = true
        }

        try store.mutate { $0.appearance.language = .german }
        XCTAssertFalse(readTheLanguage, "the menu bar is rebuilt in the click's own frame")
    }

    /// Light or Dark is the app's own appearance, so every window, Settings and the menus turn
    /// in one pass; System hands it back to macOS.
    func testLightOrDarkIsTheAppsAppearance() throws {
        let store = try ViewTestHost.makeSettingsStore()
        SpotiglassL10n.settingsStore = store

        try store.mutate { $0.appearance.colorScheme = .dark }
        XCTAssertEqual(NSApp.appearance?.name, .darkAqua)
        try store.mutate { $0.appearance.colorScheme = .light }
        XCTAssertEqual(NSApp.appearance?.name, .aqua)
        try store.mutate { $0.appearance.colorScheme = .system }
        XCTAssertNil(NSApp.appearance, "System must leave the appearance to macOS")
    }

    /// Stores other than the app's own (tests, a second store) never change the app's look.
    func testAnotherStoreDoesNotChangeTheAppsAppearance() throws {
        let appStore = try ViewTestHost.makeSettingsStore()
        SpotiglassL10n.settingsStore = appStore
        let other = try ViewTestHost.makeSettingsStore()

        try other.mutate { $0.appearance.colorScheme = .dark }
        XCTAssertNil(NSApp.appearance)
    }

    /// Builds the commands' body without naming its type: the Release test bundle can't link the
    /// type of a body that holds a `tag(_:)` (CI's latency job builds it).
    // Kept generic in the Release build too, so its body type is only reached at run time.
    @inline(never)
    @_semantics("optimize.sil.specialize.generic.never")
    private static func build<C: Commands>(_ commands: C) {
        _ = commands.body
    }

    /// Runs the main run loop until it has finished a frame, the point where a rebuild held for
    /// the next frame goes out.
    private func waitForTheNextFrame() throws {
        var passed = false
        // Right after the hold (2_000_001), which runs after Core Animation's commit (2_000_000).
        let observer = CFRunLoopObserverCreateWithHandler(
            kCFAllocatorDefault, CFRunLoopActivity.beforeWaiting.rawValue, false, 2_000_002
        ) { _, _ in passed = true }
        CFRunLoopAddObserver(CFRunLoopGetMain(), observer, .commonModes)
        XCTAssertTrue(AppKitTestSupport.pumpRunLoop(until: { passed }), "the run loop never finished a frame")
    }
}
