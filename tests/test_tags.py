"""Real XMP, IPTC, and EXIF fixtures, without a digiKam database."""

import json
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET

from PIL import Image, PngImagePlugin

from wallpaper_workbench.collage.workflow import collage
from wallpaper_workbench.finalize.workflow import finalize
from wallpaper_workbench.shared.config import Settings
from wallpaper_workbench.shared.files import file_hash
from wallpaper_workbench.shared.tags import encode_xmp, normalized, parse_xmp, read_tags, Tags


def packet(keywords=(), digikam=(), lightroom=()):
    # Construct input independently from the application's XMP encoder.
    from xml.sax.saxutils import escape
    def values(entries):
        return "".join(f"<rdf:li>{escape(value)}</rdf:li>" for value in entries)
    return (f'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            f'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f'<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            f'xmlns:digiKam="http://www.digikam.org/ns/1.0/" '
            f'xmlns:lr="http://ns.adobe.com/lightroom/1.0/" '
            f'xmlns:exif="http://ns.adobe.com/exif/1.0/">'
            f'<dc:subject><rdf:Bag>{values(keywords)}</rdf:Bag></dc:subject>'
            f'<digiKam:TagsList><rdf:Seq>{values(digikam)}</rdf:Seq></digiKam:TagsList>'
            f'<lr:hierarchicalSubject><rdf:Bag>{values(lightroom)}</rdf:Bag></lr:hierarchicalSubject>'
            f'<exif:GPSLatitude>1,2N</exif:GPSLatitude>'
            f'</rdf:Description></rdf:RDF></x:xmpmeta>').encode()


class TagsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        self.settings = Settings(self.source, width=192, height=108)

    def image(self, name="image.jpg", **metadata):
        path = self.source / name
        with Image.new("RGB", (80, 135), "red") as image:
            image.save(path, **metadata)
        return path

    def test_digikam_hierarchy_and_unicode_round_trip(self):
        original = packet(["Bogotá", "Shared"], ["Places/Bogotá", "Shared"], ["Places|Bogotá", "Shared"])
        tags = read_tags(self.image(xmp=original))
        self.assertEqual(tags.as_dict(), {"keywords": ["Bogotá", "Shared"], "hierarchical": ["Places/Bogotá", "Shared"]})
        self.assertEqual(parse_xmp(encode_xmp(tags)), tags)
        self.assertNotIn(b"GPSLatitude", encode_xmp(tags))

    def test_lightroom_hierarchy_fallback(self):
        tags = parse_xmp(packet(["Beach"], lightroom=["Places|Beach"]))
        self.assertEqual(tags.paths, (("Places", "Beach"),))
        self.assertEqual(tags.keywords, ("Beach",))

    def test_digikam_hierarchy_wins_over_outdated_lightroom_hierarchy(self):
        tags = parse_xmp(packet(["Beach"], ["Places/Beach"], ["Old|Beach"]))
        self.assertEqual(tags.paths, (("Places", "Beach"),))

    def test_sidecar_precedence_and_explicit_empty_tags(self):
        path = self.image(xmp=packet(["Embedded"]))
        compatible = path.with_suffix(".xmp")
        extended = path.with_suffix(path.suffix + ".xmp")
        compatible.write_bytes(packet(["Compatible"]))
        self.assertEqual(read_tags(path).keywords, ("Compatible",))
        extended.write_bytes(packet(["Extended"]))
        self.assertEqual(read_tags(path).keywords, ("Extended",))
        extended.write_bytes(packet())
        self.assertEqual(read_tags(path), Tags())

    def test_symlink_sidecar_is_rejected(self):
        path = self.image()
        outside = self.root / "outside.xmp"
        outside.write_bytes(packet(["Outside"]))
        path.with_suffix(".xmp").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "symlink"):
            read_tags(path)

    def test_png_embedded_xmp(self):
        metadata = PngImagePlugin.PngInfo()
        metadata.add_itxt("XML:com.adobe.xmp", packet(["Café"]).decode())
        path = self.image("image.png", pnginfo=metadata)
        self.assertEqual(read_tags(path).keywords, ("Café",))

    def test_png_xmp_after_pixel_data_is_preserved(self):
        metadata = PngImagePlugin.PngInfo()
        metadata.add_itxt("XML:com.adobe.xmp", packet(["Late tag"]).decode())
        path = self.image("late.png", pnginfo=metadata)
        # Pillow writes standard text chunks before IDAT. Relocate the intact
        # iTXt chunk (including its CRC) before IEND to exercise late metadata.
        data = path.read_bytes()
        start = data.index(b"iTXt") - 4
        end = start + int.from_bytes(data[start:start + 4], "big") + 12
        chunk = data[start:end]
        remaining = data[:start] + data[end:]
        path.write_bytes(remaining[:-12] + chunk + remaining[-12:])
        with Image.open(path) as image:
            self.assertNotIn("XML:com.adobe.xmp", image.info)
        self.assertEqual(read_tags(path).keywords, ("Late tag",))

    def test_exif_windows_keywords(self):
        exif = Image.Exif()
        exif[40094] = "Café; Shared;Café\0".encode("utf-16-le")
        self.assertEqual(read_tags(self.image(exif=exif)).keywords, ("Café", "Shared"))

    def test_iptc_keywords_from_real_jpeg_app13_segment(self):
        path = self.image()
        iptc = b"\x1c\x01\x5a\x00\x03\x1b%G"
        for keyword in ("Café", "Shared", "Shared"):
            raw = keyword.encode("utf-8")
            iptc += b"\x1c\x02\x19" + len(raw).to_bytes(2, "big") + raw
        resource = b"Photoshop 3.0\0" + b"8BIM\x04\x04\0\0" + len(iptc).to_bytes(4, "big") + iptc
        resource += b"\0" * (len(iptc) % 2)
        original = path.read_bytes()
        path.write_bytes(original[:2] + b"\xff\xed" + (len(resource) + 2).to_bytes(2, "big") + resource + original[2:])
        self.assertEqual(read_tags(path).keywords, ("Café", "Shared"))

    def test_no_tags_remains_empty(self):
        self.assertEqual(read_tags(self.image()), Tags())
        self.assertEqual(encode_xmp(Tags()), b"")

    def test_bad_xmp_and_oversized_metadata_fail_without_truncation(self):
        for payload in (b"<broken>", b'<!DOCTYPE test [<!ENTITY value "tag">]><test/>', b"a" * (1024 * 1024 + 1)):
            with self.subTest(payload_length=len(payload)), self.assertRaises(ValueError):
                parse_xmp(payload)
        with self.assertRaisesRegex(ValueError, "no tags were truncated"):
            encode_xmp(normalized(["a" * 70000]))

    def test_collage_embeds_union_reports_tags_and_finalization_preserves_it(self):
        sources = [self.image("a.jpg", xmp=packet(["Bogotá", "Shared"], ["Places/Bogotá", "Shared"])),
                   self.image("b.jpg", xmp=packet(["Beach", "Shared"], lightroom=["Places|Beach", "Shared"])),
                   self.image("c.jpg", xmp=packet(["Café", "Shared", "A & B <C>"]))]
        originals = {path: file_hash(path) for path in sources}
        run = collage(self.settings, self.root / "runs")
        manifest = json.loads((run / "manifest.json").read_text())
        record = manifest["candidates"][0]
        expected = {"keywords": ["A & B <C>", "Beach", "Bogotá", "Café", "Shared"],
                    "hierarchical": ["A & B <C>", "Café", "Places/Beach", "Places/Bogotá", "Shared"]}
        self.assertEqual(record["tags"], expected)
        self.assertEqual(read_tags(Path(record["output"]["path"])).as_dict(), expected)
        with Image.open(record["output"]["path"]) as image:
            root = ET.fromstring(image.info["xmp"])
            items = root.findall('.//{http://www.digikam.org/ns/1.0/}TagsList/{http://www.w3.org/1999/02/22-rdf-syntax-ns#}Seq/{http://www.w3.org/1999/02/22-rdf-syntax-ns#}li')
            self.assertEqual([item.text for item in items], expected["hierarchical"])
            self.assertNotIn(b"GPSLatitude", image.info["xmp"])
        for source in record["sources"]:
            self.assertIn("tags", source)
        self.assertIn("Places/Bogotá", (run / "report.html").read_text())
        self.assertIn("A &amp; B &lt;C&gt;", (run / "report.html").read_text())
        self.assertEqual({path: file_hash(path) for path in sources}, originals)
        plan = finalize(self.settings, run / "manifest.json", None, self.root / "wallpapers", self.root / "archive",
                        all_candidates=True, apply=True)
        self.assertEqual(read_tags(Path(plan[0]["wallpaper"])).as_dict(), expected)
        self.assertEqual(file_hash(Path(plan[0]["wallpaper"])), record["output"]["sha256"])

    def test_bad_source_metadata_does_not_generate_untagged_wallpaper(self):
        sources = [self.image(f"{index}.jpg", xmp=b"<broken>") for index in range(3)]
        with self.assertRaisesRegex(ValueError, "invalid XMP"):
            collage(self.settings, self.root / "runs")
        self.assertFalse(list((self.root / "runs").glob("*/wallpapers/*.jpg")))
        self.assertTrue(all(path.exists() for path in sources))


if __name__ == "__main__":
    unittest.main()
