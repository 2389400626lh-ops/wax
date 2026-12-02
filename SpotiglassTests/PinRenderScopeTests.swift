import AppKit
import Combine
import SwiftUI
import XCTest

@testable import Spotiglass

/// ⌘↩ in the palette pins its highlighted result within 40 ms (#797). It took 67-79 ms in a
/// Release build: the app's scene, the window's root and the browser all observed the pins, so
/// one pin rendered the menu bar, the whole browser twice (the second time for the sidebar's row
/// order), the open page three times and every visible song row before the pin could show. These
/// replay one ⌘↩ on the real browser window with a playlist open and count what ran.
@MainActor
final class PinRenderScopeTests: XCTestCase {
    /// The account the mock library answers with: the browser binds the pins to it on appear.
    private let userID = "u"

    /// The browser stores the Library's row order where the app does; start from none, so the
    /// order it stores is the one this pin made.
    override func setUp() {
        super.setUp()
        LibraryRowOrderStore.save([], userID: userID)
    }

    override func tearDown() {
        ViewBodyTally.counts = nil
        ViewTestHost.tearDownAll()
        LibraryRowOrderStore.save([], userID: userID)
        super.tearDown()
    }

    private static let trackIDs = (1...20).map { "t\($0)" }
    private static let playlists = [
        PlaylistBrowsingTestFixtures.playlist(id: "p1", name: "Focus"),
        PlaylistBrowsingTestFixtures.playlist(id: "p2", name: "Daily"),
        PlaylistBrowsingTestFixtures.playlist(id: "p3", name: "Gym"),
    ]

    /// The real browser window with playlist p1 open and p2 already pinned.
    private func hostBrowser() async throws -> (CommandPaletteManager, PinnedItemsStore) {
        let api = MockBrowsingAPI(
            playlistResults: [.success(Self.playlists)],
            trackResults: ["p1": [.success(Self.trackIDs.map(PlaylistBrowsingTestFixtures.track(id:)))]]
        )
        let browserVM = PlaylistBrowserViewModel(api: api, cache: MockBrowsingCache())
        // As the browser's own `.task` loads it, so the hosted view doesn't load it again.
        await browserVM.loadIfNeeded()
        await browserVM.selectPlaylist(id: "p1")
        let playbackHost = SpotiglassPlaybackHost(
            provider: SpotifyPlaybackProvider(playbackAPI: MockPlaybackAPI(), webCommander: MockWebPlaybackCommander())
        )
        let palette = CommandPaletteManager()
        let store = PinnedItemsStore(cache: InMemoryPinnedItemsCache())
        store.bind(userID: userID)
        store.pin(.playlist(Self.playlists[1]))
        ViewBodyTally.counts = [:]
        let controller = ViewTestHost.host(
            PlaylistBrowserView(
                viewModel: browserVM,
                playbackHost: playbackHost,
                catalogProvider: api,
                commandPaletteManager: palette,
                signOut: {}
            )
            .pinnedItemsStore(store)
            .environmentObject(LyricsOverlayController()),
            size: CGSize(width: 1_600, height: 1_000)
        )
        await AppKitTestSupport.settle()
        controller.view.window?.setContentSize(NSSize(width: 1_700, height: 1_000))
        await AppKitTestSupport.settle()
        XCTAssertTrue(browserVM.isSidebarShown)
        // The sidebar's playlist rows come a little after the rest, however late on a busy Mac
        // (#533): wait for them, so the pin is counted against rows that are on screen.
        let rowsShown = await AppKitTestSupport.settle(until: {
            Self.playlists.allSatisfy { ViewBodyTally.counts?["PlaylistListRow:\($0.id)"] != nil }
        })
        XCTAssertTrue(rowsShown, "the sidebar never listed the playlists")
        await AppKitTestSupport.settle()
        return (palette, store)
    }

