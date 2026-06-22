"""
frame_ops.py - 帧替换/对换的核心逻辑

完全基于 Python 数据结构管理帧，不修改 C 结构体。
"""

import os
import io
import struct
import hashlib
import ctypes
from ctypes import c_int, c_int32, c_uint8, POINTER
from dnflib_py import (
    DnfLib, DnfError,
    FMT_LINK, FMT_DXT_1, FMT_DXT_3, FMT_DXT_5,
    FMT_ARGB_1555, FMT_ARGB_4444, FMT_ARGB_8888,
    COMPRESS_NONE, COMPRESS_ZLIB, COMPRESS_DDS_ZLIB,
    FMT_NAMES, ImageFrame, ImgFile,
)


def fmt_name(fmt_code: int) -> str:
    return FMT_NAMES.get(fmt_code, f"0x{fmt_code:02x}")

def compress_name(comp_code: int) -> str:
    return {5: "无", 6: "ZLIB", 7: "DDS+ZLIB"}.get(comp_code, str(comp_code))

def is_dxt(fmt_code: int) -> bool:
    return fmt_code in (FMT_DXT_1, FMT_DXT_3, FMT_DXT_5)


class FrameData:
    """单帧的完整数据（纯Python，不依赖C指针）"""
    __slots__ = ('format', 'compress', 'w', 'h', 'x', 'y', 'mw', 'mh',
                 'rgba', 'link_index')

    def __init__(self, fmt, compress, w, h, x, y, mw, mh, rgba=None, link_index=-1):
        self.format = fmt
        self.compress = compress
        self.w = w
        self.h = h
        self.x = x
        self.y = y
        self.mw = mw
        self.mh = mh
        self.rgba = rgba          # RGBA8888 bytes, None for LINK
        self.link_index = link_index

    def copy(self):
        return FrameData(self.format, self.compress, self.w, self.h,
                         self.x, self.y, self.mw, self.mh,
                         self.rgba, self.link_index)


