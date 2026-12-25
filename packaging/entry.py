"""PyInstaller entry point (absolute import; __main__.py uses relative)."""
from hyprutility.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
