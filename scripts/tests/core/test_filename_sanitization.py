import os
import tempfile
import unittest
import unittest.mock

from app.config import DEFAULT_FILENAME_TEMPLATE, app_config
from app.core.download.paths import validate_filename_template
from app.core.download.manager import DownloadManager
from app.core.rules import normalize_rule_payload
from app.core.download.task_metadata import author_fields_from_user


class FilenameSanitizationTests(unittest.TestCase):
    def setUp(self):
        self.download_dir = app_config.download_dir
        self.filename_template = app_config.filename_template
        self.site_folders = app_config.download_site_folders
        app_config.download_site_folders = False  # token expansion only (site folders: SiteFolderTests)

    def tearDown(self):
        app_config.download_dir = self.download_dir
        app_config.filename_template = self.filename_template
        app_config.download_site_folders = self.site_folders

    def test_sanitize_path_segment_replaces_windows_invalid_characters(self):
        cleaned = DownloadManager._sanitize_path_segment('bad<>:"/\\|?*\x00\t\r\nname')

        self.assertFalse(any(char in cleaned for char in '<>:"/\\|?*\x00\t\r\n'))
        self.assertEqual(DownloadManager._sanitize_path_segment("CON.txt"), "_CON.txt")
        self.assertEqual(DownloadManager._sanitize_path_segment("  title. "), "title")

    def test_long_title_output_path_is_shortened_and_retains_video_id(self):
        app_config.download_dir = os.path.join(tempfile.gettempdir(), "IwaraTool", "downloads")
        app_config.filename_template = "{username}/{YYYY-MM-DD}_{title}_{id}.mp4"
        manager = object.__new__(DownloadManager)
        video_id = "uOSZmxcpkKZ273"
        relative_path = manager._build_output_relative_path(
            title="警告⚠" * 150,
            video_id=video_id,
            author="maplehut",
            published_at="2024-12-25T00:00:00.000Z",
            quality="Source",
            likes=0,
            views=0,
            comments=0,
            duration=0,
            slug="",
            rating="",
        )
        output_path = os.path.abspath(os.path.join(app_config.download_dir, relative_path))

        self.assertLessEqual(DownloadManager._windows_path_length(output_path), 240)
        self.assertTrue(os.path.basename(relative_path).endswith(f"{video_id}.mp4"))

    def test_standard_author_id_and_date_tokens_are_expanded(self):
        manager = object.__new__(DownloadManager)
        relative_path = manager._build_output_relative_path(
            title="Dance",
            video_id="iwara01",
            author="alice",
            published_at="2024-12-25T00:00:00.000Z",
            quality="Source",
            likes=0,
            views=0,
            comments=0,
            duration=0,
            slug="",
            rating="",
            filename_template="HMV/{id}_{title}_{author}_{YYYY-MM-DD}_{YYYY}{MM}{DD}.mp4",
        )

        self.assertEqual(
            relative_path,
            os.path.join("HMV", "iwara01_Dance_alice_2024-12-25_20241225.mp4"),
        )

    def test_author_and_username_tokens_keep_stable_and_display_values_separate(self):
        manager = object.__new__(DownloadManager)
        relative_path = manager._build_output_relative_path(
            title="Dance",
            video_id="iwara01",
            author="user154126",
            username="这位赤身肉",
            published_at="2024-12-25T00:00:00.000Z",
            quality="Source",
            likes=0,
            views=0,
            comments=0,
            duration=0,
            slug="",
            rating="",
            filename_template="{author}/{username}_{id}.mp4",
        )

        self.assertEqual(
            relative_path,
            os.path.join("user154126", "这位赤身肉_iwara01.mp4"),
        )

    def test_user_profile_fields_use_stable_handle_and_display_name(self):
        self.assertEqual(
            author_fields_from_user(
                {"id": "profile-id", "username": "user154126", "name": "这位赤身肉"}
            ),
            ("user154126", "这位赤身肉"),
        )

    def test_filename_template_validation_rejects_unknown_or_escaping_values(self):
        self.assertEqual(validate_filename_template("HMV/{id}_{title}_{author}.mp4"), (True, ""))
        valid, reason = validate_filename_template("{unknown}_{title}.mp4")
        self.assertFalse(valid)
        self.assertIn("{unknown}", reason)
        valid, reason = validate_filename_template("../{title}.mp4")
        self.assertFalse(valid)
        self.assertIn("..", reason)
        for template in ("", "/{title}.mp4", "{title.mp4", "{title}?.mp4"):  # each says why
            valid, reason = validate_filename_template(template)
            self.assertFalse(valid, template)
            self.assertTrue(reason)

    def test_rule_defaults_include_history_recording_and_can_disable_it(self):
        normalized = normalize_rule_payload({"record_to_history": False})

        self.assertFalse(normalized["record_to_history"])
        self.assertTrue(normalize_rule_payload({})["record_to_history"])
        self.assertEqual(normalize_rule_payload({})["filename_template"], DEFAULT_FILENAME_TEMPLATE)


