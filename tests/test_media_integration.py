"""No paid calls: verify image results and hosted images reach the video form/API."""

import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import app


PARAMETERS = {
    "model": "seedance-test", "mode": "image2video", "prompt": "Slow camera movement",
    "image_url": "", "image_upload": "local.png", "width": 1280, "height": 720,
    "duration": 5, "seed": 0, "api_format": "seedance",
}
PUBLIC_IMAGE = "https://i.ibb.co/example/image.png"


class MediaIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.settings = app.Settings("https://modex.example.com", "test-modex-secret", "seedance-test")
        self.settings_patch = patch.object(app, "load_settings", return_value=self.settings)
        self.settings_patch.start()
        self.addCleanup(self.settings_patch.stop)

    def test_uploaded_image_is_used_as_first_frame_or_reference(self):
        for mode, role in [("image2video", "first_frame"), ("reference2video", "reference_image")]:
            with self.subTest(mode=mode), patch.object(app, "prepare_uploaded_image", return_value=PUBLIC_IMAGE) as upload:
                payload = app.build_payload(**(PARAMETERS | {
                    "mode": mode, "reference_video_urls": "https://cdn.example.com/input.mp4",
                }))
            self.assertEqual(payload["content"][0], {
                "type": "image_url", "role": role, "image_url": {"url": PUBLIC_IMAGE},
            })
            self.assertNotIn("local.png", str(payload))
            upload.assert_called_once_with("local.png")

    def test_invalid_reference_or_model_fails_before_upload(self):
        for changes in [
            {"model": ""}, {"duration": -1}, {"ratio": "unknown"},
            {"mode": "reference2video", "reference_video_urls": ""},
            {"mode": "reference2video", "reference_video_urls": "file:///video.mp4"},
        ]:
            with self.subTest(changes=changes), patch.object(app, "prepare_uploaded_image") as upload:
                with self.assertRaises(ValueError):
                    app.build_payload(**(PARAMETERS | changes))
                upload.assert_not_called()

    def test_invalid_modex_settings_prevent_image_upload(self):
        with patch.object(app, "load_settings", return_value=app.Settings("", "", "")), \
                patch.object(app, "prepare_uploaded_image") as upload:
            result = list(app.generate_video(**PARAMETERS))[-1]
        self.assertIn("MODEX_BASE_URL", result[0])
        upload.assert_not_called()

    def test_image_host_failure_never_submits_video(self):
        config = app.ImageHostingConfig(provider="imgbb", api_key="test-host-secret")
        with patch.object(app.ImageHostingConfig, "from_env", return_value=config), \
                patch.object(app.ImgBBImageHost, "upload_image", side_effect=app.ImageHostingError("上传失败")), \
                patch.object(app, "request_json") as request:
            result = list(app.generate_video(**PARAMETERS))[-1]
        self.assertIn("尚未提交视频", result[0])
        request.assert_not_called()

    def test_host_url_is_sent_once_and_recorded_for_reuse(self):
        with patch.object(app, "prepare_uploaded_image", return_value=PUBLIC_IMAGE) as upload, \
                patch.object(app, "request_json", return_value={
                    "video_url": "https://cdn.example.com/result.mp4", "status": "completed",
                }) as request, redirect_stdout(io.StringIO()):
            result = list(app.generate_video(**PARAMETERS))[-1]
        upload.assert_called_once()
        request.assert_called_once()
        self.assertEqual(request.call_args.args[-1]["content"][0]["image_url"]["url"], PUBLIC_IMAGE)
        self.assertEqual(result[2][0], {"stage": "image_upload", "response": {"image_url": PUBLIC_IMAGE}})

    def test_image_ui_preserves_partial_results_and_selection_indices(self):
        items = [{"path": None, "url": None, "error": "无效结果"},
                 {"path": None, "url": PUBLIC_IMAGE, "error": "下载失败"}]
        result = SimpleNamespace(paths=[], urls=[PUBLIC_IMAGE], items=items,
                                 errors=["图片 1 无效", "图片 2 下载失败"], summary={"count": 2})
        with patch.object(app, "generate_images", return_value=result) as generate:
            output = list(app.generate_images_for_ui("gpt-image-2.5-sunburst", "A lake", 2,
                                                     "1024x1024", "auto", "png"))[-1]
        generate.assert_called_once()
        self.assertEqual(generate.call_args.args[2]["model"], "gpt-image-2.5-sunburst")
        self.assertEqual(output[3], PUBLIC_IMAGE)
        self.assertEqual(output[5], items)
        self.assertEqual(output[6].value, "1")
        self.assertTrue(output[7].interactive)
        self.assertIn("不要", output[0])

    def test_transferring_base64_result_uses_local_path_and_clears_previous_url(self):
        with patch.object(app, "generate_video") as video, patch.object(app, "generate_images") as images:
            output = app.use_generated_image("0", [{"path": "saved.png", "url": None, "error": None}])
        self.assertEqual(output[:3], ("image2video", "", "saved.png"))
        self.assertEqual(output[5].selected, "video")
        video.assert_not_called()
        images.assert_not_called()

    def test_transferring_url_result_and_invalid_selection(self):
        output = app.use_generated_image("0", [{"path": None, "url": PUBLIC_IMAGE, "error": None}])
        self.assertEqual(output[:3], ("image2video", PUBLIC_IMAGE, None))
        for selection in [None, "-1", "1", "0.5"]:
            with self.subTest(selection=selection), self.assertRaises(app.gr.Error):
                app.use_generated_image(selection, [{"path": None, "url": PUBLIC_IMAGE}])

    def test_image_ui_errors_never_submit_or_retain_stale_selection(self):
        with patch.object(app, "generate_images") as generate:
            output = list(app.generate_images_for_ui("gpt-image-2.5-sunburst", "", 1,
                                                     "1024x1024", "auto", "png"))[-1]
        generate.assert_not_called()
        self.assertEqual(output[5], [])
        self.assertFalse(output[7].interactive)

    def test_ui_builds_with_independent_image_and_video_queues(self):
        demo = app.build_app()
        # Inspect registered functions, because Gradio omits internal queue IDs from public config.
        queues = {fn.concurrency_id for fn in demo.fns.values()}
        self.assertTrue({"modex_images", "modex_tasks"}.issubset(queues))

    def test_long_recovery_retains_upload_and_submit_evidence(self):
        evidence = [{"stage": "image_upload", "response": {"image_url": PUBLIC_IMAGE}},
                    {"stage": "submit", "response": {"task_id": "task-one"}}]
        history = evidence + [{"stage": "recovery", "response": {"status": "queued"}} for _ in range(239)]
        state = {"task_id": "task-one", "active": True, "started": 0,
                 "history": history, "api_format": "seedance", "video_url": ""}
        with patch.object(app.time, "monotonic", return_value=10), \
                patch.object(app, "request_json", return_value={"status": "processing"}):
            output = app.recover_task_for_ui(state)
        self.assertEqual(len(output[2]), 240)
        self.assertEqual(output[2][:2], evidence)


if __name__ == "__main__":
    unittest.main()
