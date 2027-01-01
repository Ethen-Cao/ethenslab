"""Read-only disclosure checks on generated artifacts. Never log the matched data."""

from base64 import b64decode
from bisect import bisect_right
import gzip
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import unquote_to_bytes
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo
import zlib

import topology
from project import read, require

PRESENTATION = ("hero.png", "exploded.png", "macro.png", "viewer.html", "demo.mp4", "product.glb")
EDITABLE = ("product.blend", "product.step")
KNOWN = {
    *PRESENTATION,
    *EDITABLE,
    "demo.zip",
    "scene.json",
    "system.drawio",
    "system.png",
    "rendered.json",
    "hero.json",
    "exploded.json",
    "web-hero.json",
    "web-exploded.json",
    "web-hero.png",
    "web-exploded.png",
}
LIMIT = 512 * 1024**2
MODEL = b'<script type="application/json" id="model">'
PATHS = (
    b"/home/",
    b"/users/",
    b"/root/",
    b"/tmp/",
    b"/private/var/",
    b"/var/tmp/",
    b"/volumes/",
    b"/mnt/",
    b"/run/user/",
    b"/.local/",
    b"/.codex/",
    b"file://",
    b"wxid_",
    b"xwechat_files/",
)
# Single slash after a drive, so ordinary URLs do not trigger the check.
DRIVE = re.compile(rb"(?<![a-z0-9\x80-\xff])[a-z]:/[^/\\\x00-\x1f\"?*:<>|]{1,255}(?:/|[\x00\"'<>]|$)")
UNC = re.compile(rb"\\\\[a-z0-9_.\x80-\xff-]+\\[a-z0-9_. \x80-\xff-]+", re.I)
TAIL = re.compile(rb"//[^\0\r\n]{0,80}\0[a-zA-Z0-9_.-]{0,80}/[a-zA-Z0-9_.\x80-\xff-]+/")


def terms():
    """Optional private word list stays outside the exported manifest and source."""
    source = os.environ.get("HARDWARE_3D_PRIVATE_TERMS")
    if not source:
        return ()
    try:
        rows = Path(source).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        raise ValueError("Cannot read HARDWARE_3D_PRIVATE_TERMS") from None
    result = tuple(x.strip().encode().lower().replace(b"\\", b"/") for x in rows if x.strip())
    require(result, "Empty HARDWARE_3D_PRIVATE_TERMS")
    return result


# Blender 5, little-endian BHead with 64-bit sizes and element counts.
_BHEAD = struct.Struct("<4sIQQQ")
_FLOAT3 = struct.Struct("<fff")


def _mesh_positions(data):
    """Recognize raw position arrays only in a complete, supported block chain.

    Follow block sizes, never a byte search for DATA. A packed file or a string
    can contain an entire look-alike header. Unrecognized layouts get no relief.
    """
    if not re.match(rb"BLENDER17-01v05[0-9]{2}", data):
        return ()
    cursor = 17
    positions = []
    mesh = position_name = dna = False
    while cursor + _BHEAD.size <= len(data):
        code, sdna, _, size, count = _BHEAD.unpack_from(data, cursor)
        start = cursor + _BHEAD.size
        cursor = start + size
        if code == b"ENDB":
            return positions if dna and not (sdna or size or count) and cursor == len(data) else ()
        if dna or not size or not count or cursor > len(data):
            return ()
        if code == b"DNA1":
            if sdna or count != 1 or size < 8 or not data.startswith(b"SDNANAME", start):
                return ()
            dna = True
        if code != b"DATA":
            mesh = code == b"ME\0\0" and sdna != 0 and count == 1
        raw = mesh and code == b"DATA" and sdna == 0 and count == 1
        if position_name and raw and size % _FLOAT3.size == 0:
            positions.append((start, cursor))
        position_name = raw and size == 9 and data[start:cursor] == b"position\0"
    return ()


def _coordinate_fragment(data, match, positions):
    """A minimal drive token may span two floats. Retain genuine string boundaries."""
    i, end = match.span()
    if end - i != 5 or data[end - 1] or not i:
        return False
    previous = data[i - 1]
    if not 0 < previous < 32 or previous in b"\t\n\v\f\r":
        return False
    index = bisect_right(positions, i, key=lambda pair: pair[0]) - 1
    if index < 0:
        return False
    begin, stop = positions[index]
    if i <= begin or end > stop:
        return False
    first = i - (i - begin) % _FLOAT3.size
    return all(
        math.isfinite(v)
        for offset in range(first, end, _FLOAT3.size)
        for v in _FLOAT3.unpack_from(data, offset)
    )