class SiteFolderTests(unittest.TestCase):
    def setUp(self):
        self.saved = app_config.download_site_folders
        self.addCleanup(setattr, app_config, "download_site_folders", self.saved)

    def path(self, video_id, template="{author}/{YYYY-MM-DD}_{title}_{id}.mp4"):
        return DownloadManager.__new__(DownloadManager)._build_output_relative_path(
            title="Dance", video_id=video_id, author="alice", published_at="2024-12-25", quality="Source", likes=0,
            views=0, comments=0, duration=0, slug="", rating="", filename_template=template)

    def test_each_site_gets_its_folder(self):
        app_config.download_site_folders = True
        self.assertEqual(self.path("iwara01"), os.path.join("Iwara", "alice", "2024-12-25_Dance_iwara01.mp4"))
        self.assertTrue(self.path("hanime1-123").startswith(os.path.join("Hanime1", "alice") + os.sep))
        # A template that already starts with the site's folder is not nested twice.
        self.assertEqual(self.path("iwara01", "Iwara/{id}.mp4"), os.path.join("Iwara", "iwara01.mp4"))

    def test_off_keeps_the_old_layout(self):
        app_config.download_site_folders = False
        self.assertEqual(self.path("iwara01"), os.path.join("alice", "2024-12-25_Dance_iwara01.mp4"))

    def test_sources_with_their_own_folders_are_left_alone(self):
        from app.core.download.paths import site_folder

        app_config.download_site_folders = True
        self.assertEqual(site_folder("jellyfin-ab"), "")  # Jellyfin/… comes from the source itself
        self.assertEqual(site_folder("asmr-123"), "")  # ASMR/… from its folder template

    def test_a_site_folder_can_be_renamed_on_its_page(self):
        from unittest.mock import patch

        from app.core.download.paths import clean_site_folder, site_folder_name

        app_config.download_site_folders = True
        with patch.object(type(app_config), "site_folder_iwara", "Videos/MMD"):
            self.assertEqual(self.path("iwara01"), os.path.join("Videos", "MMD", "alice", "2024-12-25_Dance_iwara01.mp4"))
            self.assertEqual(self.path("iwara01", "Videos/MMD/{id}.mp4"), os.path.join("Videos", "MMD", "iwara01.mp4"))
        with patch.object(type(app_config), "site_folder_iwara", "../.."):
            self.assertEqual(site_folder_name("iwara"), "Iwara")  # nothing usable: the default
        self.assertEqual(clean_site_folder(" a\\b / ../c "), "a/b/c")


class SiteFolderMigrationTests(unittest.TestCase):
    def test_new_installs_get_site_folders_and_old_ones_keep_their_layout(self):
        from app import config as config_module

        with tempfile.TemporaryDirectory() as fresh, tempfile.TemporaryDirectory() as old:
            with open(os.path.join(old, "config.ini"), "w", encoding="utf-8") as handle:
                handle.write("[General]\nfilename_template={author}/{id}.mp4\n")
            for folder, expected in ((fresh, True), (old, False)):
                with unittest.mock.patch.object(config_module, "_app_data_dir", return_value=folder):
                    self.assertIs(config_module.AppConfig().download_site_folders, expected, folder)

    def test_a_new_install_keeps_site_folders_on_its_next_start(self):
        from app import config as config_module

        with tempfile.TemporaryDirectory() as fresh:
            with unittest.mock.patch.object(config_module, "_app_data_dir", return_value=fresh):
                self.assertIs(config_module.AppConfig().download_site_folders, True)
                self.assertIs(config_module.AppConfig().download_site_folders, True)  # the second start
