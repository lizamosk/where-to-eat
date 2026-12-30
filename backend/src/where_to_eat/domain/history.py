from datetime import datetime, timedelta

KEEP_SEARCHES_FOR = timedelta(days=365)


def milliseconds(since: datetime, until: datetime) -> int:
    return (until - since) // timedelta(milliseconds=1)


def error_name(error: BaseException) -> str:
    cause = f": {type(error.__cause__).__name__}" if error.__cause__ else ""
    return type(error).__name__ + cause
