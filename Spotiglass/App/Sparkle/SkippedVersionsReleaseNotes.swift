import AppKit
import Sparkle

/// The update window's notes for someone who skipped releases (#764).
///
/// Sparkle shows only the offered release's notes, so each release embeds the notes of the
/// recent versions too, newest first, each under a line that holds only its version
/// (scripts/update_notes_history.py). Builds older than this one show that whole list; this
/// keeps only the versions newer than the installed one.
enum SkippedVersionsReleaseNotes {
    struct Section: Equatable {
        let version: String
        let notes: String
    }

    /// The sections of embedded notes. Notes without version lines (every release before
    /// #764) have none.
    static func sections(of notes: String) -> [Section] {
        var sections: [Section] = []
        var version: String?
        var lines: [Substring] = []
        func close() {
            if let version {
                let text = lines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
                sections.append(Section(version: version, notes: text))
            }
        }
        for line in notes.split(separator: "\n", omittingEmptySubsequences: false) {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if isVersionLine(trimmed) {
                close()
                version = trimmed
                lines = []
            } else if version == nil {
                if !trimmed.isEmpty { return [] }
            } else {
                lines.append(line)
            }
        }
        close()
        return sections
    }

    /// The sections newer than the installed version, newest first as embedded.
    static func skipped(in notes: String, installedVersion: String) -> [Section] {
        let comparator = SUStandardVersionComparator.default
        return sections(of: notes).filter {
            comparator.compareVersion($0.version, toVersion: installedVersion) == .orderedDescending
        }
    }

    /// The text to show, styled like the text Sparkle was about to show, or `nil` to keep
    /// Sparkle's own text.
    static func text(
        for notes: String,
        installedVersion: String,
        replacing original: NSAttributedString
    ) -> NSAttributedString? {
        guard !sections(of: notes).isEmpty else { return nil }
        let shown = skipped(in: notes, installedVersion: installedVersion)
        guard !shown.isEmpty else { return nil }

        var body: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: NSFont.systemFontSize),
            .foregroundColor: NSColor.textColor,
        ]
        if original.length > 0 {
            body.merge(original.attributes(at: 0, effectiveRange: nil)) { _, sparkle in sparkle }
        }
        // One version behind looks as it always did: its notes, no version line.
        if shown.count == 1 {
            return NSAttributedString(string: shown[0].notes + "\n", attributes: body)
        }
        var heading = body
        if let font = body[.font] as? NSFont {
            heading[.font] = NSFontManager.shared.convert(font, toHaveTrait: .boldFontMask)
        }
        let text = NSMutableAttributedString()
        for (index, section) in shown.enumerated() {
            if index > 0 { text.append(NSAttributedString(string: "\n", attributes: body)) }
            text.append(NSAttributedString(string: section.version + "\n", attributes: heading))
            text.append(NSAttributedString(string: section.notes + "\n", attributes: body))
        }
        return text
    }

    private static func isVersionLine(_ line: String) -> Bool {
        let parts = line.split(separator: ".", omittingEmptySubsequences: false)
        return parts.count >= 2
            && parts.allSatisfy { !$0.isEmpty && $0.allSatisfy(\.isASCII) && $0.allSatisfy(\.isNumber) }
    }
}

/// Hands the update window the notes of the versions the person skipped.
final class SkippedVersionsReleaseNotesDelegate: NSObject, SPUStandardUserDriverDelegate {
    // periphery:ignore - Sparkle calls this optional Objective-C requirement; the scan can't see that.
    func standardUserDriverWillShowReleaseNotesText(
        _ releaseNotesAttributedString: NSAttributedString,
        forUpdate update: SUAppcastItem,
        withBundleDisplayVersion bundleDisplayVersion: String,
        bundleVersion: String
    ) -> NSAttributedString? {
        SkippedVersionsReleaseNotes.text(
            for: update.itemDescription ?? "",
            installedVersion: bundleDisplayVersion,
            replacing: releaseNotesAttributedString
        )
    }
}
