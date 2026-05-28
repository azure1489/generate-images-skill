import unittest

import conftest_path  # noqa: F401  (side-effect: adds scripts/ to sys.path)
import generate_image  # noqa: F401  (smoke-import only for now)


class SmokeImport(unittest.TestCase):
    def test_module_imports(self):
        self.assertTrue(hasattr(generate_image, "main"))


if __name__ == "__main__":
    unittest.main()
