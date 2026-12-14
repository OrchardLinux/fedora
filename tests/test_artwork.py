"""Fedora Remix's boot artwork: the pinned upstream logo, the PNG reader, the splash and logo formats."""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

PROJECT = Path(__file__).resolve().parents[1]
BOOT = PROJECT / 'boot'


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), BOOT / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


logo, splash = load('generate-logo'), load('splash')


def png(width, rows):
    """An 8-bit RGBA PNG of ROWS: [(filter, raw row bytes)]."""
    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
    data = b''.join(bytes([kind]) + row for kind, row in rows)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, len(rows), 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(data)) + chunk(b'IEND', b''))


class Artwork(unittest.TestCase):
    def test_the_upstream_logo_is_the_one_source_json_names(self):
        source = json.loads((BOOT / 'artwork/source.json').read_text())
        self.assertTrue(source['url'].startswith(
            'https://gitlab.com/fedora/design/team/logos/fedora-project-logos/-/raw/'))
        self.assertTrue(source['url'].endswith('/brand-book-assets/logo-svgs/fedora_remix.svg'))
        self.assertEqual(hashlib.sha256((BOOT / 'artwork/upstream-fedora-remix.svg').read_bytes()).hexdigest(),
                         source['sha256'])
        self.assertIn('CC-BY-SA-4.0', source['license'])
        self.assertIn('Legal:Secondary_trademark_usage_guidelines', source['trademark'])

    def test_the_logo_is_the_fedora_remix_logo_unchanged(self):
        # Fedora's rules: the Remix design, never the Fedora logo, never rearranged or recoloured.
        self.assertEqual(logo.MARK, BOOT / 'artwork/upstream-fedora-remix.svg')
        self.assertEqual(sorted(p.name for p in (BOOT / 'artwork').glob('*.svg')), ['upstream-fedora-remix.svg'])

    def test_the_png_reader_undoes_every_filter(self):
        first = bytes([10, 20, 30, 255, 40, 50, 60, 128])
        rows = [(0, first), (1, bytes([10, 20, 30, 255, 30, 30, 30, 129])),   # sub
                (2, bytes(8)), (3, bytes([5, 10, 15, 128, 0, 0, 0, 0])),       # up, average
                (4, bytes([0, 0, 0, 0, 0, 0, 0, 0]))]                            # paeth
        width, height, pixels = logo.png_rgba(png(2, rows))
        self.assertEqual((width, height), (2, 5))
        self.assertEqual(pixels[:8], first)
        self.assertEqual(pixels[8:16], bytes([10, 20, 30, 255, 40, 50, 60, 128]))
        self.assertEqual(pixels[16:24], pixels[8:16])
        self.assertEqual(pixels[24:28], bytes([10, 20, 30, 255]))

    def test_the_splash_is_orchards_ospl_in_xrgb(self):
        data = splash.splash(bytes([0xa8, 0x00, 0x30, 255]) * 4)
        self.assertEqual(data[:12], b'OSPL' + struct.pack('<II', 2, 2))
        self.assertEqual(data[12:16], bytes([0x30, 0x00, 0xa8, 0]))
        self.assertEqual(len(data), 12 + 4 * 4)

    @unittest.skipUnless(shutil.which('rsvg-convert'), 'needs rsvg-convert')
    def test_the_artwork_builds_a_splash_and_logo_of_their_formats(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'artwork'
            subprocess.run([sys.executable, str(BOOT / 'build-artwork.py'), '--output', str(output)], check=True)
            size = json.loads((BOOT / 'artwork/presentation.json').read_text())['size']
            data = (output / 'splash').read_bytes()
            self.assertEqual(data[:12], b'OSPL' + struct.pack('<II', size, size))
            self.assertEqual(len(data), 12 + size * size * 4)
            # The Remix blue #51a2da and white, black around it.
            pixels = {data[i:i + 4] for i in range(12, len(data), 4)}
            self.assertIn(bytes([0xda, 0xa2, 0x51, 0]), pixels)
            self.assertIn(bytes([0xff, 0xff, 0xff, 0]), pixels)
            self.assertEqual(data[12:16], bytes(4))
            image = (output / 'logo.bin').read_bytes()
            self.assertTrue(image.startswith(b'm1n1_logo_256128'))
            self.assertEqual(len(image), 16 + (256 * 256 + 128 * 128) * 4)


if __name__ == '__main__':
    unittest.main()
