"""Image API and download tests: only mock requests or use a local HTTP server."""

import base64
import io
import json
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import quote

import requests
from PIL import Image

import image_generation as images


API_KEY = "sk-test-image-secret"


def image_bytes(format="PNG", color="orange"):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 6), color).save(buffer, format=format)
    return buffer.getvalue()


PNG = image_bytes()
JPEG = image_bytes("JPEG")
WEBP = image_bytes("WEBP")


@contextmanager
def image_service(response_factory=None, *, api_status=200, raw_body=None,
                  download_body=PNG, download_status=200, content_type="image/png"):
    """A fixture that records charged POSTs and unauthenticated CDN GETs."""
    seen = {"posts": [], "gets": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_body(self, status, body, content_type, location=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if location:
                self.send_header("Location", location)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen["posts"].append({"path": self.path, "headers": dict(self.headers), "payload": payload})
            base = f"http://127.0.0.1:{self.server.server_port}"
            data = response_factory(base) if response_factory else {"data": [{"url": f"{base}/image?signature=allowed"}]}
            body = raw_body if raw_body is not None else json.dumps(data).encode()
            self.send_body(api_status, body, "application/json", f"{base}/redirected-generation")

        def do_GET(self):
            seen["gets"].append({"path": self.path, "headers": dict(self.headers)})
            if self.path.startswith("/credential-redirect"):
                self.send_body(302, b"", "text/plain", f"/image?key={quote(API_KEY, safe='')}")
            elif self.path.startswith("/redirect"):
                self.send_body(302, b"", "text/plain", "/image?signature=allowed")
            elif self.path.startswith("/missing"):
                self.send_body(404, b"not found", "text/plain")
            else:
                self.send_body(download_status, download_body, content_type)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class ImagePayloadTests(unittest.TestCase):
    def test_documented_fields_and_editable_model(self):
        payload = images.build_image_payload(" custom-image-model ", " a cat ", 2.0, "3840x2160", "high", "webp")
        self.assertEqual(payload, {
            "model": "custom-image-model", "prompt": "a cat", "n": 2,
            "size": "3840x2160", "quality": "high", "output_format": "webp",
        })
        self.assertEqual(images.DEFAULT_IMAGE_MODEL, "gpt-image-2.5-sunburst")

    def test_invalid_parameters_fail_before_network(self):
        valid = dict(model=images.DEFAULT_IMAGE_MODEL, prompt="cat", n=1, size="1024x1024", quality="auto", output_format="png")
        invalid = {
            "model": ["", "   ", 5], "prompt": ["", " " * 5, "猫" * 4001],
            "n": [0, 11, 1.2, True, float("nan"), float("inf"), None],
            "size": ["999x999"], "quality": ["ultra"], "output_format": ["svg"],
        }
        with patch.object(images.requests, "post") as post:
            for name, values in invalid.items():
                for value in values:
                    with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                        images.build_image_payload(**(valid | {name: value}))
            post.assert_not_called()


class ImageGenerationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "output" / "images"
        self.payload = images.build_image_payload(images.DEFAULT_IMAGE_MODEL, "a small orange cat")

    def generate(self, base_url):
        return images.generate_images(base_url, API_KEY, self.payload, self.directory)

    def test_one_documented_post_then_unauthed_download(self):
        with image_service() as (base, seen), patch.object(images.requests, "post", wraps=requests.post) as post:
            result = self.generate(base)
        self.assertEqual(len(seen["posts"]), 1)
        self.assertEqual(seen["posts"][0]["path"], "/v1/images/generations")
        self.assertEqual(seen["posts"][0]["headers"]["Authorization"], f"Bearer {API_KEY}")
        self.assertEqual(seen["posts"][0]["payload"], self.payload)
        self.assertEqual(post.call_args.kwargs["timeout"], (10, 600))
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.assertEqual(len(seen["gets"]), 1)
        self.assertNotIn("Authorization", seen["gets"][0]["headers"])
        self.assertEqual(Path(result.paths[0]).read_bytes(), PNG)
        self.assertEqual(result.items, [{"path": result.paths[0], "url": result.urls[0], "error": None}])
        self.assertEqual(result.errors, [])
        self.assertEqual(result.summary["saved_images"], 1)
        self.assertNotIn("signature", repr(result))

    def test_base64_uses_actual_format_not_requested_extension(self):
        for body, suffix in [(PNG, ".png"), (JPEG, ".jpg"), (WEBP, ".webp")]:
            with self.subTest(suffix=suffix), image_service(lambda _: {"data": [{"b64_json": base64.b64encode(body).decode()}]}) as (base, seen):
                result = self.generate(base)
            self.assertEqual(len(seen["posts"]), 1)
            self.assertEqual(seen["gets"], [])
            self.assertEqual(Path(result.paths[0]).suffix, suffix)
            self.assertEqual(Path(result.paths[0]).read_bytes(), body)
            self.assertEqual(result.urls, [])

    def test_valid_data_uri_base64(self):
        value = "data:image/png;base64," + base64.b64encode(PNG).decode()
        with image_service(lambda _: {"data": [{"b64_json": value}]}) as (base, _):
            result = self.generate(base)
        self.assertEqual(Path(result.paths[0]).read_bytes(), PNG)

    def test_partial_failure_keeps_correspondence_and_source_url(self):
        def response(base):
            return {"data": [
                {"url": f"{base}/missing?signature=first"},
                {"b64_json": base64.b64encode(PNG).decode()},
                {"url": f"{base}/image?signature=third"},
            ]}
        with image_service(response) as (base, seen):
            result = self.generate(base)
        self.assertEqual(len(seen["posts"]), 1)
        self.assertEqual(len(result.paths), 2)
        self.assertEqual(len(result.urls), 2)
        self.assertIsNone(result.items[0]["path"])
        self.assertIn("signature=first", result.items[0]["url"])
        self.assertIsNone(result.items[1]["url"])
        self.assertIn("signature=third", result.items[2]["url"])
        self.assertIn("第 1 张", result.errors[0])
        self.assertEqual(result.summary["failed_images"], 1)

    def test_failed_download_preserves_url_without_second_generation(self):
        with image_service(download_status=503) as (base, seen):
            result = self.generate(base)
        self.assertEqual(len(seen["posts"]), 1)
        self.assertEqual(len(result.urls), 1)
        self.assertEqual(result.paths, [])
        self.assertIn("503", result.errors[0])

    def test_api_redirect_is_not_followed(self):
        with image_service(api_status=307) as (base, seen):
            with self.assertRaisesRegex(images.ImageGenerationError, "重定向"):
                self.generate(base)
        self.assertEqual(len(seen["posts"]), 1)
        self.assertEqual(seen["gets"], [])

    def test_api_error_cases_are_safe_and_single_attempt(self):
        cases = [
            {"api_status": 401, "raw_body": API_KEY.encode()},
            {"raw_body": b"<html>upstream gateway error</html>"},
            {"raw_body": b""},
            {"raw_body": json.dumps({"error": {"message": API_KEY}}).encode()},
            {"raw_body": b"[]"},
            {"raw_body": b'{"data":[]}'},
            {"raw_body": b'{"data":{}}'},
            {"raw_body": b'{"success":false,"data":[{}]}'},
        ]
        for case in cases:
            with self.subTest(case=case), image_service(**case) as (base, seen):
                with self.assertRaises(images.ImageGenerationError) as caught:
                    self.generate(base)
            self.assertNotIn(API_KEY, str(caught.exception))
            self.assertEqual(len(seen["posts"]), 1)
            self.assertEqual(seen["gets"], [])

    def test_timeout_does_not_retry_or_echo_exception(self):
        with patch.object(images.requests, "post", side_effect=requests.Timeout(f"secret: {API_KEY}")) as post:
            with self.assertRaises(images.ImageGenerationError) as caught:
                self.generate("https://example.com")
        post.assert_called_once()
        self.assertNotIn(API_KEY, str(caught.exception))
        self.assertIn("可能已被服务端受理", str(caught.exception))

    def test_upstream_error_preserves_actionable_reason_and_redacts_secrets(self):
        long_data = base64.b64encode(PNG * 30).decode()
        reason = f"模型无权限，请检查分组。{API_KEY} https://example.com/?token=secret {long_data}"
        for status in (200, 403):
            with self.subTest(status=status), image_service(
                lambda _: {"error": {"message": reason}}, api_status=status,
            ) as (base, _):
                with self.assertRaises(images.ImageGenerationError) as caught:
                    self.generate(base)
            message = str(caught.exception)
            self.assertIn("模型无权限，请检查分组", message)
            self.assertNotIn(API_KEY, message)
            self.assertNotIn("token=secret", message)
            self.assertNotIn(long_data, message)
            self.assertLess(len(message), 1100)
            if status != 200:
                self.assertIn("403", message)

    def test_download_skips_netrc_but_keeps_environment_proxy_configuration(self):
        with image_service() as (base, seen), patch.object(requests.sessions, "get_netrc_auth") as netrc:
            with patch.object(requests.sessions, "get_environ_proxies", wraps=requests.sessions.get_environ_proxies) as proxies:
                content = images._download_image(f"{base}/image", API_KEY)
        self.assertEqual(content, PNG)
        netrc.assert_not_called()
        proxies.assert_called_once()
        self.assertNotIn("Authorization", seen["gets"][0]["headers"])

    def test_netrc_cannot_override_modex_bearer_key(self):
        with image_service() as (base, seen), patch.object(requests.sessions, "get_netrc_auth", return_value=("user", "password")) as netrc:
            result = self.generate(base)
        self.assertEqual(len(result.paths), 1)
        self.assertEqual(seen["posts"][0]["headers"]["Authorization"], f"Bearer {API_KEY}")
        self.assertNotIn("Authorization", seen["gets"][0]["headers"])
        netrc.assert_not_called()

    def test_invalid_image_bytes_are_not_published(self):
        for body in (b"<html>error</html>", PNG[:30], b"not an image"):
            with self.subTest(body=body), image_service(download_body=body) as (base, _):
                result = self.generate(base)
            self.assertEqual(result.paths, [])
            self.assertTrue(result.errors)
            self.assertFalse(self.directory.exists())

    def test_html_content_type_is_rejected_even_if_body_contains_image(self):
        with image_service(content_type="text/html") as (base, _):
            result = self.generate(base)
        self.assertEqual(result.paths, [])
        self.assertIn("错误页面", result.errors[0])

    def test_bad_base64_and_nonimage_base64_do_not_publish(self):
        for value in ("@@@", "data:text/plain;base64,YWJj", base64.b64encode(b"plain text").decode()):
            with self.subTest(value=value), image_service(lambda _: {"data": [{"b64_json": value}]}) as (base, _):
                result = self.generate(base)
            self.assertEqual(result.paths, [])
            self.assertTrue(result.errors)
            self.assertNotIn(value, str(result.errors))

    def test_size_limits_reject_download_and_base64(self):
        factories = [None, lambda _: {"data": [{"b64_json": base64.b64encode(PNG).decode()}]}]
        for factory in factories:
            with self.subTest(base64=bool(factory)), image_service(factory) as (base, _):
                with patch.object(images, "MAX_IMAGE_BYTES", 20):
                    result = self.generate(base)
            self.assertEqual(result.paths, [])
            self.assertTrue(result.errors)
        self.assertFalse(self.directory.exists())

    def test_response_size_limit_and_pixel_limit(self):
        with image_service() as (base, _), patch.object(images, "MAX_IMAGE_RESPONSE_BYTES", 10):
            with self.assertRaisesRegex(images.ImageGenerationError, "大小限制"):
                self.generate(base)
        with image_service() as (base, _), patch.object(images, "MAX_IMAGE_PIXELS", 10):
            result = self.generate(base)
        self.assertEqual(result.paths, [])
        self.assertIn("像素", result.errors[0])

    def test_credentials_in_source_urls_are_neither_requested_nor_returned(self):
        encoded = "".join(f"%{ord(char):02x}" for char in API_KEY)
        for suffix in (API_KEY, encoded, quote(encoded, safe="")):
            with self.subTest(encoded=suffix), image_service(lambda base: {"data": [{"url": f"{base}/image?key={suffix}"}]}) as (base, seen):
                result = self.generate(base)
            self.assertEqual(seen["gets"], [])
            self.assertEqual(result.urls, [])
            self.assertIsNone(result.items[0]["url"])
            self.assertNotIn(API_KEY, repr(result))
            self.assertNotIn(suffix, json.dumps(result.items))

    def test_download_redirects_remain_unauthed(self):
        with image_service(lambda base: {"data": [{"url": f"{base}/redirect"}]}) as (base, seen):
            result = self.generate(base)
        self.assertEqual(len(result.paths), 1)
        self.assertEqual(len(seen["gets"]), 2)
        self.assertTrue(all("Authorization" not in item["headers"] for item in seen["gets"]))

    def test_credentials_in_redirect_are_not_requested(self):
        with image_service(lambda base: {"data": [{"url": f"{base}/credential-redirect"}]}) as (base, seen):
            result = self.generate(base)
        self.assertEqual(len(seen["gets"]), 1)
        self.assertEqual(result.paths, [])
        self.assertNotIn(API_KEY, json.dumps(result.items))

    def test_summary_contains_only_safe_metadata(self):
        def response(_):
            return {
                "created": 1770000000, "key": API_KEY, "message": API_KEY,
                "usage": {"input_tokens": 12, "total_tokens": 15, "token": API_KEY,
                          "output_tokens": API_KEY, "input_tokens_details": {"image_tokens": 3, "message": API_KEY}},
                "data": [{"b64_json": base64.b64encode(PNG).decode(), "revised_prompt": API_KEY}],
            }
        with image_service(response) as (base, _):
            result = self.generate(base)
        self.assertEqual(result.summary, {
            "returned_images": 1, "saved_images": 1, "failed_images": 0,
            "usage": {"input_tokens": 12, "total_tokens": 15, "input_tokens_details": {"image_tokens": 3}},
            "created": 1770000000,
        })
        self.assertNotIn(API_KEY, json.dumps(result.summary))
        self.assertNotIn(base64.b64encode(PNG).decode(), json.dumps(result.summary))

    def test_invalid_urls_are_not_downloaded_or_echoed(self):
        for value in ("file:///etc/passwd", "data:image/png;base64," + API_KEY,
                      "https://user:password@example.com/p.png", "https://example.com:bad/p.png"):
            with self.subTest(value=value), image_service(lambda _: {"data": [{"url": value}]}) as (base, seen):
                result = self.generate(base)
            self.assertEqual(seen["gets"], [])
            self.assertEqual(result.urls, [])
            self.assertNotIn(value, json.dumps(result.items))

    def test_directory_write_error_keeps_url(self):
        self.directory.parent.mkdir(parents=True)
        self.directory.write_text("not a directory")
        with image_service() as (base, _):
            result = self.generate(base)
        self.assertEqual(result.paths, [])
        self.assertEqual(len(result.urls), 1)
        self.assertIn("保存失败", result.errors[0])


if __name__ == "__main__":
    unittest.main()
