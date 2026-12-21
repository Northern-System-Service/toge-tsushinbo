"""地理院の標高PNG（dem5a_png・dem5b_png・dem_png）を、numpy と zlib だけで読む。

PNG は 8 ビットの RGB（カラータイプ 2、インターレースなし）だけを扱う。
標高は x = R×65536 + G×256 + B として、x < 2^23 なら x×0.01 m、x = 2^23 なら値なし、x > 2^23 なら (x − 2^24)×0.01 m。
（国土地理院「標高タイルの詳細仕様」の決まり）
"""

import struct
import zlib

import numpy as np

SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _unfilter(raw, height, stride, bpp):
    """PNG の行ごとのフィルタ（0 なし、1 Sub、2 Up、3 Average、4 Paeth）を戻す。
    左の画素に依存するフィルタは、Python の整数の並びで 1 バイトずつ戻す（numpy の小さな配列より速い）。"""
    out = bytearray(height * stride)
    prev = bytes(stride)
    pos = 0
    for row in range(height):
        kind = raw[pos]
        line = raw[pos + 1:pos + 1 + stride]
        pos += stride + 1
        if kind == 0:
            cur = bytearray(line)
        elif kind == 2:
            cur = bytearray((x + u) & 0xFF for x, u in zip(line, prev))
        elif kind in (1, 3, 4):
            cur = bytearray(stride)
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up = prev[i]
                if kind == 1:
                    pred = left
                elif kind == 3:
                    pred = (left + up) >> 1
                else:
                    upleft = prev[i - bpp] if i >= bpp else 0
                    pp = left + up - upleft
                    pa, pb, pc = abs(pp - left), abs(pp - up), abs(pp - upleft)
                    pred = left if pa <= pb and pa <= pc else (up if pb <= pc else upleft)
                cur[i] = (line[i] + pred) & 0xFF
        else:
            raise ValueError(f"PNG のフィルタの種類が不明: {kind}")
        out[row * stride:(row + 1) * stride] = cur
        prev = cur
    return np.frombuffer(bytes(out), dtype=np.uint8).reshape(height, stride)


def read_rgb(data):
    if data[:8] != SIGNATURE:
        raise ValueError("PNG ではない")
    pos, idat, header = 8, [], None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
        pos += 12 + length
    width, height, depth, color, _, _, interlace = header
    if depth != 8 or color != 2 or interlace != 0:
        raise ValueError(f"扱えない PNG: ビット {depth}、カラータイプ {color}、インターレース {interlace}")
    raw = zlib.decompress(b"".join(idat))
    return _unfilter(raw, height, width * 3, 3).reshape(height, width, 3)


def read_dem_png(data):
    """標高PNGのバイト列から、標高 [m] の配列（値なしは NaN、float32）を返す。"""
    rgb = read_rgb(data).astype(np.int64)
    x = (rgb[..., 0] << 16) | (rgb[..., 1] << 8) | rgb[..., 2]
    z = np.where(x < 2**23, x, x - 2**24).astype(np.float64) * 0.01
    z[x == 2**23] = np.nan
    return z.astype(np.float32)
