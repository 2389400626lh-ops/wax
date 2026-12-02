import Foundation

extension PlaylistBrowserViewModel {
    func loadMoreArtistAlbums() async {
        // A page that failed before leaves the artist on screen with its error; Load More
        // there asks for that page again (#465).
        let shown: BrowsingDetailContent?
        switch detailState {
        case .loaded(let content), .staleCache(let content, _): shown = content
        default: shown = nil
        }
        guard case .artist(let detail)? = shown,
            var paging = currentArtistAlbumsPaging,
            paging.artistID == detail.artist.id,
            !paging.isLoading,
            let nextURL = paging.nextURL
        else {
            return
        }
        let session = detailSession
        let artistID = detail.artist.id

        paging.isLoading = true
        currentArtistAlbumsPaging = paging
        detailState = .loaded(
            .artist(
                ArtistDetailViewModel(
                    artist: detail.artist,
                    tracks: paging.tracks,
                    albums: paging.albums,
                    canLoadMoreAlbums: true,
                    isLoadingMoreAlbums: true,
                    extras: detail.extras,
                    // A "Show more" of the library section still reading keeps its spinner (#690).
                    isLoadingMoreLibrary: detail.isLoadingMoreLibrary
                )
            ))

        do {
            if paging.seenNextURLs.contains(nextURL.absoluteString) {
                // A broken response, not the end of the list: logged rather than passed off as
                // complete (#595).
                SpotiglassLog.error(.browsing, "Artist albums linked back to a page already read; stopping Load More")
                paging.nextURL = nil
            } else {
                let page = try await api.artistAlbumsPage(
                    id: paging.artistID,
                    includeGroups: paging.includeGroups,
                    limit: paging.limit,
                    offset: paging.nextOffset,
                    nextURL: nextURL,
                    cacheMode: .bypassCache
                )
                guard ownsArtistPagination(session: session, artistID: artistID) else { return }
                // Marked as read only once it was: a page that failed is asked again on the
                // next Load More instead of ending the list there (#465).
                paging.seenNextURLs.insert(nextURL.absoluteString)
                paging.albums = Self.dedupeAlbums(paging.albums + page.items)
                paging.nextURL = page.next
                paging.nextOffset += paging.limit
            }
            paging.isLoading = false
            currentArtistAlbumsPaging = paging
            // The library section may have shown more while this page was read (#690).
            let extras = shownArtistDetail(artistID: artistID)?.extras ?? detail.extras
            let refreshed = ArtistDetailViewModel(
                artist: detail.artist,
                tracks: paging.tracks,
                albums: paging.albums,
                canLoadMoreAlbums: paging.nextURL != nil,
                isLoadingMoreAlbums: false,
                extras: extras,
                isLoadingMoreLibrary: shownArtistDetail(artistID: artistID)?.isLoadingMoreLibrary ?? false
            )
            cachedArtistSnapshots[artistID] = CachedArtistSnapshot(
                snapshot: ArtistDetailSnapshot(
                    artistDetail: detail.artist,
                    albums: paging.albums,
                    tracks: paging.tracks,
                    usedStaleCache: false,
                    paging: paging,
                    extras: extras
                ),
                fetchedAt: now()
            )
            guard ownsArtistDetailSurface(session: session, artistID: artistID) else { return }
            // The read began on a page without a banner, so one there now came from a "Show more"
            // of the library section that failed meanwhile, and stays (#690).
            if let banner = shownArtistBanner {
                detailState = .staleCache(.artist(refreshed), banner)
            } else {
                detailState = .loaded(.artist(refreshed))
            }
        } catch {
            guard ownsArtistPagination(session: session, artistID: artistID) else { return }
            paging.isLoading = false
            currentArtistAlbumsPaging = paging
            guard ownsArtistDetailSurface(session: session, artistID: artistID) else { return }
            // The library section may have shown more while this page was read (#690).
            let current = shownArtistDetail(artistID: artistID) ?? detail
            detailState = .staleCache(
                .artist(
                    ArtistDetailViewModel(
                        artist: detail.artist,
                        tracks: paging.tracks,
                        albums: paging.albums,
                        canLoadMoreAlbums: paging.nextURL != nil,
                        isLoadingMoreAlbums: false,
                        extras: current.extras,
                        isLoadingMoreLibrary: current.isLoadingMoreLibrary
                    )),
                Self.reportedError(
                    error,
                    while: "loading more artist albums",
                    context: [.private("artist", artistID)]
                ))
        }
    }

