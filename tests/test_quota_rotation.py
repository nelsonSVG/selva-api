"""Per-key quota rotation: detection, pauses, ordering, availability."""
import unittest

import health

PROVIDER = "quota-test-provider"
KEY_A = "AIza-test-key-A-quota-rotation"
KEY_B = "AIza-test-key-B-quota-rotation"
KEY_C = "AIza-test-key-C-quota-rotation"

GOOGLE_QUOTA_429 = (
    b'{"error": {"code": 429, "message": "Resource has been exhausted '
    b'(e.g. check quota).", "status": "RESOURCE_EXHAUSTED"}}'
)
GOOGLE_DAILY_403 = (
    b'{"error": {"code": 403, "message": "Quota exceeded for quota metric '
    b'GeneratesRequestsPerDayPerProjectPerModel-FreeTier", "status": "PERMISSION_DENIED"}}'
)
BAD_REQUEST = b'{"error": {"code": 400, "message": "model is not specified"}}'
DEAD_KEY = b'{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}'


def _reset():
    with health._lock:
        for store in (health._cooldowns, health._key_cooldowns):
            for alias in [a for a in store if a.startswith(PROVIDER)]:
                store.pop(alias, None)


class QuotaDetectionTests(unittest.TestCase):
    def test_google_quota_bodies(self):
        self.assertTrue(health.looks_like_quota(GOOGLE_QUOTA_429))
        self.assertTrue(health.looks_like_quota(GOOGLE_DAILY_403))

    def test_non_quota_bodies(self):
        self.assertFalse(health.looks_like_quota(BAD_REQUEST))
        self.assertFalse(health.looks_like_quota(b""))
        self.assertFalse(health.looks_like_quota(None))

    def test_dead_key_detection(self):
        self.assertTrue(health.looks_like_auth_dead(DEAD_KEY))
        self.assertFalse(health.looks_like_auth_dead(GOOGLE_QUOTA_429))


class PerKeyCooldownTests(unittest.TestCase):
    def setUp(self):
        _reset()

    def tearDown(self):
        _reset()

    def test_quota_pauses_only_that_key(self):
        seconds = health.record_key_result(PROVIDER, KEY_A, 429, quota=True)
        self.assertEqual(seconds, health.QUOTA_KEY_COOLDOWN_SECONDS)
        self.assertGreater(health.key_cooldown_remaining(PROVIDER, KEY_A), 3000)
        self.assertEqual(health.key_cooldown_remaining(PROVIDER, KEY_B), 0)
        self.assertTrue(health.any_key_available(PROVIDER, [KEY_A, KEY_B]))

    def test_all_keys_exhausted_means_none_available(self):
        for key in (KEY_A, KEY_B):
            health.record_key_result(PROVIDER, key, 403, quota=True)
        self.assertFalse(health.any_key_available(PROVIDER, [KEY_A, KEY_B]))

    def test_order_keys_puts_healthy_first_stably(self):
        health.record_key_result(PROVIDER, KEY_A, 429, quota=True)
        ordered = health.order_keys(PROVIDER, [KEY_A, KEY_B, KEY_C])
        self.assertEqual([k for _, k in ordered], [KEY_B, KEY_C, KEY_A])
        self.assertEqual([i for i, _ in ordered], [1, 2, 0])

    def test_success_clears_pause(self):
        health.record_key_result(PROVIDER, KEY_A, 429, quota=True)
        health.record_key_result(PROVIDER, KEY_A, 200)
        self.assertEqual(health.key_cooldown_remaining(PROVIDER, KEY_A), 0)

    def test_plain_429_pauses_briefly_and_retry_after_wins(self):
        self.assertEqual(health.record_key_result(PROVIDER, KEY_A, 429), 60)
        self.assertEqual(
            health.record_key_result(PROVIDER, KEY_B, 429, quota=True, retry_after=120),
            120,
        )

    def test_quota_does_not_pause_the_model(self):
        health.record_runtime_result(PROVIDER, "some-model", 429, 10, quota=True)
        self.assertEqual(health.cooldown_remaining(PROVIDER, "some-model"), 0)

    def test_fingerprint_never_contains_the_key(self):
        fp = health.key_fingerprint(KEY_A)
        self.assertNotIn(KEY_A, fp)
        self.assertEqual(len(fp), 12)


if __name__ == "__main__":
    unittest.main()
