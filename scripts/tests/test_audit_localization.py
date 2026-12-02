r"""
Tests for the interpolated-literal check in scripts/audit-localization.sh (#837).

`Text("\(trackNumber)")` is a LocalizedStringKey: SwiftUI looked the format up in the app's
strings each time a row was drawn, and with the language set on the window macOS parsed the whole
strings file again for every lookup. The audit has to refuse that, also when the literal sits on
the line after `Text(`, and let through the forms that aren't looked up.

Run from the repository root:  python3 -m unittest discover -s scripts/tests
"""
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
AUDIT = REPO / 'scripts' / 'audit-localization.sh'


class InterpolatedLiterals(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.write('Spotiglass/Localizable.xcstrings', '{"sourceLanguage": "en", "strings": {}, "version": "1.0"}\n')
        self.write('scripts/localization-orphans.allowlist', '')

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))

    def audit(self, swift):
        self.write('Spotiglass/Views/Row.swift', swift)
        run = subprocess.run(['bash', str(AUDIT)], cwd=self.root, capture_output=True, text=True)
        return run.returncode, [l.strip() for l in run.stdout.splitlines() if 'interpolated' in l or 'Row.swift' in l]

    def test_a_track_number_as_a_literal_fails(self):
        code, lines = self.audit('''\
            struct Row: View {
                var body: some View {
                    Text("\\(trackNumber)")
                }
            }
            ''')
        self.assertEqual(code, 1)
        self.assertIn('Spotiglass/Views/Row.swift:3: Text("\\(', lines)

    def test_a_literal_on_the_line_after_the_call_fails(self):
        code, lines = self.audit('''\
            struct Row: View {
                var body: some View {
                    Text(
                        "\\(trackNumber)"
                    )
                    .accessibilityLabel(
                        "\\(title), \\(artist)")
                }
            }
            ''')
        self.assertEqual(code, 1)
        self.assertIn('Spotiglass/Views/Row.swift:3: Text( "\\(', lines)
        self.assertIn('Spotiglass/Views/Row.swift:6: .accessibilityLabel( "\\(title), \\(', lines)

    def test_verbatim_text_and_a_styled_text_pass(self):
        code, lines = self.audit('''\
            struct Row: View {
                var body: some View {
                    Text(verbatim: String(trackNumber))
                    Text(verbatim: "\\(low) dB")
                    Text("\\(Text(title).fontWeight(.semibold)) \\(message)")
                    Label(title, systemImage: "music.note")
                        .accessibilityLabel(Text(verbatim: "\\(title), \\(artist)"))
                }
            }
            ''')
        self.assertEqual(code, 0, lines)
        self.assertIn('✓ 0 interpolated literals looked up as keys', lines)


if __name__ == '__main__':
    unittest.main()
