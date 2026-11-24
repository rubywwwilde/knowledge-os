"""Test launcher: run the transport child's main function with a 1 ms owner-check interval.

The child is a separate process (`python -I -S model_transport.py`), so a constant changed in the test
process never reaches it. This launcher sets the constant in its own process and then calls `main`;
nothing the service reads takes part, and the product file is the one under test.
"""

import importlib.util
import os

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src", "memory_os", "model_transport.py")
spec = importlib.util.spec_from_file_location("model_transport", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.OWNER_CHECK_SECONDS = 0.001
module.main()
