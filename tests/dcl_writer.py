"""The PKWARE Data Compression Library's Implode (ZIP method 10) encoder, for tests only: no modern tool
writes it, so the decoder has nothing real to read. The three trees are the format's own, so this takes
its codes from the decoder's tables and sends them the way the format does: a bit per token (zero for a
literal, one for a reference), the codes most significant bit first in a stream of bytes read least
significant first, and a length of 519 at the end.
"""

from packport.dclimplode import (
    DISTANCE_LENGTHS,
    END,
    LENGTH_BASE,
    LENGTH_EXTRA,
    LENGTH_LENGTHS,
    LITERAL_LENGTHS,
    _tree,
)


class _Writer:
    def __init__(self) -> None:
        self.out = bytearray()
        self.acc = 0
        self.have = 0

    def put(self, value: int, bits: int) -> None:
        """A number, least significant bit first."""
        self.acc |= value << self.have
        self.have += bits
        while self.have >= 8:
            self.out.append(self.acc & 0xFF)
            self.acc >>= 8
            self.have -= 8

    def code(self, pair: tuple[int, int]) -> None:
        """A tree's code (length, value), most significant bit first."""
        length, value = pair
        for shift in range(length - 1, -1, -1):
            self.put(value >> shift & 1, 1)

    def done(self) -> bytes:
        if self.have:
            self.out.append(self.acc & 0xFF)
        return bytes(self.out)


def _codes() -> dict[str, dict[int, tuple[int, int]]]:
    """{name: {symbol: (length, code)}} for the format's three fixed trees."""
    codes = {}
    for name, rep, count in (("literal", LITERAL_LENGTHS, 256), ("length", LENGTH_LENGTHS, 16),
                             ("distance", DISTANCE_LENGTHS, 64)):
        codes[name] = {value: (length, code) for (length, code), value in _tree(rep, count).items()}
    return codes


def _length_symbol(length: int) -> int:
    """The length tree's symbol whose range of lengths holds this one."""
    return max(symbol for symbol in range(16)
               if LENGTH_BASE[symbol] <= length <= LENGTH_BASE[symbol] + (1 << LENGTH_EXTRA[symbol]) - 1)


def implode_encode(data: bytes, literals: bool = False, window_bits: int = 6) -> bytes:
    """data packed as a DCL Implode stream, with its literals coded by the tree or as plain bytes."""
    codes = _codes()
    writer = _Writer()
    writer.put(1 if literals else 0, 8)
    writer.put(window_bits, 8)
    window = 1 << (window_bits + 6)
    at = 0
    while at < len(data):
        best_length = best_distance = 0
        limit = min(END - 1, len(data) - at)  # a length of 519 would end the stream
        if limit >= 2:
            for start in range(max(0, at - window), at):
                length = 0
                while length < limit and data[start + length] == data[at + length]:
                    length += 1
                if length > best_length:
                    best_length, best_distance = length, at - start
        if best_length >= 3 or (best_length == 2 and best_distance <= 256):
            # a two-byte match sends only two distance bits, so it reaches no further than 256 bytes
            symbol = _length_symbol(best_length)
            writer.put(1, 1)
            writer.code(codes["length"][symbol])
            writer.put(best_length - LENGTH_BASE[symbol], LENGTH_EXTRA[symbol])
            extra = 2 if best_length == 2 else window_bits
            distance = best_distance - 1
            writer.code(codes["distance"][distance >> extra])
            writer.put(distance & ((1 << extra) - 1), extra)
            at += best_length
        else:
            writer.put(0, 1)
            if literals:
                writer.code(codes["literal"][data[at]])
            else:
                writer.put(data[at], 8)
            at += 1
    writer.put(1, 1)  # the end of the stream: a length of 519
    writer.code(codes["length"][15])
    writer.put(255, 8)
    return writer.done()
