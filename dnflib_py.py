"""
dnflib_py.py - Python ctypes bindings for dnflib.dll

Usage:
    from dnflib_py import DnfLib
    lib = DnfLib(r"path\\to\\dnflib.dll")
    npk = lib.npk_open_file(r"C:\\...\\xxx.npk")
    for i, entry in enumerate(npk.entries):
        print(entry.name_str, entry.size)
    img = lib.npk_read_img(npk, 0)
    rgba, w, h = lib.image_decode(img, 0)
    lib.img_free(img)
    lib.npk_free(npk)
"""

import ctypes
import os
from ctypes import c_int, c_int32, c_uint8, c_void_p, c_char_p, c_size_t, POINTER

# ---------------------------------------------------------------------------
# Error codes
# ---------------------------------------------------------------------------
DNF_OK                    = 0
DNF_ERR_INVALID_MAGIC     = 1
DNF_ERR_IO                = 2
DNF_ERR_OOM               = 3
DNF_ERR_UNSUPPORTED_VERSION = 4
DNF_ERR_INVALID_FORMAT    = 5
DNF_ERR_DECOMPRESS        = 6
DNF_ERR_INVALID_INDEX     = 7

_ERR_NAMES = {
    0: "OK",
    1: "INVALID_MAGIC",
    2: "IO_ERROR",
    3: "OUT_OF_MEMORY",
    4: "UNSUPPORTED_VERSION",
    5: "INVALID_FORMAT",
    6: "DECOMPRESS_FAILED",
    7: "INVALID_INDEX",
}

# ---------------------------------------------------------------------------
# Image format / compress mode constants
# ---------------------------------------------------------------------------
FMT_ARGB_1555 = 0x0e
FMT_ARGB_4444 = 0x0f
FMT_ARGB_8888 = 0x10
FMT_LINK      = 0x11
FMT_DXT_1     = 0x12
FMT_DXT_3     = 0x13
FMT_DXT_5     = 0x14

FMT_NAMES = {
    FMT_ARGB_1555: "ARGB1555",
    FMT_ARGB_4444: "ARGB4444",
    FMT_ARGB_8888: "ARGB8888",
    FMT_LINK:      "LINK",
    FMT_DXT_1:     "DXT1",
    FMT_DXT_3:     "DXT3",
    FMT_DXT_5:     "DXT5",
}

COMPRESS_NONE     = 0x05
COMPRESS_ZLIB     = 0x06
COMPRESS_DDS_ZLIB = 0x07

# ---------------------------------------------------------------------------
# C structures mirroring dnflib.h
# ---------------------------------------------------------------------------
class NpkEntry(ctypes.Structure):
    _fields_ = [
        ("name",   ctypes.c_char * 256),
        ("offset", c_int32),
        ("size",   c_int32),
    ]

    @property
    def name_str(self):
        """Decode EUC-KR name bytes to a Python string."""
        raw = bytes(self.name).split(b"\x00")[0]
        for enc in ("euc-kr", "cp949", "utf-8", "latin-1"):
            try:
                return raw.decode(enc)
            except Exception:
                continue
        return raw.decode("latin-1")


class NpkFile(ctypes.Structure):
    pass  # forward declaration


NpkFile._fields_ = [
    ("entries", POINTER(NpkEntry)),
    ("count",   c_int),
    ("_priv",   c_void_p),
]


class ImageFrame(ctypes.Structure):
    _fields_ = [
        ("format",     c_int32),
        ("compress",   c_int32),
        ("w",          c_int32),
        ("h",          c_int32),
        ("x",          c_int32),
        ("y",          c_int32),
        ("mw",         c_int32),
        ("mh",         c_int32),
        ("data",       POINTER(c_uint8)),
        ("data_size",  c_int32),
        ("link_index", c_int32),
    ]

    @property
    def fmt_name(self):
        return FMT_NAMES.get(self.format, f"0x{self.format:02x}")


class ImgFile(ctypes.Structure):
    pass  # forward declaration


ImgFile._fields_ = [
    ("version",     c_int),
    ("frames",      POINTER(ImageFrame)),
    ("frame_count", c_int),
    ("_priv",       c_void_p),
]


# ---------------------------------------------------------------------------
# Internal structures (mirrors img.h / palette.h)
# ---------------------------------------------------------------------------
DNF_PALETTE_MAX = 256