    /// Pins the palette's highlighted result the way ⌘↩ does (`palette.pin`) and returns which
    /// counted bodies ran because of it, including what it leaves for after its frame.
    private func bodiesAfterPinning(
        _ playlist: MusicPlaylistSummary,
        palette: CommandPaletteManager,
        store: PinnedItemsStore
    ) async -> [String: Int] {
        let item = CommandPaletteItem(
            id: "playlist-\(playlist.id)",
            title: playlist.name,
            subtitle: nil,
            iconSystemName: "music.note.list",
            section: .playlists,
            keywords: [],
            pinAction: { store.pin(.playlist(playlist)) },
            action: {}
        )
        palette.viewModel.testingReplaceSections([(.playlists, [item])])
        palette.viewModel.selectedIndex = 0
        let pinID = PinnedItem.playlist(playlist).id
        ViewBodyTally.counts = [:]
        palette.execute(commandID: CommandPaletteCommandID.pinSelected)
        let pinned = await AppKitTestSupport.settle(until: { store.isPinned(id: pinID) })
        XCTAssertTrue(pinned, "⌘↩ pinned nothing")
        let shown = await AppKitTestSupport.settle(until: {
            (ViewBodyTally.counts?["PinnedSidebarLibraryRow:\(pinID)"] ?? 0) > 0
        })
        XCTAssertTrue(shown, "the sidebar never showed the new pin")
        await AppKitTestSupport.settle()
        defer { ViewBodyTally.counts = nil }
        return ViewBodyTally.counts ?? [:]
    }

    func testPinningFromThePaletteRendersTheNewPinAndNotTheBrowserThePageOrTheOtherRows() async throws {
        let (palette, store) = try await hostBrowser()

        let counts = await bodiesAfterPinning(Self.playlists[2], palette: palette, store: store)

        XCTAssertEqual(counts["PlaylistListRow:p3"], 1, "the pinned playlist's sidebar row shows its badge, once")
        for view in [
            "PlaylistBrowserView", "PlaylistBrowserSidebar", "PlaylistsSidebarSectionContent", "PlaylistListRow:p1",
            "PlaylistListRow:p2", "PlaylistBrowserMainDetailColumn", "PlaylistDetailContent", "TrackListView",
            "BrowserTransportBar",
        ] {
            XCTAssertEqual(counts[view] ?? 0, 0, "\(view) rendered \(counts[view] ?? 0) times for a pin")
        }
        for id in Self.trackIDs {
            let runs = counts["TrackListRow:\(id)"] ?? 0
            XCTAssertEqual(runs, 0, "track row \(id) rendered \(runs) times for a playlist pin")
        }
    }

    /// The sidebar shows a new pin where storing the row order puts it (after the pins, above
    /// Home), and the order is stored with it after that frame, so a relaunch keeps it there.
    func testANewPinShowsAtTheEndOfThePinsAndItsPlaceIsStored() async throws {
        let (palette, store) = try await hostBrowser()

        _ = await bodiesAfterPinning(Self.playlists[2], palette: palette, store: store)

        let p2 = LibrarySidebarOrder.pinnedToken(for: PinnedItem.playlist(Self.playlists[1]).id)
        let p3 = LibrarySidebarOrder.pinnedToken(for: PinnedItem.playlist(Self.playlists[2]).id)
        let stored = await AppKitTestSupport.settle(until: {
            LibraryRowOrderStore.load(userID: self.userID) == [p2, p3, LibrarySidebarOrder.homeToken]
        })
        XCTAssertTrue(
            stored, "stored order: \(LibraryRowOrderStore.load(userID: userID) ?? [])")
        XCTAssertEqual(
            PlaylistBrowserLibraryActions.libraryRows(
                order: [p2, LibrarySidebarOrder.homeToken], pinnedItems: store.items
            )
            .map(\.id),
            [p2, p3, LibrarySidebarOrder.homeToken],
            "an order from before the pin already shows it in its place"
        )
    }
}