    /// "Show more" under an artist page's "In your library" section (#690): the songs already
    /// read show at once; after them the next saved albums are read.
    func showMoreArtistLibrary() async {
        guard let detail = shownArtistDetail(artistID: nil),
            let extras = detail.extras,
            let more = extras.libraryMore,
            !detail.isLoadingMoreLibrary
        else { return }
        let artistID = detail.artist.id
        if let revealed = extras.showingUnshownLibraryTracks() {
            showArtistLibrary(revealed, artistID: artistID, isLoading: false)
            return
        }
        let session = detailSession
        let bannerBefore = shownArtistBanner
        showArtistLibrary(extras, artistID: artistID, isLoading: true)
        do {
            let page = try await api.moreArtistLibrary(id: artistID, after: more)
            guard session == detailSession else { return }
            let current = shownArtistDetail(artistID: artistID)?.extras ?? extras
            // Read, so the banner of an earlier failed read goes; one that came up meanwhile (Load
            // more releases failing) stays.
            showArtistLibrary(
                current.appendingLibrary(page), artistID: artistID, isLoading: false,
                dropsBanner: { $0.id == bannerBefore?.id })
        } catch {
            guard session == detailSession, let shown = shownArtistDetail(artistID: artistID) else { return }
            // The section stays as it was and its button can ask again.
            detailState = .staleCache(
                .artist(shown.with(extras: shown.extras)),
                Self.reportedError(
                    error,
                    while: "loading more of an artist's library section",
                    context: [.private("artist", artistID)]
                ))
        }
    }

    /// The banner over the page on screen.
    private var shownArtistBanner: DisplayError? {
        if case .staleCache(_, let banner) = detailState { return banner }
        return nil
    }

    /// The artist page on screen, when it is `artistID`'s (any artist's for `nil`).
    private func shownArtistDetail(artistID: String?) -> ArtistDetailViewModel? {
        let shown: BrowsingDetailContent?
        switch detailState {
        case .loaded(let content), .staleCache(let content, _): shown = content
        default: shown = nil
        }
        guard case .artist(let detail)? = shown, artistID == nil || detail.artist.id == artistID else { return nil }
        return detail
    }

    /// Shows the page with its library section as `extras` has it, and keeps it for the next
    /// visit, so going back doesn't lose what was shown.
    private func showArtistLibrary(
        _ extras: MusicArtistPageExtras, artistID: String, isLoading: Bool,
        dropsBanner: (DisplayError) -> Bool = { _ in false }
    ) {
        guard let detail = shownArtistDetail(artistID: artistID) else { return }
        let page = BrowsingDetailContent.artist(detail.with(extras: extras, isLoadingMoreLibrary: isLoading))
        if case .staleCache(_, let banner) = detailState, !(banner.map(dropsBanner) ?? false) {
            detailState = .staleCache(page, banner)
        } else {
            detailState = .loaded(page)
        }
        guard !isLoading, let cached = cachedArtistSnapshots[artistID] else { return }
        var snapshot = cached.snapshot
        snapshot.extras = extras
        cachedArtistSnapshots[artistID] = CachedArtistSnapshot(snapshot: snapshot, fetchedAt: cached.fetchedAt)
    }

    private func ownsArtistPagination(session: Int, artistID: String) -> Bool {
        session == detailSession && currentArtistAlbumsPaging?.artistID == artistID
    }

    /// The page on screen is still this artist's, also under a banner: a "Show more" of the
    /// library section that failed meanwhile mustn't leave the releases' button spinning (#690).
    private func ownsArtistDetailSurface(session: Int, artistID: String) -> Bool {
        ownsArtistPagination(session: session, artistID: artistID) && shownArtistDetail(artistID: artistID) != nil
    }
}