class ColorBoard(ctypes.Structure):
    """Mirrors palette.h ColorBoard exactly."""
    _fields_ = [
        ("r",     ctypes.c_uint8 * DNF_PALETTE_MAX),
        ("g",     ctypes.c_uint8 * DNF_PALETTE_MAX),
        ("b",     ctypes.c_uint8 * DNF_PALETTE_MAX),
        ("a",     ctypes.c_uint8 * DNF_PALETTE_MAX),
        ("count", ctypes.c_int),
    ]


class ImgSprite(ctypes.Structure):
    """Mirrors img.h ImgSprite (Ver5 sprite atlas entry, header fields only).
    NOTE: zip_data and raw_data are pointers at the end; we omit them to avoid
    dereferencing heap pointers from Python — we only need the header fields.
    """
    _fields_ = [
        ("keep",      ctypes.c_int32),
        ("format",    ctypes.c_int32),   # DnfImageFormat of the sprite texture
        ("index",     ctypes.c_int32),
        ("data_size", ctypes.c_int32),   # compressed size (bytes)
        ("raw_size",  ctypes.c_int32),   # uncompressed size (bytes)
        ("w",         ctypes.c_int32),
        ("h",         ctypes.c_int32),
        # zip_data (8B ptr) + raw_data (8B ptr) follow but we don't map them
    ]


class SpriteFrameExt(ctypes.Structure):
    """Mirrors img.h SpriteFrameExt (per-frame crop info for Ver5 DDS_ZLIB frames)."""
    _fields_ = [
        ("keep",         ctypes.c_int32),
        ("sprite_index", ctypes.c_int32),
        ("left",         ctypes.c_int32),
        ("top",          ctypes.c_int32),
        ("right",        ctypes.c_int32),
        ("bottom",       ctypes.c_int32),
        ("rotate",       ctypes.c_int32),
    ]


class ImgPriv(ctypes.Structure):
    """Mirrors img.h ImgPriv layout on MSVC x64.

    Field offsets:
      offset  0: DnfIO io        — type(int=4) + 4pad + union(24) = 32B
      offset 32: int32 keep
      offset 36: int32 images_size
      offset 40: ColorBoard* palettes   (8B ptr, aligned OK at 40)
      offset 48: int palette_count
      offset 52: 4B padding (for next ptr)
      offset 56: ImgSprite* sprites
      offset 64: int sprite_count
      offset 68: int32 file_size_v5
      offset 72: SpriteFrameExt* sprite_exts
    """
    _fields_ = [
        ("_io_pad",       ctypes.c_uint8 * 32),   # DnfIO (32 bytes on x64 MSVC)
        ("keep",          ctypes.c_int32),
        ("images_size",   ctypes.c_int32),
        ("palettes",      ctypes.c_void_p),        # ColorBoard*
        ("palette_count", ctypes.c_int),
        ("_pad1",         ctypes.c_int32),         # alignment padding before sprites*
        ("sprites",       ctypes.c_void_p),        # ImgSprite*
        ("sprite_count",  ctypes.c_int),
        ("file_size_v5",  ctypes.c_int32),
        ("sprite_exts",   ctypes.c_void_p),        # SpriteFrameExt*
    ]


def get_img_palettes(img_ptr) -> list:
    """
    Read all ColorBoard palettes from an ImgFile's private data.
    Returns a list of lists: each inner list has (r,g,b,a) tuples for up to 256 colors.
    Returns [] if no palette or version < 4.
    """
    if img_ptr is None:
        return []
    img = img_ptr.contents
    if img.version < 4 or not img._priv:
        return []
    priv = ImgPriv.from_address(img._priv)
    if priv.palette_count <= 0 or not priv.palettes:
        return []

    result = []
    for pi in range(priv.palette_count):
        cb = ColorBoard.from_address(priv.palettes + pi * ctypes.sizeof(ColorBoard))
        n = min(cb.count, DNF_PALETTE_MAX)
        colors = [(cb.r[i], cb.g[i], cb.b[i], cb.a[i]) for i in range(n)]
        result.append(colors)
    return result


