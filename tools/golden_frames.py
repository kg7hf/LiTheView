# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Compare the frames litheview_golden_frames_render writes with the committed reference images.

Every frame must equal its reference image in every pixel; one pixel of difference fails the test.
The reference images are PNG files in tests/golden-frames, and tests/golden-frames/manifest.json
holds, for each one, its size, the SHA-256 of its decoded pixels and the reason it last changed. The
test fails when

* a frame differs from its reference image (the failure names the number of pixels, the box that
  holds them and the first few; the actual frame and a difference image are written to --work),
* a frame has no reference image, or a reference image has no frame, or a manifest row has no image,
* a reference image does not match its manifest row (so changing an image means editing its row,
  in the same change, and a reviewer sees the reason).

This script never writes into the reference folder unless it is run with --approve by hand. --approve
refuses to run when the CI environment variable or GITHUB_ACTIONS is set, and a test never passes it.

Usage:
  python tools/golden_frames.py --render EXE --reference DIR --work DIR
  python tools/golden_frames.py --render EXE --reference DIR --work DIR --approve NAME... --reason TEXT
Exit codes: 0 every frame matches, 1 a difference or a bookkeeping failure, 2 tool problem.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

MANIFEST_NAME = "manifest.json"
MANIFEST_FORMAT = 1
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
FIRST_PIXELS_SHOWN = 5


class ToolError(Exception):
    """A frame or image cannot be read, or the render program cannot be run (exit 2)."""


class Image:
    """A width by height image of 8-bit RGB pixels, row by row."""

    def __init__(self, width: int, height: int, pixels: bytes) -> None:
        if width <= 0 or height <= 0 or len(pixels) != width * height * 3:
            raise ToolError(f"an image of {width}x{height} needs {width * height * 3} bytes, got {len(pixels)}")
        self.width = width
        self.height = height
        self.pixels = pixels

    def pixel(self, x: int, y: int) -> Tuple[int, int, int]:
        offset = (y * self.width + x) * 3
        return (self.pixels[offset], self.pixels[offset + 1], self.pixels[offset + 2])

    def digest(self) -> str:
        return hashlib.sha256(self.pixels).hexdigest()


def read_ppm(path: Path) -> Image:
    data = path.read_bytes()
    parts = data.split(b"\n", 3)
    if len(parts) != 4 or parts[0] != b"P6" or parts[2] != b"255":
        raise ToolError(f"{path}: not a binary 8-bit PPM")
    try:
        width, height = (int(item) for item in parts[1].split())
    except ValueError as error:
        raise ToolError(f"{path}: bad PPM size line") from error
    return Image(width, height, parts[3])


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def write_png(path: Path, image: Image) -> None:
    rows = b"".join(b"\x00" + image.pixels[y * image.width * 3 : (y + 1) * image.width * 3] for y in range(image.height))
    header = struct.pack(">IIBBBBB", image.width, image.height, 8, 2, 0, 0, 0)
    path.write_bytes(
        PNG_SIGNATURE + png_chunk(b"IHDR", header) + png_chunk(b"IDAT", zlib.compress(rows, 9)) + png_chunk(b"IEND", b"")
    )


def paeth(left: int, above: int, corner: int) -> int:
    estimate = left + above - corner
    distances = (abs(estimate - left), abs(estimate - above), abs(estimate - corner))
    return (left, above, corner)[distances.index(min(distances))]


def unfilter(raw: bytes, width: int, height: int) -> bytes:
    stride = width * 3
    if len(raw) != height * (stride + 1):
        raise ToolError("the PNG data has the wrong length")
    out = bytearray()
    previous = bytearray(stride)
    for y in range(height):
        kind = raw[y * (stride + 1)]
        row = bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        for i in range(stride):
            left = row[i - 3] if i >= 3 else 0
            above = previous[i]
            corner = previous[i - 3] if i >= 3 else 0
            if kind == 1:
                row[i] = (row[i] + left) & 255
            elif kind == 2:
                row[i] = (row[i] + above) & 255
            elif kind == 3:
                row[i] = (row[i] + ((left + above) >> 1)) & 255
            elif kind == 4:
                row[i] = (row[i] + paeth(left, above, corner)) & 255
            elif kind != 0:
                raise ToolError(f"unknown PNG filter {kind}")
        out += row
        previous = row
    return bytes(out)


