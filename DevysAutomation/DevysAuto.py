"""
Lets any script in this project `import DevysAuto as auto`.
Run this file by itself to open the helper.
"""

import os
import sys

_module_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "DevysAutomationModule")
if _module_dir not in sys.path:
    sys.path.insert(0, _module_dir)

from devys_auto import *  # noqa: E402,F403

if __name__ == "__main__":
    helper()  # noqa: F405
