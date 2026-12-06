import importlib.util
import subprocess
import sys
from typing import Optional

from .logger import logger


def is_package_installed(package_or_import_name: str) -> bool:
    return importlib.util.find_spec(package_or_import_name) is not None


def install_package(package_name: str,
                    import_name: Optional[str] = None,
                    extend_module: Optional[str] = None) -> None:
    if import_name is None:
        import_name = package_name

    final_package = package_name
    if extend_module:
        final_package = f"{package_name}[{extend_module}]"

    if is_package_installed(import_name):
        logger.info(f"Package {import_name} is already installed.")
        return

    subprocess.check_call([sys.executable, "-m", "pip", "install", final_package])
    logger.info(f"Package {final_package} installed successfully.")
