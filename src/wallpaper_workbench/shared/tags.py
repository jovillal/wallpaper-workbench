"""Read digiKam-compatible keywords and write a fresh tag-only XMP packet."""

from dataclasses import dataclass
from pathlib import Path
import warnings
from xml.etree import ElementTree as ET

from PIL import Image, IptcImagePlugin


NS = {
    "x": "adobe:ns:meta/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "digiKam": "http://www.digikam.org/ns/1.0/",
    "lr": "http://ns.adobe.com/lightroom/1.0/",
}
MAX_XMP_BYTES = 1024 * 1024


def qualified(prefix: str, name: str) -> str:
    return f"{{{NS[prefix]}}}{name}"


@dataclass(frozen=True)
class Tags:
    keywords: tuple[str, ...] = ()
    paths: tuple[tuple[str, ...], ...] = ()

    def as_dict(self) -> dict:
        return {"keywords": list(self.keywords), "hierarchical": ["/".join(path) for path in self.paths]}


def normalized(keywords=(), paths=()) -> Tags:
    paths = {tuple(path) for path in paths}
    keywords = {value.strip() for value in keywords if value.strip()}
    represented = {form for path in paths for form in (path[-1], "/".join(path), "|".join(path))}
    # A leaf keyword should not create an extra root tag beside its hierarchy.
    paths.update((value,) for value in keywords - represented)
    keywords.update(path[-1] for path in paths)
    return Tags(tuple(sorted(keywords)), tuple(sorted(paths)))


def merge_tags(collection) -> Tags:
    collection = tuple(collection)
    return normalized((keyword for tags in collection for keyword in tags.keywords),
                      (path for tags in collection for path in tags.paths))


def parse_xmp(payload: bytes | str) -> Tags:
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    if len(payload) > MAX_XMP_BYTES:
        raise ValueError("XMP metadata exceeds the 1 MiB reading limit")
    declarations = payload.replace(b"\x00", b"").upper()
    if b"<!DOCTYPE" in declarations or b"<!ENTITY" in declarations:
        raise ValueError("XMP declarations and entities are not supported")
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as error:
        raise ValueError(f"Cannot preserve tags from invalid XMP: {error}") from error

    def values(prefix, name):
        key = qualified(prefix, name)
        result = []
        for node in root.iter():
            if node.tag == key:
                entries = node.findall(f".//{qualified('rdf', 'li')}")
                if entries:
                    result.extend(entry.text.strip() for entry in entries if entry.text and entry.text.strip())
                elif node.text and node.text.strip():
                    result.append(node.text.strip())
            if key in node.attrib and node.attrib[key].strip():
                result.append(node.attrib[key].strip())
        return result

    digikam = values("digiKam", "TagsList")
    lightroom = values("lr", "hierarchicalSubject")
    # digiKam's own paths are authoritative when present. Other keyword
    # fields may contain the same leaf names or an outdated hierarchy.
    raw_paths, separator = (digikam, "/") if digikam else (lightroom, "|")
    paths = []
    for raw in raw_paths:
        parts = tuple(part.strip() for part in raw.split(separator))
        if not all(parts):
            raise ValueError("Cannot preserve a tag hierarchy with empty components")
        paths.append(parts)
    return normalized(values("dc", "subject"), paths)


def read_tags(path: Path) -> Tags:
    # Prefer digiKam's unambiguous image.ext.xmp name over image.xmp.
    for sidecar in (path.with_suffix(path.suffix + ".xmp"), path.with_suffix(".xmp")):
        if sidecar.is_symlink():
            raise ValueError(f"Tag sidecar must not be a symlink: {sidecar}")
        if sidecar.exists():
            with sidecar.open("rb") as stream:
                return parse_xmp(stream.read(MAX_XMP_BYTES + 1))

    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path) as image:
            # PNG permits text metadata after pixel data; opening its header
            # alone would silently miss those tags.
            if image.format == "PNG":
                image.load()
            xmp = image.info.get("xmp") or image.info.get("XML:com.adobe.xmp")
            if not xmp and image.format == "TIFF":
                xmp = image.tag_v2.get(700)
            tags = parse_xmp(xmp) if xmp else Tags()
            iptc = IptcImagePlugin.getiptcinfo(image) or {}
            raw_keywords = iptc.get((2, 25), [])
            if isinstance(raw_keywords, bytes):
                raw_keywords = [raw_keywords]
            keywords = []
            for raw in raw_keywords:
                try:
                    keywords.append(raw.decode("utf-8"))
                except UnicodeDecodeError:
                    keywords.append(raw.decode("latin-1"))
            windows_keywords = image.getexif().get(40094)
            if windows_keywords:
                try:
                    text = bytes(windows_keywords).decode("utf-16-le").rstrip("\x00")
                except (UnicodeDecodeError, ValueError, TypeError) as error:
                    raise ValueError("Cannot preserve invalid EXIF XPKeywords") from error
                keywords.extend(text.split(";"))
    return normalized((*tags.keywords, *keywords), tags.paths)


def encode_xmp(tags: Tags) -> bytes:
    if not tags.keywords and not tags.paths:
        return b""
    for prefix, uri in NS.items():
        ET.register_namespace(prefix, uri)
    root = ET.Element(qualified("x", "xmpmeta"))
    rdf = ET.SubElement(root, qualified("rdf", "RDF"))
    description = ET.SubElement(rdf, qualified("rdf", "Description"), {qualified("rdf", "about"): ""})
    fields = [("dc", "subject", "Bag", tags.keywords),
              ("digiKam", "TagsList", "Seq", ["/".join(path) for path in tags.paths]),
              ("lr", "hierarchicalSubject", "Bag", ["|".join(path) for path in tags.paths])]
    for prefix, name, container, values in fields:
        field = ET.SubElement(description, qualified(prefix, name))
        bag = ET.SubElement(field, qualified("rdf", container))
        for value in values:
            ET.SubElement(bag, qualified("rdf", "li")).text = value
    payload = ET.tostring(root, encoding="utf-8")
    # JPEG's standard XMP APP1 segment cannot hold a larger payload.
    if len(payload) > 65504:
        raise ValueError("Merged tags exceed JPEG's XMP size limit; no tags were truncated")
    # Reject invalid XML characters before creating an output file.
    parse_xmp(payload)
    return payload
