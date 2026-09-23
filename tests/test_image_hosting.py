"""Image hosting contracts; all external requests are mocked."""

import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import quote

import requests
from PIL import Image

import image_hosting as hosting


SECRET = "private-imgbb-key"
PUBLIC_URL = "https://i.ibb.co/example/image.png"


def response(payload=None, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(payload or {"data": {"url": PUBLIC_URL}}).encode()
    result.raw = io.BytesIO(result._content)
    return result


class ImageHostingTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "private-original-name.dat"
        Image.new("RGB", (4, 4), color="red").save(self.path, format="PNG")
        self.session = Mock()
        self.session.post.return_value = response()
        self.host = hosting.ImgBBImageHost(hosting.ImageHostingConfig("imgbb", SECRET))

    def test_config_is_opt_in_and_secret_is_omitted_from_repr(self):
        self.assertEqual(hosting.ImageHostingConfig.from_env({}).provider, "none")
        config = hosting.ImageHostingConfig.from_env({
            "IMAGE_HOST_PROVIDER": " ImgBB ", "IMGBB_API_KEY": f" {SECRET} ",
            "MODEX_API_KEY": "different-modex-key",
        })
        self.assertEqual(config.provider, "imgbb")
        self.assertEqual(config.api_key, SECRET)
        self.assertNotIn(SECRET, repr(config))
        self.assertEqual(hosting.ImageHostingConfig.from_env({"MODEX_API_KEY": SECRET}).api_key, "")

    def test_disabled_or_unconfigured_host_never_makes_a_request(self):
        for config, expected in (
            (hosting.ImageHostingConfig(), "自动上传未启用"),
            (hosting.ImageHostingConfig("imgbb"), "IMGBB_API_KEY"),
            (hosting.ImageHostingConfig("other", SECRET), "不支持"),
        ):
            with self.subTest(config=config), self.assertRaisesRegex(hosting.ImageHostingError, expected):
                hosting.ImgBBImageHost(config).upload_image(self.path, self.session)
        self.session.post.assert_not_called()

    def test_upload_keeps_key_in_multipart_and_uses_actual_image_content(self):
        self.assertEqual(self.host.upload_image(self.path, self.session), PUBLIC_URL)
        args, kwargs = self.session.post.call_args
        self.assertEqual(args, (hosting.IMGBB_UPLOAD_URL,))
        self.assertNotIn(SECRET, args[0])
        self.assertEqual(kwargs["files"]["key"], (None, SECRET))
        filename, content, mime = kwargs["files"]["image"]
        self.assertEqual(filename, "image.png")
        self.assertEqual(mime, "image/png")
        self.assertEqual(content, self.path.read_bytes())
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["timeout"], (10, 60))
        self.assertNotIn("headers", kwargs)

    def test_default_upload_creates_and_closes_its_own_session(self):
        with patch.object(hosting.requests, "Session") as factory:
            factory.return_value.__enter__.return_value = self.session
            self.host.upload_image(self.path)
        factory.assert_called_once_with()
        factory.return_value.__exit__.assert_called_once()

    def test_supported_formats_are_detected_from_content(self):
        for image_format, expected_mime in (("JPEG", "image/jpeg"), ("WEBP", "image/webp"), ("GIF", "image/gif")):
            with self.subTest(image_format=image_format):
                Image.new("RGB", (4, 4)).save(self.path, format=image_format)
                self.session.post.return_value = response()
                self.host.upload_image(self.path, self.session)
                self.assertEqual(self.session.post.call_args.kwargs["files"]["image"][2], expected_mime)

    def test_invalid_oversized_and_unsupported_images_never_upload(self):
        self.path.write_bytes(b"not-a-real-image")
        with self.assertRaisesRegex(hosting.ImageHostingError, "有效图片"):
            self.host.upload_image(self.path, self.session)
        Image.new("RGB", (4, 4)).save(self.path, format="BMP")
        with self.assertRaisesRegex(hosting.ImageHostingError, "仅支持"):
            self.host.upload_image(self.path, self.session)
        with patch.object(hosting, "MAX_IMAGE_BYTES", 8), self.assertRaisesRegex(hosting.ImageHostingError, "32 MiB"):
            self.host.upload_image(self.path, self.session)
        self.session.post.assert_not_called()

    def test_pixel_limit_prevents_upload(self):
        with patch.object(hosting, "MAX_IMAGE_PIXELS", 8), self.assertRaisesRegex(hosting.ImageHostingError, "像素"):
            self.host.upload_image(self.path, self.session)
        self.session.post.assert_not_called()

    def test_missing_file_error_does_not_expose_local_path(self):
        missing = Path(self.folder.name) / SECRET
        with self.assertRaises(hosting.ImageHostingError) as caught:
            self.host.upload_image(missing, self.session)
        self.assertNotIn(str(missing), str(caught.exception))
        self.assertNotIn(SECRET, str(caught.exception))
        self.session.post.assert_not_called()

    def test_network_failure_is_safe_and_not_retried(self):
        self.session.post.side_effect = requests.ConnectionError(f"details contain {SECRET}")
        with self.assertRaises(hosting.ImageHostingError) as caught:
            self.host.upload_image(self.path, self.session)
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertEqual(self.session.post.call_count, 1)

    def test_http_failures_and_redirects_are_safe_and_not_retried(self):
        for status in (301, 307, 401, 429, 500):
            with self.subTest(status=status):
                self.session.reset_mock()
                self.session.post.return_value = response({"error": SECRET}, status)
                with self.assertRaises(hosting.ImageHostingError) as caught:
                    self.host.upload_image(self.path, self.session)
                self.assertNotIn(SECRET, str(caught.exception))
                self.assertEqual(self.session.post.call_count, 1)

    def test_invalid_response_shapes_never_return_an_image_url(self):
        for payload in ([SECRET], {"data": SECRET}, {"data": {}}, {"data": {"url": 1}},
                        {"success": False, "data": {"url": PUBLIC_URL}}):
            with self.subTest(payload=payload):
                self.session.post.return_value = response(payload)
                with self.assertRaises(hosting.ImageHostingError) as caught:
                    self.host.upload_image(self.path, self.session)
                self.assertNotIn(SECRET, str(caught.exception))

    def test_invalid_json_is_safe(self):
        invalid = response()
        invalid._content = SECRET.encode()
        self.session.post.return_value = invalid
        with self.assertRaisesRegex(hosting.ImageHostingError, "JSON") as caught:
            self.host.upload_image(self.path, self.session)
        self.assertNotIn(SECRET, str(caught.exception))

    def test_url_validation_rejects_local_or_malformed_urls(self):
        bad_urls = (
            "data:image/png;base64,abc", "file:///tmp/image.png", "https://localhost/a",
            "http://127.0.0.1/a", "http://10.0.0.1/a", "http://192.168.1.1/a",
            "http://169.254.169.254/a", "http://[::1]/a", "http://[::ffff:127.0.0.1]/a",
            "https://image.local/a", "https://image.internal/a", "https://image.lan/a",
            "https://user:password@i.ibb.co/a", "https://i.ibb.co:bad/a",
            "https://i.ibb.co/a\n", "https://i.ibb.co\\@localhost/a",
            "https://i.ibb.co/a#fragment", "http://2130706433/a", "http://127.1/a",
            "http://0177.0.0.1/a", "https://-invalid.example/a", "https://example..com/a",
        )
        for url in bad_urls:
            with self.subTest(url=url), self.assertRaises(hosting.ImageHostingError):
                hosting.validate_public_image_url(url)
        for url in (PUBLIC_URL, "http://cdn.example.com/a.png?signature=valid", "https://8.8.8.8/a"):
            self.assertEqual(hosting.validate_public_image_url(url), url)

    def test_private_url_from_upload_is_rejected(self):
        self.session.post.return_value = response({"data": {"url": "http://127.0.0.1/a"}})
        with self.assertRaises(hosting.ImageHostingError):
            self.host.upload_image(self.path, self.session)

    def test_returned_url_cannot_disclose_raw_or_percent_encoded_api_key(self):
        encoded_key = "".join(f"%{byte:02X}" for byte in SECRET.encode())
        for leaked_key in (SECRET, encoded_key, encoded_key.lower(), quote(encoded_key, safe="")):
            with self.subTest(encoding=leaked_key):
                self.session.post.return_value = response({
                    "data": {"url": f"{PUBLIC_URL}?key={leaked_key}"},
                })
                with self.assertRaisesRegex(hosting.ImageHostingError, "敏感凭据") as caught:
                    self.host.upload_image(self.path, self.session)
                self.assertNotIn(SECRET, str(caught.exception))
                self.assertNotIn(leaked_key, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
