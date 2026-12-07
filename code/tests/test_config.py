import tomllib
import unittest
from pathlib import Path

STREAMLIT_CONFIG = Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml"


class StreamlitConfigTest(unittest.TestCase):
    def test_error_details_hidden(self):
        with open(STREAMLIT_CONFIG, "rb") as f:
            self.assertIs(tomllib.load(f)["client"]["showErrorDetails"], False)


if __name__ == "__main__":
    unittest.main()