def _glb_positions(model, data):
    """Only grant numeric context to the tightly packed POSITION layout in geometry.glb."""
    if len(data) < 8 or struct.unpack_from("<I4s", data) != (len(data) - 8, b"BIN\0"):
        return ()
    try:
        if model["buffers"] != [{"byteLength": len(data) - 8}] or model.get("images"):
            return ()
        ids = {
            primitive["attributes"]["POSITION"]
            for mesh in model["meshes"]
            for primitive in mesh["primitives"]
        }
        ranges = []
        start = 8
        for index, (view, attr) in enumerate(zip(model["bufferViews"], model["accessors"], strict=True)):
            length = view["byteLength"]
            if (
                type(length) is not int
                or length <= 0
                or length % 4
                or view["byteOffset"] != start - 8
                or view["buffer"] != 0
                or "byteStride" in view
                or attr["bufferView"] != index
            ):
                return ()
            if (
                index in ids
                and view["target"] == 34962
                and attr["type"] == "VEC3"
                and attr["componentType"] == 5126
                and "sparse" not in attr
                and attr.get("byteOffset", 0) == 0
                and type(attr["count"]) is int
                and attr["count"] * _FLOAT3.size == length
            ):
                lo, hi = attr["min"], attr["max"]
                if len(lo) == len(hi) == 3 and all(math.isfinite(v) for v in (*lo, *hi)):
                    ranges.append((start, start + length, lo, hi))
            start += length
        return ranges if start == len(data) else ()
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return ()


def _glb_fragment(data, match, positions):
    """A short drive token may span the high bytes of Z and the next X, ending in its exponent."""
    i, end = match.span()
    if end - i != 6 or data[end - 1] not in b"<>" or data[i - 1] in b"\0 \t\r\n\"'=":
        return False
    index = bisect_right(positions, i, key=lambda pair: pair[0]) - 1
    if index < 0:
        return False
    start, stop, lo, hi = positions[index]
    if (i - start) % _FLOAT3.size != 10 or end + 8 > stop:
        return False
    a = _FLOAT3.unpack_from(data, i - 10)
    b = _FLOAT3.unpack_from(data, end - 4)
    return a[2] in (lo[2], hi[2]) and all(
        lo[axis] <= value <= hi[axis] for point in (a, b) for axis, value in enumerate(point)
    )


def _wide_windows_path(data, codec):
    """Decode bounded candidates at any byte offset in a packed file or font."""
    for separator, pattern in ((":\\", DRIVE), (":/", DRIVE), ("\\\\", UNC)):
        needle = separator.encode(codec)
        offset = data.find(needle)
        while offset >= 0:
            start = offset - 2 if pattern is DRIVE else offset
            offset = data.find(needle, offset + 1)
            if start < 0:
                continue
            # A scheme ending in a letter (such as https) is not a drive.
            if pattern is DRIVE and start >= 2:
                prior = data[start - 2 : start].decode(codec, errors="replace")
                if prior.isascii() and prior.isalnum():
                    continue
            # Opposite-endian scans can be shifted by one byte. Ignore a
            # partial last code unit so it cannot turn a bare root into a file.
            text = data[start : start + 1024].decode(codec, errors="ignore").partition("\0")[0]
            candidate = text.encode().lower()
            if pattern is DRIVE:
                candidate = candidate.replace(b"\\", b"/")
            if pattern.match(candidate):
                return True
    return False