class FrameOps:
    """帧操作引擎 — 完全基于 Python 数据结构"""

    def __init__(self, lib: DnfLib):
        self._lib = lib

    def decode_frame(self, img_ptr, idx: int):
        """解码帧为 RGBA8888，返回 (rgba_bytes, w, h)"""
        return self._lib.image_decode(img_ptr, idx)

    def load_all_frames(self, img_ptr) -> list:
        """
        从 ImgFile 加载所有帧为 FrameData 列表。
        LINK 帧解析链接目标获取实际像素和属性。
        """
        img = img_ptr.contents
        frames = img.frames
        n = img.frame_count
        result = []

        for i in range(n):
            f = frames[i]
            if f.format == FMT_LINK:
                # 解析链接目标
                link_idx = f.link_index
                if 0 <= link_idx < n:
                    target = frames[link_idx]
                    # 解码链接目标的像素
                    try:
                        rgba, w, h = self._lib.image_decode(img_ptr, link_idx)
                    except DnfError:
                        rgba, w, h = b'\x00' * 4, 1, 1
                    result.append(FrameData(
                        fmt=target.format, compress=target.compress,
                        w=target.w, h=target.h,
                        x=target.x, y=target.y,
                        mw=target.mw, mh=target.mh,
                        rgba=rgba, link_index=-1,
                    ))
                else:
                    # 链接目标越界，保留为 LINK
                    result.append(FrameData(
                        fmt=FMT_LINK, compress=f.compress,
                        w=0, h=0, x=f.x, y=f.y, mw=f.mw, mh=f.mh,
                        link_index=link_idx,
                    ))
            else:
                try:
                    rgba, w, h = self._lib.image_decode(img_ptr, i)
                except DnfError:
                    rgba, w, h = b'\x00' * 4, 1, 1
                result.append(FrameData(
                    fmt=f.format, compress=f.compress,
                    w=f.w, h=f.h, x=f.x, y=f.y, mw=f.mw, mh=f.mh,
                    rgba=rgba,
                ))

        return result

    def encode_frame(self, rgba: bytes, w: int, h: int,
                     fmt: int, compress: int):
        """编码 RGBA8888 为指定格式，返回 (encoded_bytes, size)"""
        out_data = POINTER(c_uint8)()
        out_size = c_int32(0)
        rgba_buf = (c_uint8 * len(rgba)).from_buffer_copy(rgba)
        rc = self._lib._dll.dnf_image_encode(
            rgba_buf, c_int(w), c_int(h),
            c_int(fmt), c_int(compress),
            ctypes.byref(out_data), ctypes.byref(out_size),
        )
        if rc != 0:
            raise DnfError(rc, f"image_encode(fmt=0x{fmt:02x}, compress=0x{compress:02x})")
        size = out_size.value
        data = bytes(out_data[:size])
        self._lib._dll.dnf_free(out_data)
        return data, size

    def _resolve_encode_format(self, fmt, compress):
        """确定编码格式，处理 DXT/LINK 降级"""
        if is_dxt(fmt):
            return FMT_ARGB_8888, COMPRESS_ZLIB
        if compress == COMPRESS_DDS_ZLIB:
            return COMPRESS_ZLIB
        return fmt, compress

    def replace_frames(self, frames_a: list, frames_b: list,
                       pairs: list, progress_cb=None) -> list:
        """
        将 frames_a 中的帧替换到 frames_b 中。
        返回新的 frames_b 列表（不修改原列表）。
        """
        result = [fd.copy() for fd in frames_b]

        for a_idx, b_idx in pairs:
            if a_idx >= len(frames_a) or b_idx >= len(result):
                raise ValueError(f"索引越界: a={a_idx}, b={b_idx}")

            if progress_cb:
                progress_cb(f"替换帧 {a_idx} → {b_idx} ...")

            src = frames_a[a_idx]
            dst = result[b_idx]

            if src.rgba is None:
                # LINK 帧无像素数据，跳过
                continue

            # 用源帧的格式编码源帧的像素
            enc_fmt, enc_compress = self._resolve_encode_format(src.format, src.compress)
            encoded, _ = self.encode_frame(src.rgba, src.w, src.h, enc_fmt, enc_compress)

            # 替换目标帧的全部属性
            dst.format = enc_fmt
            dst.compress = enc_compress
            dst.w = src.w
            dst.h = src.h
            dst.x = src.x
            dst.y = src.y
            dst.mw = src.mw
            dst.mh = src.mh
            dst.rgba = src.rgba
            dst.link_index = -1

        return result

    def swap_frames(self, frames: list, idx_a: int, idx_b: int,
                    progress_cb=None) -> list:
        """
        交换两帧的全部属性。返回新的列表。
        """
        result = [fd.copy() for fd in frames]

        if idx_a >= len(result) or idx_b >= len(result):
            raise ValueError(f"索引越界: a={idx_a}, b={idx_b}")

        a = result[idx_a]
        b = result[idx_b]

        # 交换全部属性
        a.format, b.format = b.format, a.format
        a.compress, b.compress = b.compress, a.compress
        a.w, b.w = b.w, a.w
        a.h, b.h = b.h, a.h
        a.x, b.x = b.x, a.x
        a.y, b.y = b.y, a.y
        a.mw, b.mw = b.mw, a.mw
        a.mh, b.mh = b.mh, a.mh
        a.rgba, b.rgba = b.rgba, a.rgba
        a.link_index, b.link_index = b.link_index, a.link_index

        return result

    def serialize_frames(self, frames: list) -> bytes:
        """将 FrameData 列表序列化为 IMG Ver2 二进制字节"""
        n = len(frames)
        frame_headers = []
        frame_bodies = []
        images_size = 0

        for fd in frames:
            if fd.format == FMT_LINK:
                hdr = struct.pack("<ii", FMT_LINK, fd.link_index)
                frame_headers.append(hdr)
                frame_bodies.append(b"")
                images_size += 8
            else:
                enc_fmt, enc_compress = self._resolve_encode_format(fd.format, fd.compress)
                if fd.rgba and fd.w > 0 and fd.h > 0:
                    encoded, _ = self.encode_frame(fd.rgba, fd.w, fd.h, enc_fmt, enc_compress)
                else:
                    encoded = b''

                hdr = struct.pack("<iiiiiiiii",
                    enc_fmt, enc_compress, fd.w, fd.h, len(encoded),
                    fd.x, fd.y, fd.mw, fd.mh,
                )
                frame_headers.append(hdr)
                frame_bodies.append(encoded)
                images_size += 36

        buf = io.BytesIO()
        buf.write(b"Neople Img File\x00")
        buf.write(struct.pack("<i", images_size))
        buf.write(struct.pack("<i", 0))
        buf.write(struct.pack("<i", 2))
        buf.write(struct.pack("<i", n))
        for hdr in frame_headers:
            buf.write(hdr)
        for body in frame_bodies:
            if body:
                buf.write(body)
        return buf.getvalue()

    def rebuild_npk(self, original_npk_path: str, new_npk_path: str,
                    replaced_index: int, new_img_bytes: bytes):
        """重建 NPK：替换指定条目的 IMG 数据，重新计算 SHA-256"""
        with open(original_npk_path, "rb") as f:
            npk_data = f.read()

        if npk_data[:15] != b"NeoplePack_Bill":
            raise ValueError("不是有效的 NPK 文件")

        count = struct.unpack_from("<i", npk_data, 16)[0]
        INDEX_START = 20
        ENTRY_SIZE = 264

        entries = []
        for i in range(count):
            pos = INDEX_START + i * ENTRY_SIZE
            offset, size = struct.unpack_from("<ii", npk_data, pos)
            entries.append({"offset": offset, "size": size})

        data_start = entries[0]["offset"] if entries else (INDEX_START + count * ENTRY_SIZE + 32)

        new_entries = []
        cur = data_start
        for i, ent in enumerate(entries):
            sz = len(new_img_bytes) if i == replaced_index else ent["size"]
            new_entries.append({"offset": cur, "size": sz})
            cur += sz

        # 构建头部字节（magic + count + 索引表）
        header_buf = bytearray(INDEX_START + count * ENTRY_SIZE)
        header_buf[:INDEX_START] = npk_data[:INDEX_START]
        for i in range(count):
            pos = INDEX_START + i * ENTRY_SIZE
            name_bytes = npk_data[pos + 8:pos + ENTRY_SIZE]
            struct.pack_into("<ii", header_buf, pos, new_entries[i]["offset"], new_entries[i]["size"])
            header_buf[pos + 8:pos + ENTRY_SIZE] = name_bytes

        # 计算 SHA-256：覆盖 floor(header_size / 17) * 17 字节
        header_size = len(header_buf)
        hash_input_len = (header_size // 17) * 17
        sha256_hash = hashlib.sha256(header_buf[:hash_input_len]).digest()

        # 写入文件
        with open(new_npk_path, "wb") as f:
            f.write(header_buf)
            f.write(sha256_hash)
            f.seek(data_start)
            for i, ent in enumerate(entries):
                if i == replaced_index:
                    f.write(new_img_bytes)
                else:
                    f.write(npk_data[ent["offset"]:ent["offset"] + ent["size"]])

    def cleanup(self):
        pass
