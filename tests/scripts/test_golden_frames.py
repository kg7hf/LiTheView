# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Tests for tools/golden_frames.py. Run: python -m unittest discover -s tests/scripts -v"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "tools"))

import golden_frames as gate  # noqa: E402

REFERENCE = REPOSITORY / "tests" / "golden-frames"


def quiet_approve(*arguments) -> int:
    """gate.approve with its messages kept out of the test output."""
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return gate.approve(*arguments)


def gradient(width: int = 6, height: int = 4) -> "gate.Image":
    data = bytearray()
    for y in range(height):
        for x in range(width):
            data += bytes(((x * 40) & 255, (y * 60) & 255, ((x + y) * 20) & 255))
    return gate.Image(width, height, bytes(data))


def with_pixel(image: "gate.Image", x: int, y: int, rgb) -> "gate.Image":
    data = bytearray(image.pixels)
    offset = (y * image.width + x) * 3
    data[offset : offset + 3] = bytes(rgb)
    return gate.Image(image.width, image.height, bytes(data))


class Folder(unittest.TestCase):
    def setUp(self) -> None:
        self.holder = tempfile.TemporaryDirectory()
        self.addCleanup(self.holder.cleanup)
        self.reference = Path(self.holder.name) / "reference"
        self.work = Path(self.holder.name) / "work"
        self.reference.mkdir()
        gate.save_manifest(self.reference, {})

    def approve(self, name: str, image: "gate.Image", reason: str = "first image") -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CI", None)
            os.environ.pop("GITHUB_ACTIONS", None)
            self.assertEqual(0, quiet_approve([name], reason, {name: image}, self.reference))


class PngRoundTrip(unittest.TestCase):
    def test_png_round_trip_keeps_every_pixel(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x.png"
            image = gradient(37, 11)
            gate.write_png(path, image)
            self.assertEqual(image.pixels, gate.read_png(path).pixels)

    def test_reader_handles_every_row_filter(self) -> None:
        image = gradient(5, 5)
        stride = image.width * 3
        raw = bytearray()
        previous = bytes(stride)
        for y in range(image.height):
            row = image.pixels[y * stride : (y + 1) * stride]
            kind = y % 5
            raw.append(kind)
            for i in range(stride):
                left = row[i - 3] if i >= 3 else 0
                above = previous[i]
                corner = previous[i - 3] if i >= 3 else 0
                predictor = (0, left, above, (left + above) >> 1, gate.paeth(left, above, corner))[kind]
                raw.append((row[i] - predictor) & 255)
            previous = row
        self.assertEqual(image.pixels, gate.unfilter(bytes(raw), image.width, image.height))


class Comparison(Folder):
    def test_identical_frames_pass(self) -> None:
        image = gradient()
        self.approve("a", image)
        self.assertEqual([], gate.check({"a": image}, self.reference, self.work))

    def test_one_pixel_of_difference_fails_and_is_reported(self) -> None:
        image = gradient()
        self.approve("a", image)
        changed = with_pixel(image, 3, 2, (1, 2, 3))
        findings = gate.check({"a": changed}, self.reference, self.work)
        self.assertEqual(1, len(findings))
        self.assertIn("1 pixel(s) differ", findings[0])
        self.assertIn("(3,2)", findings[0])
        self.assertTrue((self.work / "a.actual.png").exists())
        self.assertTrue((self.work / "a.diff.png").exists())

    def test_one_bit_of_one_channel_fails(self) -> None:
        image = gradient()
        self.approve("a", image)
        offset = (1 * image.width + 1) * 3
        data = bytearray(image.pixels)
        data[offset + 1] ^= 1
        findings = gate.check({"a": gate.Image(image.width, image.height, bytes(data))}, self.reference, self.work)
        self.assertEqual(1, len(findings))

    def test_wrong_size_fails(self) -> None:
        self.approve("a", gradient(6, 4))
        findings = gate.check({"a": gradient(7, 4)}, self.reference, self.work)
        self.assertTrue(any("size 7x4" in finding for finding in findings))

    def test_a_frame_without_a_reference_fails(self) -> None:
        findings = gate.check({"new": gradient()}, self.reference, self.work)
        self.assertTrue(any("no reference image" in finding for finding in findings))

    def test_a_reference_without_a_frame_fails(self) -> None:
        self.approve("a", gradient())
        findings = gate.check({}, self.reference, self.work)
        self.assertTrue(any("has no frame" in finding for finding in findings))

    def test_an_image_changed_without_its_manifest_row_fails(self) -> None:
        image = gradient()
        self.approve("a", image)
        gate.write_png(self.reference / "a.png", with_pixel(image, 0, 0, (9, 9, 9)))
        findings = gate.check({"a": with_pixel(image, 0, 0, (9, 9, 9))}, self.reference, self.work)
        self.assertTrue(any("does not match its manifest row" in finding for finding in findings))

    def test_a_manifest_row_without_a_reason_fails(self) -> None:
        image = gradient()
        self.approve("a", image)
        manifest = gate.load_manifest(self.reference)
        manifest["a"]["reason"] = " "
        gate.save_manifest(self.reference, manifest)
        findings = gate.check({"a": image}, self.reference, self.work)
        self.assertTrue(any("no reason" in finding for finding in findings))

    def test_a_manifest_row_without_an_image_fails(self) -> None:
        gate.save_manifest(self.reference, {"ghost": {"width": 1, "height": 1, "pixelSha256": "0", "reason": "x"}})
        findings = gate.check({}, self.reference, self.work)
        self.assertTrue(any("manifest row without an image" in finding for finding in findings))


class Approval(Folder):
    def test_approval_refuses_in_ci(self) -> None:
        for variable in ("CI", "GITHUB_ACTIONS"):
            with mock.patch.dict(os.environ, {variable: "true"}):
                self.assertEqual(2, quiet_approve(["a"], "reason", {"a": gradient()}, self.reference))
        self.assertEqual([], list(self.reference.glob("*.png")))

    def test_approval_needs_a_reason(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CI", None)
            os.environ.pop("GITHUB_ACTIONS", None)
            self.assertEqual(2, quiet_approve(["a"], "  ", {"a": gradient()}, self.reference))
        self.assertEqual([], list(self.reference.glob("*.png")))

    def test_approval_of_an_unknown_frame_changes_nothing(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CI", None)
            os.environ.pop("GITHUB_ACTIONS", None)
            self.assertEqual(2, quiet_approve(["nope"], "reason", {"a": gradient()}, self.reference))
        self.assertEqual({}, gate.load_manifest(self.reference))

    def test_approval_writes_image_and_row_that_then_pass(self) -> None:
        image = gradient()
        self.approve("a", image, "text moved two pixels")
        self.assertEqual("text moved two pixels", gate.load_manifest(self.reference)["a"]["reason"])
        self.assertEqual([], gate.check({"a": image}, self.reference, self.work))


class CommittedImages(unittest.TestCase):
    """The committed reference images agree with the manifest, with no render program needed."""

    def test_every_committed_image_matches_its_manifest_row(self) -> None:
        manifest = gate.load_manifest(REFERENCE)
        names = sorted(path.stem for path in REFERENCE.glob("*.png"))
        self.assertEqual(sorted(manifest), names)
        self.assertGreaterEqual(len(names), 12)
        for name in names:
            image = gate.read_png(REFERENCE / f"{name}.png")
            row = manifest[name]
            self.assertEqual(image.digest(), row["pixelSha256"], name)
            self.assertEqual((image.width, image.height), (row["width"], row["height"]), name)
            self.assertTrue(str(row["reason"]).strip(), name)


if __name__ == "__main__":
    unittest.main()