def read_png(path: Path) -> Image:
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        raise ToolError(f"{path}: not a PNG file")
    position = len(PNG_SIGNATURE)
    header: Optional[Tuple[int, int, int, int, int]] = None
    compressed = b""
    while position + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[position : position + 8])
        payload = data[position + 8 : position + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color, _compression, _filter, interlace = struct.unpack(">IIBBBBB", payload)
            header = (width, height, depth, color, interlace)
        elif kind == b"IDAT":
            compressed += payload
        elif kind == b"IEND":
            break
        position += 12 + length
    if header is None or header[2] != 8 or header[3] != 2 or header[4] != 0:
        raise ToolError(f"{path}: only 8-bit RGB PNG files without interlacing are read")
    return Image(header[0], header[1], unfilter(zlib.decompress(compressed), header[0], header[1]))


def difference(expected: Image, actual: Image) -> Tuple[int, Optional[Tuple[int, int, int, int]], List[str]]:
    """The number of differing pixels, the box holding them and a few of them, in text."""
    count = 0
    box: Optional[Tuple[int, int, int, int]] = None
    shown: List[str] = []
    for y in range(expected.height):
        for x in range(expected.width):
            want, got = expected.pixel(x, y), actual.pixel(x, y)
            if want == got:
                continue
            count += 1
            box = (x, y, x, y) if box is None else (min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y))
            if len(shown) < FIRST_PIXELS_SHOWN:
                shown.append(f"({x},{y}) expected #{want[0]:02x}{want[1]:02x}{want[2]:02x} got #{got[0]:02x}{got[1]:02x}{got[2]:02x}")
    return count, box, shown


