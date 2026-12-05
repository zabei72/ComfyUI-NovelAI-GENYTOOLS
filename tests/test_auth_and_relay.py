import base64
import importlib.util
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
import requests
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_auth_relay_test_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_auth_relay_test_pkg", PKG)
SPEC.loader.exec_module(PKG)

from nai_auth_relay_test_pkg import account_patch, client_patch  # noqa: F401
from nai_auth_relay_test_pkg.account import AccountCache, normalize_subscription
from nai_auth_relay_test_pkg.auth_config import (
    AccountStore,
    AuthConfigError,
    OFFICIAL_IMAGE_BASE,
    OFFICIAL_LOGIN_URL,
    derive_novelai_access_key,
    normalize_novelai_base_url,
    normalize_v1_base,
    official_novelai_login,
    relay_models_url,
    validate_account_connection,
    validate_base_url,
)
from nai_auth_relay_test_pkg.nai_client import (
    MODEL_FULL,
    NovelAIClient,
    NovelAIError,
    build_generation_payload,
)


def _png_bytes(color=(10, 20, 30), size=(64, 64)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _zip_png_bytes(color=(10, 20, 30), size=(64, 64)) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("image_0.png", _png_bytes(color, size))
    return buf.getvalue()


class FakeResponse:
    def __init__(self, status=200, *, json_data=None, content=b"", text="", headers=None):
        self.status_code = status
        self._json = json_data
        self.content = content
        self.text = text if text else (json.dumps(json_data) if json_data is not None else "")
        self.headers = headers or {}
        self.ok = 200 <= status < 300

    def json(self):
        if self._json is not None:
            return self._json
        return json.loads(self.text)


class FakeSession:
    def __init__(self, post_responses=None, get_responses=None):
        self.post_responses = list(post_responses or [])
        self.get_responses = list(get_responses or [])
        self.post_calls = []
        self.get_calls = []

    def post(self, url, **kwargs):
        self.post_calls.append((url, kwargs))
        item = self.post_responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def get(self, url, **kwargs):
        self.get_calls.append((url, kwargs))
        item = self.get_responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _gen_settings(width=64, height=64):
    return {
        "model": MODEL_FULL,
        "width": width,
        "height": height,
        "steps": 23,
        "scale": 5.0,
        "seed": 12345,
        "n_samples": 1,
        "sampler": "k_euler_ancestral",
        "noise_schedule": "karras",
    }


class AuthConfigTests(unittest.TestCase):
    def test_derive_access_key_matches_novelai_spec(self):
        k1 = derive_novelai_access_key("user@example.com", "my-passw0rd-🔑")
        k2 = derive_novelai_access_key("user@example.com", "my-passw0rd-🔑")
        k3 = derive_novelai_access_key("other@example.com", "my-passw0rd-🔑")
        self.assertEqual(k1, k2)
        self.assertNotEqual(k1, k3)
        self.assertEqual(len(k1), 64)
        self.assertRegex(k1, r"^[A-Za-z0-9_-]{64}$")

    def test_official_login_flows(self):
        ok_session = FakeSession(post_responses=[FakeResponse(201, json_data={"accessToken": "tok-123"})])
        ok = official_novelai_login("a@b.com", "secret-pw", session=ok_session)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["token"], "tok-123")
        self.assertEqual(ok_session.post_calls[0][0], OFFICIAL_LOGIN_URL)
        self.assertNotIn("secret-pw", json.dumps(ok_session.post_calls[0][1]))

        bad_session = FakeSession(post_responses=[FakeResponse(401, json_data={"message": "Unauthorized"})])
        bad = official_novelai_login("a@b.com", "secret-pw", session=bad_session)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["code"], "auth")

        otp_res = official_novelai_login("a@b.com", "secret-pw", otp="123456")
        self.assertFalse(otp_res["ok"])
        self.assertEqual(otp_res["code"], "otp-unsupported")

        twofa_session = FakeSession(post_responses=[FakeResponse(401, json_data={"otpRequired": True})])
        twofa = official_novelai_login("a@b.com", "secret-pw", session=twofa_session)
        self.assertEqual(twofa["code"], "otp-unsupported")

        rl_session = FakeSession(post_responses=[FakeResponse(429, text="rate limit")])
        self.assertEqual(official_novelai_login("a@b.com", "secret-pw", session=rl_session)["code"], "rate-limited")

        cf_session = FakeSession(post_responses=[FakeResponse(403, text="<html>Cloudflare captcha</html>")])
        self.assertEqual(official_novelai_login("a@b.com", "secret-pw", session=cf_session)["code"], "challenge")

        net_session = FakeSession(post_responses=[requests.ConnectionError("boom")])
        self.assertEqual(official_novelai_login("a@b.com", "secret-pw", session=net_session)["code"], "network")

    def test_url_normalization_and_validation(self):
        self.assertEqual(
            normalize_novelai_base_url("https://nai.langbai.cc/ai/generate-image"),
            "https://nai.langbai.cc",
        )
        self.assertEqual(
            normalize_novelai_base_url("http://127.0.0.1:8080/proxy/user/subscription"),
            "http://127.0.0.1:8080/proxy",
        )
        self.assertEqual(normalize_v1_base("https://relay.test/prefix/v1/images/generations"), "https://relay.test/prefix/v1")
        self.assertEqual(normalize_v1_base("https://relay.test/prefix"), "https://relay.test/prefix/v1")
        self.assertEqual(relay_models_url("https://relay.test/v1"), "https://relay.test/v1/models")
        self.assertEqual(relay_models_url("https://relay.test"), "https://relay.test/v1/models")

        self.assertEqual(
            validate_base_url("http://127.0.0.1:8080", method="relay", expected_official_host="image.novelai.net"),
            "http://127.0.0.1:8080",
        )
        with self.assertRaises(AuthConfigError):
            validate_base_url("https://image.novelai.net", method="relay", expected_official_host="image.novelai.net")
        with self.assertRaises(AuthConfigError):
            validate_base_url("https://relay.test/dashboard", method="relay", expected_official_host="image.novelai.net")

    def test_account_store_crud_and_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AccountStore(Path(tmp) / "accounts.json")
            a1 = store.save_account({"label": "官方主号", "method": "token", "token": "pst-secret-123456"})
            self.assertTrue(a1["active"])
            self.assertNotIn("pst-secret-123456", json.dumps(a1))

            r1 = store.save_account({
                "label": "本地中转",
                "method": "relay",
                "relay_protocol": "native",
                "image_base_url": "http://127.0.0.1:8080/ai/generate-image",
                "token": "relay-secret-abcdef",
            })
            self.assertTrue(r1["active"])
            self.assertEqual(r1["image_base_url"], "http://127.0.0.1:8080")
            self.assertEqual(store.get_active()["token"], "relay-secret-abcdef")

            # Editing without re-entering token preserves the stored token.
            r1_upd = store.save_account({"id": r1["id"], "label": "本地自建改名", "method": "relay", "image_base_url": "http://127.0.0.1:8080"})
            self.assertEqual(r1_upd["label"], "本地自建改名")
            self.assertEqual(store.get_account(r1["id"])["token"], "relay-secret-abcdef")

            # One-click switch back to first account
            store.activate(a1["id"])
            self.assertEqual(store.get_active()["id"], a1["id"])
            pub = store.list_public()
            self.assertEqual(pub["active_id"], a1["id"])
            self.assertNotIn("pst-secret-123456", json.dumps(pub))
            self.assertNotIn("relay-secret-abcdef", json.dumps(pub))

            # Delete active falls back cleanly
            after_del = store.delete(a1["id"])
            self.assertEqual(len(after_del["accounts"]), 1)
            self.assertEqual(after_del["active_id"], r1["id"])

    def test_client_native_relay_routes_and_retry_after(self):
        profile = {
            "id": "r1",
            "label": "自建原生站",
            "method": "relay",
            "token": "relay-tok",
            "image_base_url": "http://127.0.0.1:8080/nai",
            "api_base_url": "http://127.0.0.1:8080/nai",
            "relay_protocol": "native",
            "relay_model": "",
        }
        zip_bytes = _zip_png_bytes((40, 50, 60), (64, 64))
        sleeps = []
        session = FakeSession(
            post_responses=[
                FakeResponse(429, text='{"error":{"code":"QUEUE_FULL"}}', headers={"Retry-After": "4"}),
                FakeResponse(200, content=zip_bytes),
                FakeResponse(200, content=b"vibe-raw-bytes"),
                FakeResponse(200, content=zip_bytes),
                FakeResponse(200, content=_png_bytes((1, 2, 3), (128, 128))),
                FakeResponse(200, json_data={"cost": 0}),
                FakeResponse(200, json_data={"tags": [{"tag": "1girl"}]}),
            ]
        )
        client = NovelAIClient(
            lambda: "fallback",
            session=session,
            sleep=lambda s: sleeps.append(s),
            profile_provider=lambda: profile,
        )
        payload, _ = build_generation_payload("1girl", "", _gen_settings(64, 64))
        imgs = client.generate(payload)
        self.assertEqual(len(imgs), 1)
        self.assertEqual(sleeps, [4.0])
        self.assertEqual(session.post_calls[0][0], "http://127.0.0.1:8080/nai/ai/generate-image")
        self.assertEqual(session.post_calls[0][1]["headers"]["Authorization"], "Bearer relay-tok")

        vibe_b64 = client.encode_vibe(np.zeros((64, 64, 3), np.float32), 1.0, MODEL_FULL)
        self.assertEqual(base64.b64decode(vibe_b64), b"vibe-raw-bytes")
        self.assertEqual(session.post_calls[2][0], "http://127.0.0.1:8080/nai/ai/encode-vibe")

        client.director("lineart", np.zeros((1024, 1024, 3), np.float32))
        self.assertEqual(session.post_calls[3][0], "http://127.0.0.1:8080/nai/ai/augment-image")

        up = client.upscale(np.zeros((64, 64, 3), np.float32))
        self.assertEqual(up.shape[:2], (128, 128))
        self.assertEqual(session.post_calls[4][0], "http://127.0.0.1:8080/nai/ai/upscale")

        self.assertEqual(client.price({"test": 1}), {"cost": 0})
        self.assertEqual(session.post_calls[5][0], "http://127.0.0.1:8080/nai/ai/generate-image/request-price")

        self.assertEqual(client.suggest_tags("1girl", MODEL_FULL)["tags"][0]["tag"], "1girl")
        self.assertEqual(session.post_calls[6][0], "http://127.0.0.1:8080/nai/ai/generate-image/suggest-tags")

    def test_client_openai_images_relay_and_guardrails(self):
        profile = {
            "id": "oa1",
            "label": "公益 OpenAI 站",
            "method": "relay",
            "token": "oa-secret-key",
            "image_base_url": "https://relay.example.com/v1",
            "api_base_url": "https://relay.example.com/v1",
            "relay_protocol": "openai-images",
            "relay_model": "nai-diffusion-5-full",
        }
        b64_img = base64.b64encode(_png_bytes((77, 88, 99), (64, 64))).decode("ascii")
        session = FakeSession(
            post_responses=[
                FakeResponse(200, json_data={"data": [{"b64_json": b64_img}]}),
                FakeResponse(200, json_data={"data": [{"url": "https://cdn.example.com/out.png"}]}),
            ],
            get_responses=[FakeResponse(200, content=_png_bytes((11, 22, 33), (64, 64)))],
        )
        client = NovelAIClient(lambda: "", session=session, profile_provider=lambda: profile)
        payload, _ = build_generation_payload("1girl", "", _gen_settings(512, 768))
        res1 = client.generate(payload)
        self.assertEqual(res1[0][1].shape, (64, 64, 3))
        self.assertEqual(session.post_calls[0][0], "https://relay.example.com/v1/images/generations")
        self.assertEqual(session.post_calls[0][1]["json"]["model"], "nai-diffusion-5-full")
        self.assertEqual(session.post_calls[0][1]["json"]["size"], "512x768")

        res2 = client.generate(payload)
        self.assertEqual(res2[0][1].shape, (64, 64, 3))
        # Ensure CDN download never includes relay Authorization header
        self.assertEqual(session.get_calls[0][0], "https://cdn.example.com/out.png")
        self.assertNotIn("headers", session.get_calls[0][1])

        with self.assertRaises(NovelAIError):
            client.upscale(np.zeros((64, 64, 3), np.float32))
        with self.assertRaises(NovelAIError):
            client.img2img(np.zeros((64, 64, 3), np.float32), payload)

    def test_account_cache_and_validation_probes(self):
        nested = normalize_subscription({
            "subscription": {
                "tier": 4,
                "active": True,
                "trainingStepsLeft": {"fixedTrainingStepsLeft": 10000, "purchasedTrainingSteps": 500},
                "usage": {"percent": 100.0, "timeUntilNextPercent": 86400},
            }
        })
        self.assertEqual(nested["tier"], "Opus")
        self.assertEqual(nested["total_anlas"], 10500)
        self.assertTrue(nested["opus_usage"]["available"])

        probe_session = FakeSession(
            get_responses=[
                FakeResponse(404),
                FakeResponse(404),
                FakeResponse(404),
            ]
        )
        probe = validate_account_connection(
            {"label": "简易公益站", "method": "relay", "relay_protocol": "native", "image_base_url": "https://free.example.com", "token": "k1"},
            session=probe_session,
        )
        self.assertTrue(probe["ok"])
        self.assertEqual(probe["code"], "no-status-route")

        # Switching active profile invalidates AccountCache automatically
        current = {"id": "p1", "label": "站A", "method": "relay", "relay_protocol": "openai-images", "image_base_url": "https://a.test/v1", "api_base_url": "https://a.test/v1", "token": "kA", "relay_model": "m1"}
        cache = AccountCache(lambda: current["token"], profile_provider=lambda: current)
        s1 = cache.get()
        self.assertIn("站A", s1["summary"])
        current = {"id": "p2", "label": "站B", "method": "relay", "relay_protocol": "openai-images", "image_base_url": "https://b.test/v1", "api_base_url": "https://b.test/v1", "token": "kB", "relay_model": "m2"}
        s2 = cache.get()
        self.assertIn("站B", s2["summary"])


if __name__ == "__main__":
    unittest.main()