def _coded_picture(data, avcc, start, end, units):
    """Prove a short binary coincidence affects decoded pixels, not a text field.

    Only handle the encoder's four-byte AVC lengths and a single SPS/PPS pair.
    Decode from the last IDR through the suspect picture. No file is modified.
    """
    if not units or len(units) > 256 or units[-1][1] - units[0][0] > 32 * 1024**2:
        return False
    if len(avcc) < 10 or avcc[0] != 1 or avcc[4:6] != b"\xff\xe1":
        return False
    stream = bytearray()
    prefix = b"\0\0\0\1"
    pos = 6
    for kind in (7, 8):
        if kind == 8:
            if avcc[pos : pos + 1] != b"\1":
                return False
            pos += 1
        size = int.from_bytes(avcc[pos : pos + 2], "big")
        pos += 2
        if not size or pos + size > len(avcc) or avcc[pos] & 31 != kind:
            return False
        stream += prefix + avcc[pos : pos + size]
        pos += size
    lo, hi = units[-1]
    # Both adjacent windows must contain binary data. Keep standalone names,
    # plausible directory continuations and paths near the slice boundaries.
    if start - lo < 64 or hi - end < 64 or (data[lo] & 31) not in (1, 5):
        return False
    if any(all(32 <= c < 127 for c in side) for side in (data[start - 6 : start], data[end : end + 6])):
        return False
    for begin, stop in units:
        stream += prefix + data[begin:stop]
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-xerror",
        "-err_detect",
        "explode",
        "-threads",
        "4",
        "-max_pixels",
        "67108864",
        "-protocol_whitelist",
        "pipe",
        "-f",
        "h264",
        "-i",
        "pipe:0",
        "-an",
        "-vf",
        "scale=128:72",
        "-f",
        "hash",
        "pipe:1",
    ]
    try:
        original = subprocess.run(cmd, input=stream, capture_output=True, timeout=15)
        if original.returncode or original.stderr or not original.stdout.startswith(b"SHA256="):
            return False
        # Change one bit at start + 1 in a disposable copy. A decoder error
        # or different pixel digest is evidence of an entropy-coded symbol.
        stream[len(stream) - (hi - start) + 1] ^= 1
        changed = subprocess.run(cmd, input=stream, capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if changed.returncode:
        return b"error while decoding MB" in changed.stderr or b"cabac" in changed.stderr.lower()
    return changed.stdout.startswith(b"SHA256=") and changed.stdout != original.stdout


def _slice_fragment(data, match):
    """Distinguish a short accidental path token inside compressed H.264 picture data.

    Recognize only our single-mdat, four-byte-length AVC layout. Preserve all
    metadata (including SEI), file boundaries and terminated filenames.
    """
    start, end = match.span()
    if not (0 < start < end < len(data) and end - start <= 8):
        return False
    unc = match.re is UNC
    verify_every_byte = False
    if unc:
        # Never exempt UNC via a byte pattern alone. For binary delimiters
        # require decoding evidence at every byte, including separators.
        token = data[start:end].decode("utf-8")
        if not all(part.isalnum() for part in token[2:].split("\\")):
            return False
        broken_lead = 0xC2 <= data[start - 1] <= 0xF4
        minimal = end - start == 5 and data[start - 1] in b"*?<>|" and data[end] == ord("=")
        # A valid multibyte name must also be followed by an impossible
        # UTF-8 byte after the control character, not another text field.
        binary_tail = (
            broken_lead and not token.isascii() and end + 1 < len(data) and data[end + 1] >= 0xF5
        )
        if minimal or binary_tail:
            pos = end + int(minimal)
            if pos >= len(data) or not 0 < data[pos] < 32 or data[pos] in b"\t\n\v\f\r":
                return False
            verify_every_byte = True
        elif not (token.isascii() and broken_lead and data[end] in b"*?<>|"):
            return False
    last = data[end - 1]
    # DRIVE stops at the first directory separator. In compressed picture
    # data an isolated UTF-8 continuation byte cannot start the next name.
    # Keep complete filenames, valid multibyte paths and ordinary text.
    fragment = (
        0 < data[start - 1] < 32 and data[start - 1] not in b"\t\n\v\f\r" and data[end] >= 128
    ) and (
        last in b"<>"
        or (last == 0 and not data[start + 3 : end - 1].strip(b" "))
        or (last in b"/\\" and 0x80 <= data[end] < 0xC0)
    )
    if (
        not unc
        and not fragment
        and (last not in b"<>\"'\0" or end - start > 6 or b"." in data[start:end])
    ):
        return False
    cursor = 0
    boxes = {}
    while cursor + 8 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, cursor)
        if size < 8 or kind in boxes or kind not in (b"ftyp", b"free", b"moov", b"mdat"):
            return False
        boxes[kind] = (cursor + 8, cursor + size)
        cursor += size
    if cursor != len(data) or not boxes.keys() >= {b"ftyp", b"moov", b"mdat"}:
        return False
    begin, stop = boxes[b"moov"]
    if data[4:8] != b"ftyp" or b"avcC" not in data[begin:stop]:
        return False
    cursor, stop = boxes[b"mdat"]
    if not cursor < start < end < stop:
        return False
    avcc = data.find(b"avcC", begin, boxes[b"moov"][1])
    units = []
    picture = False
    while cursor + 5 <= stop:
        size = struct.unpack_from(">I", data, cursor)[0]
        header = data[cursor + 4]
        if not size or header & 128:
            return False
        limit = cursor + 4 + size
        if cursor < start and (header & 31) in (1, 5):
            if header & 31 == 5:
                units = []
            if len(units) <= 256:
                units.append((cursor + 4, limit))
        if cursor + 5 < start < end < limit:
            picture = (header & 31) in (1, 5)
        cursor = limit
    if cursor != stop or not picture:
        return False
    if fragment and not unc:
        return True
    if not units or data[units[0][0]] & 31 != 5:
        return False
    length = int.from_bytes(data[avcc - 4 : avcc], "big")
    if not 8 < length <= 4096 or avcc - 4 + length > boxes[b"moov"][1]:
        return False
    config = data[avcc + 4 : avcc - 4 + length]
    # Require independent decoding evidence at the prefix, host and share.
    offsets = (start, start + 1, end - 2) if unc else (start,)
    if verify_every_byte:
        # _coded_picture flips a bit in the byte after the supplied offset.
        offsets = range(start - 1, end - 1)
    return all(_coded_picture(data, config, pos, end, units) for pos in offsets)


