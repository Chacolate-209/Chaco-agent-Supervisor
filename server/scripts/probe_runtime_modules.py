import importlib
import sys


def main() -> int:
    modules = sys.argv[1:]
    if not modules:
        print("No modules provided.")
        return 1

    failed = []
    for name in modules:
        try:
            importlib.import_module(name)
            print(f"OK {name}")
        except Exception as exc:
            failed.append(name)
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
