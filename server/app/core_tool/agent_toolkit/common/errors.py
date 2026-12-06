from typing import Any


if hasattr(__builtins__, "ExceptionGroup"):
    _ExceptionGroup = ExceptionGroup  # type: ignore[name-defined]
else:
    class _ExceptionGroup(BaseException):
        def __init__(self, message: str, exceptions: list[BaseException]):
            self.message = message
            self.exceptions = exceptions
            self.args = (message,)


def enhance_error(err: BaseException, prefix: str = "") -> BaseException:
    exc_type = type(err)
    if exc_type.__name__ == "ExceptionGroup" and hasattr(err, "exceptions"):
        new_msg = f"{prefix}: {err}" if prefix else str(err)
        new_exceptions = [enhance_error(exc, prefix) for exc in err.exceptions]  # type: ignore[attr-defined]
        return _ExceptionGroup(new_msg, new_exceptions)
    try:
        msg = f"{prefix}: {err}" if prefix else str(err)
        new_exc: BaseException = exc_type(msg)
        new_exc.__cause__ = err.__cause__
        new_exc.__context__ = err.__context__
        return new_exc
    except Exception:
        return RuntimeError(f"{prefix}: {err}" if prefix else str(err))