def get_img_sprites(img_ptr) -> list:
    """
    Read sprite atlas info for Ver5 IMGs.
    Returns a list of dicts with keys: index, format, w, h, data_size, raw_size.
    Returns [] if not Ver5 or no sprites.
    """
    if img_ptr is None:
        return []
    img = img_ptr.contents
    if img.version != 5 or not img._priv:
        return []
    priv = ImgPriv.from_address(img._priv)
    if priv.sprite_count <= 0 or not priv.sprites:
        return []

    # ImgSprite C layout (MSVC x64):
    #   7 * int32  = 28B (offset 0)
    #   4B padding (to align next ptr)
    #   zip_data*  = 8B (offset 32)
    #   raw_data*  = 8B (offset 40)
    #   raw_len (size_t) = 8B (offset 48)
    #   total = 56B
    SPRITE_FULL_SIZE = 56
    result = []
    for i in range(priv.sprite_count):
        addr = priv.sprites + i * SPRITE_FULL_SIZE
        sp = ImgSprite.from_address(addr)
        result.append({
            "index":     sp.index,
            "format":    sp.format,
            "w":         sp.w,
            "h":         sp.h,
            "data_size": sp.data_size,
            "raw_size":  sp.raw_size,
        })
    return result


def get_frame_sprite_ext(img_ptr, frame_index: int):
    """
    Return SpriteFrameExt info for a Ver5 DDS_ZLIB frame.
    Returns dict or None.
    """
    if img_ptr is None:
        return None
    img = img_ptr.contents
    if img.version != 5 or not img._priv:
        return None
    priv = ImgPriv.from_address(img._priv)
    if not priv.sprite_exts or frame_index < 0 or frame_index >= img.frame_count:
        return None
    ext = SpriteFrameExt.from_address(
        priv.sprite_exts + frame_index * ctypes.sizeof(SpriteFrameExt)
    )
    return {
        "sprite_index": ext.sprite_index,
        "left":  ext.left,
        "top":   ext.top,
        "right": ext.right,
        "bottom": ext.bottom,
        "rotate": ext.rotate,
    }


# ---------------------------------------------------------------------------
# DnfLib wrapper
# ---------------------------------------------------------------------------
class DnfError(Exception):
    def __init__(self, code, context=""):
        name = _ERR_NAMES.get(code, f"ERR_{code}")
        msg = f"dnflib error {code} ({name})"
        if context:
            msg = f"{context}: {msg}"
        super().__init__(msg)
        self.code = code


