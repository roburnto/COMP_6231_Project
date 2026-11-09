"""Location of complete gzip members within a file's bytes."""

import zlib

# 31 selects the gzip container format in zlib.
_GZIP_WBITS = 31


def member_boundaries(data: bytes) -> list[int]:
    """Find the complete gzip members in a byte string.

    Args:
        data: Bytes holding zero or more concatenated gzip members.

    Returns:
        The start offset of each complete member, followed by the end offset
        of the last one. A result of [0] means there are no complete members.
    """
    view = memoryview(data)
    boundaries = [0]
    while boundaries[-1] < len(data):
        decompressor = zlib.decompressobj(wbits=_GZIP_WBITS)
        try:
            decompressor.decompress(view[boundaries[-1] :])
        except zlib.error:
            break
        if not decompressor.eof:
            break
        boundaries.append(len(data) - len(decompressor.unused_data))
    return boundaries