def markers(data, private=(), *, blend=False, glb=None, mp4=False):
    normalized = data.lower().replace(b"\\", b"/")
    flags = set()
    home = str(Path.home()).replace("\\", "/").encode().lower()
    if any(item in normalized for item in PATHS) or (len(home) > 3 and home in normalized):
        flags.add("host-path")
    # Mesh floats can accidentally start with drive-like bytes. Reject only
    # complete, readable path components, including UTF-8 filenames.
    positions = None
    for pattern, payload, delimiter in [(DRIVE, normalized, b":/"), (UNC, data, b"\\\\")]:
        if delimiter not in payload:
            continue
        for match in pattern.finditer(payload):
            try:
                match.group().decode("utf-8")
            except UnicodeDecodeError:
                continue
            if blend and pattern is DRIVE:
                if positions is None:
                    positions = _mesh_positions(data)
                if _coordinate_fragment(data, match, positions):
                    continue
            elif glb is not None and pattern is DRIVE:
                if positions is None:
                    positions = _glb_positions(glb, data)
                if _glb_fragment(data, match, positions):
                    continue
            elif mp4 and _slice_fragment(data, match):
                continue
            flags.add("drive-path")
            break
    if blend:
        # Embedded fonts may store identifying strings as 16-bit code units.
        for codec in ("utf-16le", "utf-16be"):
            # Normalize both the token and the file identically. A UTF-16
            # non-ASCII code unit may itself contain an ASCII-valued byte.
            def contains(token):
                return token.decode().encode(codec).lower().replace(b"\\", b"/") in normalized

            if any(map(contains, PATHS)) or (len(home) > 3 and contains(home)):
                flags.add("host-path")
            if any(map(contains, private)):
                flags.add("private-term")
            if _wide_windows_path(data, codec):
                flags.add("drive-path")
    if blend and TAIL.search(normalized):
        flags.add("path-after-nul")
    if any(token in normalized for token in private):
        flags.add("private-term")
    return flags