class DnfLib:
    """Thin wrapper around dnflib.dll via ctypes."""

    def __init__(self, dll_path: str):
        if not os.path.isfile(dll_path):
            raise FileNotFoundError(f"dnflib.dll not found: {dll_path}")
        self._dll = ctypes.CDLL(dll_path)
        self._setup_prototypes()

    def _setup_prototypes(self):
        dll = self._dll

        # dnf_npk_open_file(path, out) -> int
        dll.dnf_npk_open_file.restype  = c_int
        dll.dnf_npk_open_file.argtypes = [c_char_p, POINTER(POINTER(NpkFile))]

        # dnf_npk_open_mem(buf, len, out) -> int
        dll.dnf_npk_open_mem.restype  = c_int
        dll.dnf_npk_open_mem.argtypes = [POINTER(c_uint8), c_size_t, POINTER(POINTER(NpkFile))]

        # dnf_npk_read_img(npk, index, out) -> int
        dll.dnf_npk_read_img.restype  = c_int
        dll.dnf_npk_read_img.argtypes = [POINTER(NpkFile), c_int, POINTER(POINTER(ImgFile))]

        # dnf_npk_save_file(path, npk, group_by_md5) -> int
        dll.dnf_npk_save_file.restype  = c_int
        dll.dnf_npk_save_file.argtypes = [c_char_p, POINTER(NpkFile), c_int]

        # dnf_npk_create(out) -> int
        dll.dnf_npk_create.restype  = c_int
        dll.dnf_npk_create.argtypes = [POINTER(POINTER(NpkFile))]

        # dnf_npk_add_entry(npk, name, data, size) -> int
        dll.dnf_npk_add_entry.restype  = c_int
        dll.dnf_npk_add_entry.argtypes = [POINTER(NpkFile), c_char_p,
                                          POINTER(c_uint8), c_int]

        # dnf_npk_free(npk)
        dll.dnf_npk_free.restype  = None
        dll.dnf_npk_free.argtypes = [POINTER(NpkFile)]

        # dnf_img_open_file(path, out) -> int
        dll.dnf_img_open_file.restype  = c_int
        dll.dnf_img_open_file.argtypes = [c_char_p, POINTER(POINTER(ImgFile))]

        # dnf_img_free(img)
        dll.dnf_img_free.restype  = None
        dll.dnf_img_free.argtypes = [POINTER(ImgFile)]

        # dnf_image_decode(img, frame_index, out_rgba, out_w, out_h) -> int
        dll.dnf_image_decode.restype  = c_int
        dll.dnf_image_decode.argtypes = [
            POINTER(ImgFile), c_int,
            POINTER(POINTER(c_uint8)),
            POINTER(c_int), POINTER(c_int),
        ]

        # dnf_free(ptr)
        dll.dnf_free.restype  = None
        dll.dnf_free.argtypes = [c_void_p]

    # ---- NPK ----

    def npk_open_file(self, path: str) -> POINTER(NpkFile):
        out = POINTER(NpkFile)()
        rc = self._dll.dnf_npk_open_file(path.encode("mbcs"), ctypes.byref(out))
        if rc != DNF_OK:
            raise DnfError(rc, f"npk_open_file({path})")
        return out

    def npk_read_img(self, npk: POINTER(NpkFile), index: int) -> POINTER(ImgFile):
        out = POINTER(ImgFile)()
        rc = self._dll.dnf_npk_read_img(npk, index, ctypes.byref(out))
        if rc != DNF_OK:
            raise DnfError(rc, f"npk_read_img(index={index})")
        return out

    def npk_free(self, npk: POINTER(NpkFile)):
        self._dll.dnf_npk_free(npk)

    def npk_entries(self, npk: POINTER(NpkFile)):
        """Return a list of NpkEntry copies."""
        n = npk.contents.count
        return [npk.contents.entries[i] for i in range(n)]

    def npk_save_file(self, path: str, npk: POINTER(NpkFile), group_by_md5: bool = False):
        """Save NpkFile to disk. group_by_md5=True deduplicates identical IMG blobs."""
        rc = self._dll.dnf_npk_save_file(path.encode("mbcs"), npk, int(group_by_md5))
        if rc != DNF_OK:
            raise DnfError(rc, f"npk_save_file({path})")

    def npk_create(self) -> POINTER(NpkFile):
        """Create a new empty NpkFile. Populate with npk_add_entry(), then save."""
        out = POINTER(NpkFile)()
        rc = self._dll.dnf_npk_create(ctypes.byref(out))
        if rc != DNF_OK:
            raise DnfError(rc, "npk_create")
        return out

    def npk_add_entry(self, npk: POINTER(NpkFile), name: str, data: bytes):
        """Append one IMG entry to npk.
        name: EUC-KR / GBK encoded entry path string (e.g. 'sprite/foo.img').
        data: raw bytes of the IMG file.
        """
        try:
            name_bytes = name.encode("euc-kr")
        except UnicodeEncodeError:
            name_bytes = name.encode("gbk", errors="replace")
        if len(name_bytes) > 255:
            raise ValueError(f"entry name too long (>{255} bytes): {name!r}")
        buf = (c_uint8 * len(data)).from_buffer_copy(data)
        rc = self._dll.dnf_npk_add_entry(npk, name_bytes, buf, c_int(len(data)))
        if rc != DNF_OK:
            raise DnfError(rc, f"npk_add_entry({name!r})")

    # ---- IMG ----

    def img_open_file(self, path: str) -> POINTER(ImgFile):
        out = POINTER(ImgFile)()
        rc = self._dll.dnf_img_open_file(path.encode("mbcs"), ctypes.byref(out))
        if rc != DNF_OK:
            raise DnfError(rc, f"img_open_file({path})")
        return out

    def img_free(self, img: POINTER(ImgFile)):
        self._dll.dnf_img_free(img)

    def img_frames(self, img: POINTER(ImgFile)):
        """Return a list of ImageFrame copies."""
        n = img.contents.frame_count
        return [img.contents.frames[i] for i in range(n)]

    # ---- Decode ----

    def image_decode(self, img: POINTER(ImgFile), frame_index: int):
        """
        Decode frame to RGBA bytes.
        Returns (bytes, width, height) or raises DnfError.
        """
        out_rgba = POINTER(c_uint8)()
        out_w    = c_int(0)
        out_h    = c_int(0)
        rc = self._dll.dnf_image_decode(
            img, frame_index,
            ctypes.byref(out_rgba),
            ctypes.byref(out_w),
            ctypes.byref(out_h),
        )
        if rc != DNF_OK:
            raise DnfError(rc, f"image_decode(frame={frame_index})")
        w, h = out_w.value, out_h.value
        size = w * h * 4
        buf = bytes(out_rgba[:size])
        self._dll.dnf_free(out_rgba)
        return buf, w, h
