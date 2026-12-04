import sys
from pathlib import Path

# Ensure the project root is on sys.path even when launched from another directory
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from game.app import run_game  # noqa: E402

if __name__ == "__main__":
    run_game()

### ENJOY :D ###

