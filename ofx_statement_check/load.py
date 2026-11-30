from typing import Callable, Optional


class InputError(Exception):
    pass


def _read_bytes(path: str, limit: int) -> bytes:
    with open(path, 'rb') as stream:
        return stream.read(limit)


def read_text(path: str, read_bytes: Optional[Callable[[str, int], bytes]] = None) -> str:
    try:
        data = (read_bytes or _read_bytes)(path, 4194305)
    except OSError:
        raise InputError('cannot read file') from None
    if len(data) > 4194304:
        raise InputError('file is too large')
    if data.startswith(b'\xef\xbb\xbf'):
        data = data[3:]
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        raise InputError('file is not valid UTF-8') from None