def unpack_blend(path):
    """Read all zstd frames, including data past the first NUL of each C buffer."""
    with path.open("rb") as f:
        prefix = f.read(7)
    if prefix == b"BLENDER":
        require(path.stat().st_size <= LIMIT, "oversized Blender stream")
        data = path.read_bytes()
    elif prefix.startswith(b"\x1f\x8b"):
        with gzip.open(path, "rb") as f:
            data = f.read(LIMIT + 1)
    elif prefix.startswith(b"\x28\xb5\x2f\xfd"):
        tool = shutil.which("zstd")
        if not tool:
            raise FileNotFoundError("zstd")
        with subprocess.Popen(
            [tool, "-qdc", "--", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        ) as proc:
            data = proc.stdout.read(LIMIT + 1)
            if len(data) > LIMIT:
                proc.kill()
            require(proc.wait() == 0, "zstd decode failed")
    else:
        raise ValueError("unsupported Blender encoding")
    require(
        len(data) <= LIMIT and data.startswith(b"BLENDER") and b"ENDB" in data[-64:],
        "invalid Blender stream",
    )
    return data


def _review_png(data):
    """Check the non-interlaced PNGs emitted by Blender, Chromium and pdftoppm."""
    depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    offset = 8
    previous = None
    palette = seen_data = False
    pixels = zlib.decompressobj()
    decoded = 0
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 12 + size
        require(
            end <= len(data) and re.fullmatch(rb"[A-Za-z]{2}[A-Z][A-Za-z]", kind), "invalid PNG chunk"
        )
        body = memoryview(data)[offset + 8 : end - 4]
        if previous is None:
            require(kind == b"IHDR" and size == 13, "expected PNG header")
            w, h, depth, color, comp, mode, interlace = struct.unpack(">2I5B", body)
            require(0 < w < 2**31 and 0 < h < 2**31, "invalid PNG dimensions")
            require(
                depth in depths.get(color, ()) and not (comp or mode or interlace),
                "unsupported PNG layout",
            )
            stride = 1 + (w * channels[color] * depth + 7) // 8
            require(stride * h <= LIMIT, "oversized PNG pixels")
        elif kind == b"PLTE":
            require(not palette and color not in (0, 4) and not seen_data, "invalid PNG palette")
            require(
                0 < size <= 768 and size % 3 == 0 and (color != 3 or size <= 3 * 2**depth),
                "invalid PNG palette size",
            )
            palette = True
        elif kind == b"IDAT":
            require(color != 3 or palette, "missing PNG palette")
            require(not seen_data or previous == b"IDAT", "split PNG data")
            seen_data = True
            require(
                zlib.crc32(body, zlib.crc32(kind)) == struct.unpack_from(">I", data, end - 4)[0],
                "PNG data checksum",
            )
            for pos in range(0, size, 65536):
                segment = body[pos : pos + 65536]
                while segment:
                    block = pixels.decompress(segment, 1024**2)
                    require(
                        not pixels.unused_data and decoded + len(block) <= stride * h, "extra PNG pixels"
                    )
                    require(
                        all(b <= 4 for b in block[-decoded % stride :: stride]), "invalid row filter"
                    )
                    decoded += len(block)
                    segment = pixels.unconsumed_tail
        elif kind == b"IEND":
            require(
                size == 0 and seen_data and pixels.eof and decoded == stride * h, "incomplete PNG image"
            )
            return
        else:
            require(kind[:1].islower(), "unexpected critical PNG chunk")
        previous, offset = kind, end
    raise ValueError("missing PNG end")


def png_metadata(data, *, review=False):
    require(data.startswith(b"\x89PNG\r\n\x1a\n"), "invalid PNG")
    if review:
        _review_png(data)
    offset = 8
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + size + 12
        require(end <= len(data), "invalid PNG chunk")
        if kind != b"IDAT":
            body = data[offset + 8 : end - 4]
            require(
                zlib.crc32(kind + body) == struct.unpack_from(">I", data, end - 4)[0],
                "PNG metadata checksum",
            )
            yield body
            packed = None
            if kind == b"zTXt":
                _, text = body.split(b"\0", 1)
                require(text[:1] == b"\0", "invalid zTXt")
                packed = text[1:]
            elif kind == b"iTXt":
                _, text = body.split(b"\0", 1)
                if text[:1] == b"\x01":
                    _, _, packed = text[2:].split(b"\0", 2)
            if packed is not None:
                stream = zlib.decompressobj()
                text = stream.decompress(packed, 16 * 1024**2)
                require(stream.eof and not stream.unused_data, "invalid PNG text")
                yield text
        offset = end
        if kind == b"IEND":
            require(end == len(data), "trailing PNG data")
            return
    raise ValueError("incomplete PNG")


def json_bytes(obj):
    """Inspect decoded labels, keys and extras without JSON backslash escaping."""

    def strings(value):
        if isinstance(value, dict):
            for k, v in value.items():
                yield k.encode()
                yield from strings(v)
        elif isinstance(value, list):
            for v in value:
                yield from strings(v)
        elif isinstance(value, str):
            yield value.encode()
        elif isinstance(value, float):
            require(math.isfinite(value), "nonfinite value")

    return b"\0".join(strings(obj))


def inspect_bytes(name, data, private, *, expected=None, review=False):
    def look(payload):
        return markers(payload, private)

    if name.endswith(".png"):
        flags = set()
        for payload in png_metadata(data, review=review):
            flags.update(look(payload))
        return flags
    if name == "viewer.html":
        before, opening, rest = data.partition(MODEL)
        encoded, closing, after = rest.partition(b"</script>")
        require(opening and closing, "viewer payload missing")
        model = json.loads(encoded)
        glb = b64decode(model.pop("glb"), validate=True)
        posters = model.pop("posters", [])
        flags = (
            look(before + after) | look(json_bytes(model)) | inspect_bytes("product.glb", glb, private)
        )
        if expected is not None:
            require(sha256(glb).hexdigest() == expected.get("product.glb"), "embedded model differs")
            require(isinstance(posters, list) and len(posters) in (0, 2), "incomplete viewer posters")
        for index, image in enumerate(posters):
            poster = b64decode(image, validate=True)
            flags.update(inspect_bytes("poster.png", poster, private))
            if expected is not None:
                key = ("hero.png", "exploded.png")[index]
                require(sha256(poster).hexdigest() == expected.get(key), "embedded poster differs")
        return flags
    if name == "product.glb":
        magic, version, size, n, kind = struct.unpack_from("<4sIII4s", data)
        require((magic, version, size, kind) == (b"glTF", 2, len(data), b"JSON"), "invalid glTF")
        model = json.loads(data[20 : 20 + n])
        return look(json_bytes(model)) | markers(data[20 + n :], private, glb=model)
    if name.endswith(".json"):
        return look(json_bytes(json.loads(data)))
    if name == "system.drawio":
        doc = topology._xml(data)
        flags = look(data)

        # Share page decoding with extract/diff. Inspect comments, labels and hidden attributes too.
        def inspect_tree(root):
            for item in root.iter():
                flags.update(look(unquote_to_bytes(json_bytes(item.attrib))))
                if item.text:
                    flags.update(look(unquote_to_bytes(item.text)))

        inspect_tree(doc)
        for page in doc.findall("diagram"):
            graph, expanded = topology.page_model(page)
            if expanded is not None:
                flags.update(look(expanded))
                inspect_tree(graph)
        return flags
    if name == "demo.mp4":
        return markers(data, private, mp4=True)
    if name == "demo.zip":
        with ZipFile(io.BytesIO(data)) as archive:
            require(
                archive.namelist() == ["demo.mp4"] and archive.infolist()[0].file_size <= LIMIT,
                "invalid video ZIP",
            )
            return (
                inspect_bytes("demo.mp4", archive.read("demo.mp4"), private)
                | look(archive.comment)
                | look(archive.infolist()[0].comment)
            )
    return look(data)


def scan(directory, *, expected=None):
    return _scan(directory, KNOWN, expected, build=True)


def scan_review(directory, names):
    """Only explicitly requested flat image/JSON outputs, never the build allowlist."""
    requested = frozenset(names)
    require(
        requested
        and all(
            Path(name).name == name and name.endswith((".png", ".json")) and name != "manifest.json"
            for name in requested
        ),
        "invalid review output names",
    )
    return _scan(directory, requested, None, build=False)


def _scan(directory, allowed, expected, *, build):
    private = terms()
    checked = []
    findings = []
    for p in sorted(directory.iterdir()):
        if build and p.name == "manifest.json" and p.is_file() and not p.is_symlink():
            continue
        if p.name not in allowed or p.is_symlink() or not p.is_file():
            findings.append({"file": "unlisted", "reason": "unexpected-entry"})
            continue
        try:
            require(p.stat().st_size <= LIMIT, "artifact too large")
            if p.name == "product.blend":
                flags = markers(unpack_blend(p), private, blend=True)
            else:
                flags = inspect_bytes(
                    p.name, p.read_bytes(), private, expected=expected, review=not build
                )
        except FileNotFoundError:
            flags = {"zstd-required" if p.suffix == ".blend" else "missing-file"}
        except (
            OSError,
            ValueError,
            EOFError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
            struct.error,
            zlib.error,
            BadZipFile,
        ):
            flags = {"could-not-inspect"}
        if not build:
            flags.update(markers(p.name.encode(), private))
        checked.append(p.name)
        label = p.name if build else p.suffix[1:]
        findings.extend({"file": label, "reason": kind} for kind in sorted(flags))
    if not build and allowed.difference(checked):
        findings.append({"file": "review", "reason": "missing-file"})
    return dict(
        status="passed" if checked and not findings else "blocked",
        checked=checked if build else [Path(name).suffix[1:] for name in checked],
        findings=findings,
        customTerms=bool(private),
    )


def require_clean(report):
    if report.get("status") != "passed":
        detail = ", ".join(f"{r['file']} ({r['reason']})" for r in report.get("findings", []))
        raise ValueError("Disclosure check blocked delivery: " + (detail or "no verified artifacts"))


def _check_distribution(root, allow_redistribution):
    # Older builds lack a distribution flag but record STEP/part in the input digests.
    path = root / "manifest.json"
    require(not path.is_symlink(), "symlinked manifest")
    if not path.exists():  # Direct callers may supply a verified in-memory inventory.
        return
    record = read(path)
    restricted = any(key.startswith("STEP/") for key in record.get("inputs", {}))
    if "distribution" in record:
        require(record["distribution"] in ("local-only", "reviewed"), "unknown distribution status")
        restricted |= record["distribution"] == "local-only"
    require(
        not restricted or allow_redistribution is True,
        "Local-only model. Confirm permission for the selected derivatives before "
        "using --allow-redistribution.",
    )


def bundle(
    root, outputs, destination, editable=False, *, video=None, offline=False, allow_redistribution=False
):
    """Export an allowlist from a verified build, never the local work directory."""
    require(not (offline and editable), "--offline and --editable are mutually exclusive")
    _check_distribution(root, allow_redistribution)
    require(
        destination.suffix.lower() == ".zip"
        and not destination.resolve().is_relative_to(root.resolve()),
        "Use a new ZIP outside the build directory",
    )
    if video is not None:
        directory, digest = video
        _check_distribution(directory, allow_redistribution)
        require(
            not destination.resolve().is_relative_to(directory.resolve()),
            "ZIP must be outside the video build",
        )
        require("demo.mp4" not in outputs, "primary build already has a video")
        outputs = {**outputs, "demo.mp4": digest}
    require("product.glb" in outputs, "missing model")
    if offline:
        require("viewer.html" in outputs, "--offline requires a build with viewer.html")
        names = ["viewer.html"]
        if "demo.mp4" in outputs:
            names.append("demo.mp4")
    else:
        names = [item for item in PRESENTATION if item in outputs]
    if editable:
        require(all(n in outputs for n in EDITABLE), "--editable requires Blender and STEP outputs")
        names.extend(EDITABLE)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        archive = Path(tmp) / "review.zip"
        with ZipFile(archive, "x", compression=ZIP_DEFLATED, compresslevel=5) as z:
            for name in names:
                parent = directory if video is not None and name == "demo.mp4" else root
                source = parent / name
                require(not source.is_symlink() and source.is_file(), "output changed during packaging")
                data = source.read_bytes()
                require(sha256(data).hexdigest() == outputs[name], "output changed during packaging")
                if offline:
                    # Fixed ZIP epoch, regular-file permissions and order. Do not
                    # inherit source paths, host timestamps or OS-specific fields.
                    entry = ZipInfo(name)
                    entry.create_system = 3
                    entry.external_attr = 0o100644 << 16
                    z.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
                else:
                    z.writestr(name, data)
        with ZipFile(archive) as z:
            require(
                z.namelist() == names
                and all(sha256(z.read(n)).hexdigest() == outputs[n] for n in names),
                "ZIP contents differ",
            )
        with archive.open("rb") as src, destination.open("xb") as dst:
            shutil.copyfileobj(src, dst)
