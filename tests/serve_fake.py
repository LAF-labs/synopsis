"""The whole server with fake models, for the browser tests. Run: python tests/serve_fake.py PORT"""

import sys
import tempfile
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).parent))

from fakes import fake_services
from synopsis.app import create_app

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        uvicorn.run(create_app(fake_services(Path(folder))), host="127.0.0.1", port=int(sys.argv[1]), log_level="error")