def difference_image(expected: Image, actual: Image) -> Image:
    """The expected frame dimmed, with every differing pixel in red."""
    out = bytearray()
    for y in range(expected.height):
        for x in range(expected.width):
            want = expected.pixel(x, y)
            if want == actual.pixel(x, y):
                out += bytes(channel // 3 for channel in want)
            else:
                out += b"\xff\x00\x00"
    return Image(expected.width, expected.height, bytes(out))


def load_manifest(folder: Path) -> Dict[str, Dict[str, object]]:
    path = folder / MANIFEST_NAME
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ToolError(f"cannot read {path}: {error}") from error
    if not isinstance(document, dict) or document.get("format") != MANIFEST_FORMAT or not isinstance(document.get("frames"), dict):
        raise ToolError(f"{path}: expected an object with format {MANIFEST_FORMAT} and a frames object")
    return document["frames"]


def save_manifest(folder: Path, frames: Dict[str, Dict[str, object]]) -> None:
    document = {"format": MANIFEST_FORMAT, "frames": {name: frames[name] for name in sorted(frames)}}
    (folder / MANIFEST_NAME).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")


def render(executable: Path, work: Path) -> Dict[str, Image]:
    work.mkdir(parents=True, exist_ok=True)
    for stale in work.glob("*.ppm"):
        stale.unlink()
    try:
        result = subprocess.run([str(executable), str(work)], capture_output=True, text=True, check=False)
    except OSError as error:
        raise ToolError(f"cannot run {executable}: {error}") from error
    if result.returncode != 0:
        raise ToolError(f"{executable.name} exited {result.returncode}: {result.stdout.strip()} {result.stderr.strip()}")
    return {path.stem: read_ppm(path) for path in sorted(work.glob("*.ppm"))}


def check(frames: Dict[str, Image], reference: Path, work: Path) -> List[str]:
    """Every finding; an empty list means each frame equals its reference image and the books agree."""
    findings: List[str] = []
    manifest = load_manifest(reference)
    images = {path.stem: path for path in sorted(reference.glob("*.png"))}
    for name in sorted(set(frames) - set(images)):
        findings.append(f"{name}: a frame was rendered but there is no reference image {name}.png; approve it (docs/GOLDEN_FRAMES.md)")
    for name in sorted(set(images) - set(frames)):
        findings.append(f"{name}: reference image {name}.png has no frame; remove it and its manifest row, or restore the scene")
    for name in sorted(set(manifest) - set(images)):
        findings.append(f"{name}: manifest row without an image")
    for name in sorted(set(images) - set(manifest)):
        findings.append(f"{name}: image without a manifest row")
    for name in sorted(set(frames) & set(images)):
        try:
            expected = read_png(images[name])
        except (ToolError, zlib.error, struct.error) as error:
            findings.append(f"{name}: cannot read {images[name].name}: {error}")
            continue
        row = manifest.get(name)
        if row is not None:
            if row.get("pixelSha256") != expected.digest() or row.get("width") != expected.width or row.get("height") != expected.height:
                findings.append(
                    f"{name}: {images[name].name} does not match its manifest row (size {expected.width}x{expected.height}, "
                    f"pixel SHA-256 {expected.digest()}); an image changes together with its row"
                )
            if not str(row.get("reason", "")).strip():
                findings.append(f"{name}: the manifest row has no reason")
        actual = frames[name]
        if (expected.width, expected.height) != (actual.width, actual.height):
            findings.append(f"{name}: size {actual.width}x{actual.height}, the reference image is {expected.width}x{expected.height}")
            continue
        count, box, shown = difference(expected, actual)
        if count:
            work.mkdir(parents=True, exist_ok=True)
            write_png(work / f"{name}.actual.png", actual)
            write_png(work / f"{name}.diff.png", difference_image(expected, actual))
            findings.append(
                f"{name}: {count} pixel(s) differ, inside x {box[0]}..{box[2]} y {box[1]}..{box[3]}: " + "; ".join(shown)
                + f"; see {work / (name + '.actual.png')} and {work / (name + '.diff.png')}"
            )
    return findings


def approve(names: Sequence[str], reason: str, frames: Dict[str, Image], reference: Path) -> int:
    if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
        print("error: --approve does not run in CI: a reference image is changed by a person, with a reason", file=sys.stderr)
        return 2
    if not reason.strip():
        print("error: --approve needs --reason, the visible reason the image changes", file=sys.stderr)
        return 2
    unknown = [name for name in names if name not in frames]
    if unknown:
        print(f"error: no such frame: {', '.join(unknown)} (frames: {', '.join(sorted(frames))})", file=sys.stderr)
        return 2
    manifest = load_manifest(reference)
    for name in names:
        image = frames[name]
        path = reference / f"{name}.png"
        if path.exists() and manifest.get(name, {}).get("pixelSha256") == image.digest():
            print(f"{name}: unchanged, nothing to approve")
            continue
        write_png(path, image)
        manifest[name] = {"width": image.width, "height": image.height, "pixelSha256": image.digest(), "reason": reason.strip()}
        print(f"{name}: approved ({image.width}x{image.height}); review {path} and the manifest row in the diff")
    save_manifest(reference, manifest)
    return 0


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--render", required=True, help="the litheview_golden_frames_render executable")
    parser.add_argument("--reference", required=True, help="the folder of reference images and manifest.json")
    parser.add_argument("--work", required=True, help="where the frames, the actual images and the difference images go")
    parser.add_argument("--approve", nargs="+", metavar="NAME", help="write these frames as the new reference images (by hand only)")
    parser.add_argument("--reason", default="", help="the visible reason for --approve")
    arguments = parser.parse_args(argv)
    reference, work = Path(arguments.reference), Path(arguments.work)
    try:
        frames = render(Path(arguments.render), work)
        if arguments.approve:
            return approve(arguments.approve, arguments.reason, frames, reference)
        findings = check(frames, reference, work)
    except (ToolError, zlib.error, struct.error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    for finding in findings:
        print(f"FAIL: {finding}")
    if findings:
        print(f"golden frames: {len(findings)} finding(s)")
        return 1
    print(f"golden frames: {len(frames)} frames equal their reference images, pixel for pixel")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
