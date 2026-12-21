"""earcheck.py: the language a song is listened to in for the check by ear."""
import unittest

from tests import _env  # noqa: F401  (must come first: throwaway folders)
import earcheck


def lines(native, latin):
    return [{"words": [[0, 1, "x"]], "orig": "字"} for _ in range(native)] + [{"words": [[0, 1, "x"]]} for _ in range(latin)]


class HeardLanguage(unittest.TestCase):
    def test_cantonese_stays_cantonese(self):
        # heard as "zh" its words are spelled in pinyin, which never matches lines shown in jyutping
        self.assertEqual(earcheck.heard_language(lines(10, 0), "yue"), "yue")

    def test_mostly_english_with_a_native_chorus(self):
        self.assertEqual(earcheck.heard_language(lines(2, 10), "ja"), "en")

    def test_romanized_only_lets_whisper_decide(self):
        self.assertIsNone(earcheck.heard_language(lines(0, 10), "ko"))

    def test_others_as_they_are(self):
        for k in ("de", "en", "zh", None):
            self.assertEqual(earcheck.heard_language(lines(10, 0), k), k)


if __name__ == "__main__":
    unittest.main()
