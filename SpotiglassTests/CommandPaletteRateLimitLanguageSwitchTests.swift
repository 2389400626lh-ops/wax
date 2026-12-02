import XCTest

@testable import Spotiglass

/// A language switch while a palette search waited out a Spotify rate limit left the service's
/// rows in the old language (#576): their subtitles were made when Spotify answered, and the
/// search can't be asked for again until the wait is over.
@MainActor
final class CommandPaletteRateLimitLanguageSwitchTests: XCTestCase {
    override func tearDown() {
        SpotiglassL10n.settingsStore = nil
        super.tearDown()
    }

    func testCatalogRowsFollowALanguageSwitchDuringARateLimitWait() async throws {
        let store = try ViewTestHost.makeSettingsStore()
        SpotiglassL10n.settingsStore = store
        try store.mutate { $0.appearance.language = .english }

        let searchJSON = """
            {
              "tracks": { "items": [] },
              "artists": {
                "items": [{ "id": "artist-1", "name": "M83", "images": [], "uri": "spotify:artist:artist-1" }]
              },
              "albums": { "items": [] },
              "playlists": {
                "items": [{
                  "id": "playlist-1", "name": "M83 Mix",
                  "owner": { "id": "someone", "display_name": "Someone" },
                  "images": [], "items": { "total": 2 }, "snapshot_id": "snap"
                }]
              }
            }
            """
        let client = SpotifyAPIClient(
            tokenProvider: StaticSpotifyAccessTokenProvider(token: "tok"),
            httpClient: QueueHTTPClient([.json(searchJSON)])
        )
        let environment = PlaylistBrowserPaletteSearchEnvironment(
            isPinnedByID: { _ in false },
            pin: { _ in },
            unpin: { _ in },
            playURI: { _ in },
            openPlaylist: { _ in },
            openArtist: { _, _ in },
            openAlbum: { _, _, _, _ in },
            addToQueue: { _ in }
        )

        let viewModel = CommandPaletteViewModel()
        defer { viewModel.hide() }
        var searches = 0
        var rateLimited = false
        viewModel.searchProvider = { query, category in
            searches += 1
            if rateLimited { throw SpotifyAPIError.rateLimited(retryAfter: 600) }
            return try await PlaylistBrowserPaletteSearchBuilder.search(
                query: query,
                category: category,
                catalogProvider: client,
                environment: environment,
                loadedContextTracks: nil,
                visiblePlaylists: [],
                currentUserID: "me"
            )
        }
        viewModel.show()
        viewModel.query = "m83"
        viewModel.refresh()
        await viewModel.waitForSearchCompletion()

        func subtitle(_ id: String) -> String? {
            viewModel.visibleItems.first { $0.id == id }?.subtitle
        }
        let english = Locale(identifier: AppLanguage.english.rawValue)
        XCTAssertEqual(
            subtitle("artist-artist-1"), SpotiglassL10n.string("browser.palette.subtitle.artist", locale: english))

        // The first switch asks Spotify again and hits the limit: the rows it has stay listed.
        rateLimited = true
        try store.mutate { $0.appearance.language = .german }
        viewModel.languageDidChange()
        await viewModel.waitForSearchCompletion()
        XCTAssertEqual(searches, 2)
        XCTAssertNotNil(viewModel.error, "The rate limit is not shown")

        // A switch during the wait can't ask again: the rows it shows still read in the new language.
        try store.mutate { $0.appearance.language = .spanish }
        viewModel.languageDidChange()
        await viewModel.waitForSearchCompletion()
        XCTAssertEqual(searches, 2, "A switch during the rate-limit wait asked Spotify again")

        let spanish = Locale(identifier: AppLanguage.spanish.rawValue)
        XCTAssertNotEqual(
            SpotiglassL10n.string("browser.palette.subtitle.artist", locale: spanish),
            SpotiglassL10n.string("browser.palette.subtitle.artist", locale: english),
            "The test needs a language whose word for an artist differs from English"
        )
        XCTAssertEqual(
            subtitle("artist-artist-1"),
            SpotiglassL10n.string("browser.palette.subtitle.artist", locale: spanish),
            "The artist row stayed in the old language"
        )
        XCTAssertEqual(
            subtitle("playlist-playlist-1"),
            String(format: SpotiglassL10n.string("browser.palette.subtitle.playlist", locale: spanish), "Someone"),
            "The playlist row stayed in the old language"
        )
    }
}
