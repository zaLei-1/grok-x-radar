"""Entry point so ``python -m grok_x_radar`` works."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
