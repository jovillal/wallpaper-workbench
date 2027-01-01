"""Behavior checks using synthetic images and isolated temporary directories."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from itertools import combinations
import json
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from wallpaper_workbench.cli import main
from wallpaper_workbench.collage.workflow import collage, groups, layout, SearchState
from wallpaper_workbench.finalize.workflow import finalize
from wallpaper_workbench.selection.workflow import select
from wallpaper_workbench.shared.config import load_settings, read_env, Settings
from wallpaper_workbench.shared.files import file_hash, move_verified, write_json
from wallpaper_workbench.shared.images import crop_fraction, inspect, scan


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        self.runs = self.root / "runs"
        self.destination = self.root / "wallpapers"
        self.archive = self.root / "archive"
        self.settings = Settings(self.source, width=192, height=108)

    def image(self, name, size, color="red"):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with Image.new("RGB", size, color) as image:
            image.save(path)
        return path

    def portraits(self, count=3):
        return [self.image(f"portrait{index}.png", (80, 135), color)
                for index, color in enumerate((["red", "green", "blue"] * count)[:count])]

    def generate(self):
        self.portraits()
        run = collage(self.settings, self.runs)
        return run, json.loads((run / "manifest.json").read_text())

    def finish(self, run, **kwargs):
        return finalize(self.settings, run / "manifest.json", ["c0001"], self.destination, self.archive, **kwargs)

    def test_config_precedence_and_relative_paths(self):
        config = self.root / ".env"
        config.write_text('WALLPAPER_SOURCE_DIR="source"\nWALLPAPER_RECURSIVE=true\nWALLPAPER_WIDTH=800\n')
        args = argparse.Namespace(config=str(config), source=None, recursive=False, width=1920, height=None, max_crop=None)
        settings = load_settings(args, {"WALLPAPER_WIDTH": "1024", "WALLPAPER_HEIGHT": "1080"})
        self.assertEqual(settings.source, self.source)
        self.assertFalse(settings.recursive)
        self.assertEqual((settings.width, settings.height), (1920, 1080))
        self.assertEqual(settings.max_crop, 0.1)

    def test_dotenv_is_data_not_shell(self):
        config = self.root / ".env"
        config.write_text('VALUE="$(touch should-not-exist)" # comment\nOTHER="${HOME}"\n')
        self.assertEqual(read_env(config), {"VALUE": "$(touch should-not-exist)", "OTHER": "${HOME}"})
        self.assertFalse((self.root / "should-not-exist").exists())

    def test_invalid_configuration_fails(self):
        config = self.root / ".env"
        config.write_text(f'WALLPAPER_SOURCE_DIR="{self.source}"\nWALLPAPER_RECURSIVE=perhaps\n')
        args = argparse.Namespace(config=str(config), source=None, recursive=None)
        with self.assertRaisesRegex(ValueError, "true or false"):
            load_settings(args, {})

    def test_scan_is_nonrecursive_skips_symlinks_and_reports_corruption(self):
        self.image("top.png", (192, 108))
        self.image("nested/child.png", (192, 108))
        (self.source / "broken.jpg").write_bytes(b"not an image")
        (self.source / "linked.png").symlink_to(self.source / "top.png")
        images, errors = scan(self.source, False)
        self.assertEqual(len(images), 1)
        self.assertEqual(len(errors), 1)
        self.assertEqual(len(scan(self.source, True)[0]), 2)

    def test_exif_orientation(self):
        path = self.source / "rotated.jpg"
        with Image.new("RGB", (80, 135)) as image:
            exif = Image.Exif()
            exif[274] = 6
            image.save(path, exif=exif)
        info = inspect(path)
        self.assertEqual((info["width"], info["height"]), (135, 80))

    def test_selection_threshold_resolution_and_apply(self):
        selected = self.image("suitable.png", (192, 120))  # Exactly 10% cropped.
        self.image("wide.png", (300, 108))
        self.image("small.png", (96, 54))
        self.image("portrait.png", (80, 135))
        run = select(self.settings, self.runs, self.destination)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertEqual(len(manifest["candidates"]), 1)
        self.assertEqual(len(manifest["skipped"]), 3)
        self.assertTrue(selected.exists())
        self.assertFalse(self.destination.exists())
        applied = select(self.settings, self.runs, self.destination, True)
        record = json.loads((applied / "manifest.json").read_text())["candidates"][0]
        self.assertFalse(selected.exists())
        self.assertEqual(file_hash(Path(record["output"]["path"])), record["output"]["sha256"])

    def test_area_crop_metric(self):
        self.assertAlmostEqual(crop_fraction(192, 120, 192, 108), 0.1)
        self.assertAlmostEqual(crop_fraction(192, 108, 192, 108), 0)

    def test_collage_geometry_report_and_originals(self):
        run, manifest = self.generate()
        self.assertEqual(len(manifest["candidates"]), 1)
        record = manifest["candidates"][0]
        with Image.open(record["output"]["path"]) as image:
            self.assertEqual(image.size, (192, 108))
            self.assertGreater(image.getpixel((10, 54))[0], 240)
            self.assertGreater(image.getpixel((180, 54))[2], 240)
        for source in record["sources"]:
            self.assertEqual(file_hash(Path(source["path"])), source["sha256"])
            self.assertIn(source["path"], (run / "report.html").read_text())
        self.assertIn("data:image/jpeg;base64,", (run / "report.html").read_text())

    def test_wallpaper_filenames_are_unique_across_runs_and_within_each_run(self):
        self.portraits(6)
        names = []
        for _ in range(2):
            run = collage(self.settings, self.runs)
            manifest = json.loads((run / "manifest.json").read_text())
            self.assertEqual([record["id"] for record in manifest["candidates"]], ["c0001", "c0002"])
            for record in manifest["candidates"]:
                name = Path(record["output"]["path"]).name
                self.assertEqual(name, f'{manifest["run_id"]}_{record["id"]}.jpg')
                self.assertIn(name, (run / "report.html").read_text())
                names.append(name)
        self.assertEqual(len(set(names)), 4)

    def test_finalize_preserves_unique_wallpaper_filename(self):
        run, manifest = self.generate()
        output = Path(manifest["candidates"][0]["output"]["path"])
        plan = self.finish(run, apply=True)
        self.assertEqual(Path(plan[0]["wallpaper"]).name, output.name)
        self.assertTrue(Path(plan[0]["wallpaper"]).is_file())
        self.finish(run, apply=True)

    def test_legacy_wallpaper_names_and_journals_remain_usable(self):
        run, manifest = self.generate()
        record = manifest["candidates"][0]
        old_path = Path(record["output"]["path"])
        legacy_path = old_path.with_name("c0001.jpg")
        old_path.rename(legacy_path)
        record["output"]["path"] = str(legacy_path)
        write_json(run / "manifest.json", manifest)
        plan = self.finish(run, apply=True)
        self.assertEqual(Path(plan[0]["wallpaper"]).name, "c0001.jpg")
        self.assertTrue(Path(plan[0]["wallpaper"]).is_file())
        self.finish(run, apply=True)

    def test_wallpaper_filename_cannot_claim_another_run(self):
        run, manifest = self.generate()
        output = manifest["candidates"][0]["output"]
        output["path"] = str(Path(output["path"]).with_name("other-run_c0001.jpg"))
        write_json(run / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "must match the candidate"):
            self.finish(run, apply=True)
        self.assertEqual(len(list(self.source.iterdir())), 3)

    def test_default_output_is_full_hd(self):
        for index in range(3):
            self.image(f"large{index}.png", (800, 1350))
        run = collage(Settings(self.source), self.runs)
        record = json.loads((run / "manifest.json").read_text())["candidates"][0]
        with Image.open(record["output"]["path"]) as image:
            self.assertEqual(image.size, (1920, 1080))

    def test_collage_no_upscaling_and_no_source_reuse(self):
        self.assertIsNone(layout([{"width": 8, "height": 13}] * 3, self.settings))
        self.portraits(6)
        run = collage(self.settings, self.runs)
        records = json.loads((run / "manifest.json").read_text())["candidates"]
        paths = [source["path"] for record in records for source in record["sources"]]
        self.assertEqual(len(records), 2)
        self.assertEqual(len(set(paths)), 6)

    def test_landscape_and_portrait_are_downsized_without_rotation(self):
        landscape = self.image("a-landscape.png", (240, 216), "red")
        portrait = self.image("b-portrait.png", (144, 216), "green")
        for path, bottom in ((landscape, "blue"), (portrait, "yellow")):
            with Image.open(path) as image:
                image.paste(bottom, (0, image.height // 2, image.width, image.height))
                image.save(path)
        hashes = {path: file_hash(path) for path in (landscape, portrait)}
        run = collage(self.settings, self.runs)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertEqual(len(manifest["candidates"]), 1)
        record = manifest["candidates"][0]
        self.assertEqual(record["layout"]["height"], 108)
        self.assertEqual(record["layout"]["widths"], [120, 72])
        self.assertEqual(record["crop_fraction"], 0)
        self.assertFalse(manifest["skipped"])
        with Image.open(record["output"]["path"]) as output:
            self.assertEqual(output.size, (192, 108))
            red, blue = output.getpixel((30, 10)), output.getpixel((30, 98))
            green, yellow = output.getpixel((170, 10)), output.getpixel((170, 98))
            self.assertGreater(red[0], 240)
            self.assertLess(red[2], 10)
            self.assertGreater(blue[2], 240)
            self.assertLess(blue[0], 10)
            self.assertGreater(green[1], 110)
            self.assertLess(green[0], 10)
            self.assertGreater(yellow[0], 240)
            self.assertGreater(yellow[1], 240)
        self.assertEqual({path: file_hash(path) for path in (landscape, portrait)}, hashes)

    def test_square_can_pair_with_portrait(self):
        square = self.image("a-square.png", (216, 216))
        portrait = self.image("b-portrait.png", (168, 216))
        run = collage(self.settings, self.runs)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertEqual(len(manifest["candidates"]), 1)
        record = manifest["candidates"][0]
        self.assertEqual({source["path"] for source in record["sources"]}, {str(square), str(portrait)})
        self.assertEqual(record["layout"]["widths"], [108, 84])
        self.assertEqual(record["crop_fraction"], 0)

    def test_nonportrait_combinations_still_respect_crop_limit(self):
        self.image("a-square.png", (216, 216))
        self.image("b-square.png", (216, 216))
        run = collage(self.settings, self.runs)
        manifest = json.loads((run / "manifest.json").read_text())
        # Two squares need 11.11% cropping, beyond the configured 10%.
        self.assertFalse(manifest["candidates"])
        self.assertEqual(len(manifest["skipped"]), 2)
        for skipped in manifest["skipped"]:
            self.assertIn("crop/resolution limits", skipped["reason"])
            self.assertNotEqual(skipped["reason"], "Not portrait")

    def test_mixed_orientations_still_reject_upscaling(self):
        self.image("a-landscape.png", (60, 54))
        self.image("b-portrait.png", (144, 216))
        run = collage(self.settings, self.runs)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertFalse(manifest["candidates"])
        self.assertEqual(len(manifest["skipped"]), 2)

    def test_collage_limits_output_and_source_inspection(self):
        self.portraits(12)
        with patch("wallpaper_workbench.shared.images.inspect", wraps=inspect) as inspected:
            run = collage(self.settings, self.runs, max_candidates=1, max_images=6)
        self.assertEqual(inspected.call_count, 6)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertEqual(len(manifest["candidates"]), 1)
        self.assertEqual(len(list((run / "wallpapers").glob("*.jpg"))), 1)
        self.assertEqual(len(list(self.source.iterdir())), 12)
        self.assertEqual(manifest["limits"], {"max_candidates": 1, "max_images": 6})
        self.assertIn("only part of the collection", (run / "report.html").read_text())
        self.finish(run, apply=True)
        self.assertEqual(len(list(self.source.iterdir())), 9)

    def test_default_collage_output_batch_is_ten(self):
        self.portraits(33)
        run = collage(self.settings, self.runs)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertEqual(len(manifest["candidates"]), 10)

    def test_default_collage_input_batch_is_one_hundred(self):
        for index in range(101):
            self.image(f"landscape{index:03}.png", (192, 108))
        with patch("wallpaper_workbench.shared.images.inspect", wraps=inspect) as inspected:
            run = collage(self.settings, self.runs)
        self.assertEqual(inspected.call_count, 100)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertEqual(len(manifest["skipped"]), 100)

    def test_scan_input_limit_includes_corrupt_images(self):
        (self.source / "000-broken.jpg").write_bytes(b"broken")
        (self.source / "001-unrelated.txt").write_text("not an image")
        self.portraits(3)
        with patch("wallpaper_workbench.shared.images.inspect", wraps=inspect) as inspected:
            images, errors = scan(self.source, False, max_images=2)
        self.assertEqual(inspected.call_count, 2)
        self.assertEqual(len(images), 1)
        self.assertEqual(len(errors), 1)

    def test_shuffle_samples_before_input_limit_and_repeats_with_seed(self):
        paths = self.portraits(9)
        with patch("wallpaper_workbench.shared.images.inspect", wraps=inspect) as inspected:
            first, errors = scan(self.source, False, max_images=3, shuffle_seed=42)
        self.assertEqual(inspected.call_count, 3)
        self.assertFalse(errors)
        second, _ = scan(self.source, False, max_images=3, shuffle_seed=42)
        different, _ = scan(self.source, False, max_images=3, shuffle_seed=17)
        self.assertEqual(first, second)
        self.assertNotEqual([item["path"] for item in first], [item["path"] for item in different])
        self.assertNotEqual({item["path"] for item in first}, {str(path) for path in paths[:3]})

    def test_shuffle_respects_recursion_exclusions_and_symlinks(self):
        root = self.image("root.png", (80, 135))
        child = self.image("nested/child.png", (80, 135))
        excluded = self.image("excluded/generated.png", (80, 135))
        (self.source / "linked.png").symlink_to(root)
        (self.source / "linked-folder").symlink_to(child.parent, target_is_directory=True)
        images, errors = scan(self.source, True, (excluded.parent,), shuffle_seed=0)
        self.assertFalse(errors)
        self.assertEqual({item["path"] for item in images}, {str(root), str(child)})
        images, _ = scan(self.source, False, shuffle_seed=0)
        self.assertEqual([item["path"] for item in images], [str(root)])

    def test_grouping_preserves_supplied_order(self):
        images = [{"path": name, "width": 80, "height": 135} for name in ("z", "y", "x")]
        group, geometry = next(groups(images, self.settings))
        self.assertEqual([image["path"] for image in group], ["z", "y", "x"])
        self.assertIsNotNone(geometry)

    def test_full_batch_search_finds_distant_partner_in_either_order(self):
        anchor = self.image("a-anchor.png", (120, 108))
        for index in range(20):
            self.image(f"b-filler{index:02}.png", (500, 108))
        partner = self.image("z-partner.png", (72, 108))
        sorted_run = collage(self.settings, self.runs)
        self.assertEqual(len(json.loads((sorted_run / "manifest.json").read_text())["candidates"]), 1)
        shuffled_run = collage(self.settings, self.runs, shuffle=True, seed=0)
        manifest = json.loads((shuffled_run / "manifest.json").read_text())
        self.assertEqual(len(manifest["candidates"]), 1)
        self.assertEqual({item["path"] for item in manifest["candidates"][0]["sources"]}, {str(anchor), str(partner)})

    def test_search_keeps_finding_distant_disjoint_pairs_until_limit(self):
        for index in range(4):
            self.image(f"a-anchor{index}.png", (120, 108))
        for index in range(20):
            self.image(f"b-filler{index:02}.png", (500, 108))
        for index in range(4):
            self.image(f"z-partner{index}.png", (72, 108))
        run = collage(self.settings, self.runs, max_candidates=3)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertEqual(len(manifest["candidates"]), 3)
        self.assertEqual(manifest["search"]["stop_reason"], "candidate_limit_reached")
        self.assertEqual(manifest["search"]["unused_images"], 22)
        paths = [item["path"] for record in manifest["candidates"] for item in record["sources"]]
        self.assertEqual(len(set(paths)), 6)
        self.assertIn("Requested wallpaper limit reached", (run / "report.html").read_text())

    def test_search_really_exhausts_remaining_batch(self):
        self.image("a-anchor.png", (120, 108))
        self.image("b-partner.png", (72, 108))
        self.image("c-unsuitable.png", (500, 108))
        run = collage(self.settings, self.runs)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertEqual(len(manifest["candidates"]), 1)
        self.assertEqual(manifest["search"]["stop_reason"], "search_exhausted")
        self.assertEqual(manifest["search"]["unused_images"], 1)
        self.assertIn("No compatible 2–4-image groups remain", (run / "report.html").read_text())

    def test_all_batch_images_used_stop_reason(self):
        run, manifest = self.generate()
        self.assertEqual(manifest["search"]["stop_reason"], "images_exhausted")
        self.assertEqual(manifest["search"]["unused_images"], 0)

    def test_search_budget_stops_without_claiming_no_matches_exist(self):
        self.portraits(6)
        run = collage(self.settings, self.runs, max_search_steps=1)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertFalse(manifest["candidates"])
        self.assertEqual(manifest["search"]["stop_reason"], "search_limit_reached")
        self.assertEqual(manifest["search"]["steps"], 1)
        self.assertEqual(len(manifest["skipped"]), 6)
        self.assertTrue(all("Not searched to completion" in item["reason"] for item in manifest["skipped"]))
        self.assertIn("remaining combinations were not exhausted", (run / "report.html").read_text())
        longer = collage(self.settings, self.runs, max_search_steps=10000)
        self.assertEqual(len(json.loads((longer / "manifest.json").read_text())["candidates"]), 2)

    def test_four_image_group_is_found_when_pairs_and_triples_do_not_fit(self):
        images = [{"path": str(index), "width": 48, "height": 108} for index in range(4)]
        search = SearchState()
        found = list(groups(images, self.settings, search=search))
        self.assertEqual(len(found), 1)
        self.assertEqual(len(found[0][0]), 4)
        self.assertIsNotNone(found[0][1])
        self.assertEqual(search.stop_reason, "images_exhausted")

    def test_ratio_pruning_does_not_miss_groups_in_small_exhaustive_fixtures(self):
        rng = random.Random(42)
        for case in range(40):
            settings = Settings(self.source, width=192, height=108,
                                max_crop=(0, 0.1, 0.25)[case % 3], allow_upscale=bool(case % 2))
            images = [{"path": str(index), "width": rng.randint(20, 300), "height": rng.randint(50, 300)}
                      for index in range(8)]
            search = SearchState()
            results = list(groups(images, settings, search=search))
            used = [image["path"] for group, geometry in results if geometry is not None for image in group]
            self.assertEqual(len(used), len(set(used)))
            remaining = [image for image in images if image["path"] not in used]
            self.assertIn(search.stop_reason, ("search_exhausted", "images_exhausted"))
            for size in range(2, 5):
                for group in combinations(remaining, size):
                    self.assertIsNone(layout(group, settings), f"Missed a valid group in case {case}")

    def test_cli_search_budget_and_stop_reason(self):
        self.portraits(3)
        args = ["collage", "--source", str(self.source), "--width", "192", "--height", "108",
                "--output-dir", str(self.runs), "--max-search-steps", "1"]
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(StringIO()) as output:
            self.assertEqual(main(args), 0)
        self.assertIn("Search work limit reached", output.getvalue())
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            main(["collage", "--max-search-steps", "0"])
        self.assertEqual(error.exception.code, 2)

    def test_seeded_collage_repeats_sources_layouts_and_image_bytes(self):
        self.portraits(9)
        manifests = []
        for _ in range(2):
            run = collage(self.settings, self.runs, seed=42, max_images=6, max_candidates=1)
            manifest = json.loads((run / "manifest.json").read_text())
            self.assertEqual(manifest["ordering"], {"shuffle": True, "seed": 42})
            self.assertIn('Seed: <code>42</code>', (run / "report.html").read_text())
            manifests.append(manifest)
        first, second = (manifest["candidates"][0] for manifest in manifests)
        self.assertEqual(first["sources"], second["sources"])
        self.assertEqual(first["layout"], second["layout"])
        self.assertEqual(first["output"]["sha256"], second["output"]["sha256"])
        self.assertNotEqual(first["output"]["path"], second["output"]["path"])
        self.assertEqual(len(list(self.source.iterdir())), 9)

    def test_generated_shuffle_seed_can_replay_run(self):
        self.portraits(9)
        first_run = collage(self.settings, self.runs, shuffle=True, max_images=3, max_candidates=1)
        first = json.loads((first_run / "manifest.json").read_text())
        seed = first["ordering"]["seed"]
        self.assertIsInstance(seed, int)
        second_run = collage(self.settings, self.runs, seed=seed, max_images=3, max_candidates=1)
        second = json.loads((second_run / "manifest.json").read_text())
        self.assertEqual(first["candidates"][0]["sources"], second["candidates"][0]["sources"])
        self.assertEqual(first["candidates"][0]["output"]["sha256"], second["candidates"][0]["output"]["sha256"])
        self.finish(second_run, apply=True)
        self.assertEqual(len(list(self.source.iterdir())), 6)

    def test_cli_shuffle_and_zero_seed(self):
        self.portraits(9)
        args = ["collage", "--source", str(self.source), "--width", "192", "--height", "108",
                "--output-dir", str(self.runs), "--max-images", "3", "--max-candidates", "1", "--shuffle", "--seed", "0"]
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(StringIO()) as output:
            self.assertEqual(main(args), 0)
        self.assertIn("Shuffle seed: 0", output.getvalue())
        manifest = json.loads(next(self.runs.glob("*/manifest.json")).read_text())
        self.assertEqual(manifest["ordering"], {"shuffle": True, "seed": 0})

    def test_small_input_batch_can_produce_no_candidates(self):
        self.portraits(3)
        run = collage(self.settings, self.runs, max_candidates=1, max_images=2)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertFalse(manifest["candidates"])
        self.assertEqual(len(manifest["skipped"]), 2)
        self.assertTrue((run / "report.html").exists())

    def test_invalid_collage_limits_do_not_create_run(self):
        for limits in ({"max_candidates": 0}, {"max_candidates": -1}, {"max_images": 0}, {"max_search_steps": 0}):
            with self.subTest(limits=limits), self.assertRaisesRegex(ValueError, "positive"):
                collage(self.settings, self.runs, **limits)
        self.assertFalse(self.runs.exists())

    def test_cli_collage_limits_and_validation(self):
        self.portraits(6)
        args = ["collage", "--source", str(self.source), "--width", "192", "--height", "108",
                "--output-dir", str(self.runs), "--max-candidates", "1", "--max-images", "3"]
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(StringIO()):
            self.assertEqual(main(args), 0)
        manifest = json.loads(next(self.runs.glob("*/manifest.json")).read_text())
        self.assertEqual(manifest["limits"], {"max_candidates": 1, "max_images": 3})
        self.assertEqual(len(manifest["candidates"]), 1)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            main(["collage", "--max-candidates", "0"])
        self.assertEqual(error.exception.code, 2)

    def test_report_escapes_filenames(self):
        self.image("<script>.png", (192, 108))
        run = select(self.settings, self.runs, self.destination)
        report = (run / "report.html").read_text()
        self.assertIn("&lt;script&gt;.png", report)
        self.assertNotIn("<script>", report)

    def test_finalize_dry_run_then_archive_and_repeat(self):
        run, manifest = self.generate()
        original_output = Path(manifest["candidates"][0]["output"]["path"])
        plan = self.finish(run)
        self.assertTrue(original_output.exists())
        self.assertFalse(self.destination.exists())
        self.assertFalse((run / "finalize.json").exists())
        self.finish(run, apply=True)
        self.assertFalse(original_output.exists())
        self.assertTrue(Path(plan[0]["wallpaper"]).exists())
        for source in plan[0]["sources"]:
            self.assertFalse(Path(source["path"]).exists())
            self.assertEqual(file_hash(Path(source["archive"])), source["sha256"])
        self.finish(run, apply=True)

    def test_cli_finalize_all_dry_run_apply_and_repeat(self):
        self.portraits(6)
        run = collage(self.settings, self.runs)
        args = ["finalize", str(run / "manifest.json"), "--source", str(self.source),
                "--destination", str(self.destination), "--archive", str(self.archive), "--all"]
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(StringIO()) as output:
            self.assertEqual(main(args), 0)
        plan = json.loads(output.getvalue())
        self.assertFalse(plan["applied"])
        self.assertEqual([item["id"] for item in plan["plan"]], ["c0001", "c0002"])
        self.assertEqual(len(list(self.source.iterdir())), 6)
        self.assertFalse(self.destination.exists())
        self.assertFalse((run / "finalize.json").exists())
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(StringIO()):
            self.assertEqual(main(args + ["--apply"]), 0)
            self.assertEqual(main(args + ["--apply"]), 0)
        self.assertFalse(any(self.source.iterdir()))
        for item in plan["plan"]:
            self.assertTrue(Path(item["wallpaper"]).is_file())
            for source in item["sources"]:
                self.assertEqual(file_hash(Path(source["archive"])), source["sha256"])

    def test_finalize_all_after_partial_finalization(self):
        self.portraits(6)
        run = collage(self.settings, self.runs)
        self.finish(run, apply=True)
        plan = finalize(self.settings, run / "manifest.json", None, self.destination, self.archive,
                        all_candidates=True, apply=True)
        self.assertEqual(len(plan), 2)
        self.assertFalse(any(self.source.iterdir()))

    def test_finalize_all_validates_every_candidate_before_mutating(self):
        self.portraits(6)
        run = collage(self.settings, self.runs)
        manifest = json.loads((run / "manifest.json").read_text())
        Path(manifest["candidates"][-1]["sources"][-1]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Missing or changed"):
            finalize(self.settings, run / "manifest.json", None, self.destination, self.archive,
                     all_candidates=True, apply=True)
        self.assertFalse(self.destination.exists())
        self.assertFalse((run / "finalize.json").exists())
        self.assertEqual(len(list(self.source.iterdir())), 6)

    def test_finalize_all_empty_manifest_is_noop(self):
        run = collage(self.settings, self.runs)
        self.assertEqual(finalize(self.settings, run / "manifest.json", None, self.destination, self.archive,
                                  all_candidates=True, apply=True), [])
        self.assertFalse(self.destination.exists())
        self.assertFalse(self.archive.exists())
        self.assertFalse((run / "finalize.json").exists())

    def test_cli_finalize_requires_exactly_one_approval_option(self):
        for options in ([], ["--all", "--candidate", "c0001"]):
            with self.subTest(options=options), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                main(["finalize", "unused.json", *options])
            self.assertEqual(error.exception.code, 2)

    def test_cli_finalize_single_dash_all_alias(self):
        run, _ = self.generate()
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(StringIO()) as output:
            self.assertEqual(main(["finalize", str(run / "manifest.json"), "--source", str(self.source),
                                   "--destination", str(self.destination), "--archive", str(self.archive), "-all"]), 0)
        self.assertEqual(len(json.loads(output.getvalue())["plan"]), 1)

    def test_finalize_delete_is_explicit(self):
        run, _ = self.generate()
        plan = self.finish(run, delete_sources=True, apply=True)
        self.assertTrue(Path(plan[0]["wallpaper"]).exists())
        self.assertFalse(self.archive.exists())
        self.assertFalse(any(self.source.iterdir()))

    def test_changed_source_blocks_every_action(self):
        run, manifest = self.generate()
        Path(manifest["candidates"][0]["sources"][-1]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Missing or changed"):
            self.finish(run, apply=True)
        self.assertFalse(self.destination.exists())
        self.assertFalse((run / "finalize.json").exists())

    def test_changed_or_missing_output_blocks_source_cleanup(self):
        run, manifest = self.generate()
        Path(manifest["candidates"][0]["output"]["path"]).unlink()
        with self.assertRaises(ValueError):
            self.finish(run, apply=True)
        self.assertEqual(len(list(self.source.iterdir())), 3)

    def test_changed_output_blocks_source_cleanup(self):
        run, manifest = self.generate()
        Path(manifest["candidates"][0]["output"]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Missing or changed"):
            self.finish(run, apply=True)
        self.assertEqual(len(list(self.source.iterdir())), 3)

    def test_animation_is_reported_not_flattened(self):
        with Image.new("RGB", (80, 135), "red") as first, Image.new("RGB", (80, 135), "blue") as second:
            first.save(self.source / "animated.gif", save_all=True, append_images=[second])
        images, errors = scan(self.source, False)
        self.assertFalse(images)
        self.assertIn("Animated", errors[0]["reason"])

    def test_finalize_requires_approval_and_unchanged_settings(self):
        run, _ = self.generate()
        with self.assertRaisesRegex(ValueError, "Unknown candidate"):
            finalize(self.settings, run / "manifest.json", ["c9999"], self.destination, self.archive, apply=True)
        self.finish(run, apply=True)
        with self.assertRaisesRegex(ValueError, "settings or manifest changed"):
            self.finish(run, apply=True, delete_sources=True)

    def test_manifest_path_escape_and_shared_sources_blocked(self):
        run, manifest = self.generate()
        source = manifest["candidates"][0]["sources"][0]
        old_path = source["path"]
        source["path"] = str(self.root / "outside.png")
        write_json(run / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "allowed root"):
            self.finish(run, apply=True)
        source["path"] = old_path
        manifest["candidates"][0]["sources"][1] = source
        write_json(run / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "shared"):
            self.finish(run, apply=True)

    def test_copy_failure_preserves_sources_and_removes_partial_copy(self):
        source = self.image("original.png", (192, 108))
        destination = self.destination / "copy.png"
        with patch("wallpaper_workbench.shared.files.shutil.copyfileobj", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                move_verified(source, destination, file_hash(source))
        self.assertTrue(source.exists())
        self.assertFalse(destination.exists())

    def test_destination_collision_is_not_overwritten(self):
        source = self.image("original.png", (192, 108))
        destination = self.root / "occupied.png"
        destination.write_bytes(b"unrelated")
        with self.assertRaises(FileExistsError):
            move_verified(source, destination, file_hash(source))
        self.assertEqual(destination.read_bytes(), b"unrelated")
        self.assertTrue(source.exists())

    def test_resume_after_output_copy_before_unlink(self):
        run, manifest = self.generate()
        original_move = move_verified

        def copy_then_interrupt(source, destination, expected, **kwargs):
            if source.parent.name == "wallpapers":
                destination.parent.mkdir(parents=True)
                destination.write_bytes(source.read_bytes())
                raise OSError("simulated interruption")
            return original_move(source, destination, expected, **kwargs)

        with patch("wallpaper_workbench.finalize.workflow.move_verified", side_effect=copy_then_interrupt):
            with self.assertRaises(OSError):
                self.finish(run, apply=True)
        self.finish(run, apply=True)
        self.assertFalse(any(self.source.iterdir()))

    def test_resume_after_intent_before_output_copy(self):
        run, _ = self.generate()
        with patch("wallpaper_workbench.finalize.workflow.move_verified", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.finish(run, apply=True)
        self.finish(run, apply=True)
        self.assertFalse(any(self.source.iterdir()))

    def test_resume_after_source_move_before_journal_update(self):
        run, _ = self.generate()
        original_move = move_verified
        calls = 0

        def move_then_interrupt(*args, **kwargs):
            nonlocal calls
            original_move(*args, **kwargs)
            calls += 1
            if calls == 2:
                raise OSError("simulated interruption after source move")

        with patch("wallpaper_workbench.finalize.workflow.move_verified", side_effect=move_then_interrupt):
            with self.assertRaises(OSError):
                self.finish(run, apply=True)
        self.finish(run, apply=True)
        self.assertFalse(any(self.source.iterdir()))

    def test_cli_select_and_collage(self):
        self.portraits()
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(StringIO()):
            self.assertEqual(main(["collage", "--source", str(self.source), "--width", "192", "--height", "108",
                                   "--output-dir", str(self.runs)]), 0)
            self.assertEqual(main(["select", "--source", str(self.source), "--width", "192", "--height", "108",
                                   "--output-dir", str(self.runs), "--destination", str(self.destination)]), 0)


if __name__ == "__main__":
    unittest.main()
