"""PINKY_WIP: single-writer Alpha channel, 64-bit Windows x86 only."""
import ctypes as C
import math
import platform
import struct

from assist_core import HANDS, FINGERS, FINGER, check_control

_NAME = r"Local\RoyPinkyAlpha01"
_BONES = ("0", "1", *map(str, range(16, 26)), "29", "30")
_FINGER = struct.Struct("<4Q30d")
_FRAME = struct.Struct("<4Q2d196f")
_FRAME_BASE = 16 + 16 + 4 * _FINGER.size
_SIZE = _FRAME_BASE + 2 * (8 + _FRAME.size)
assert _SIZE == 2800


def _function(kernel, name, result, *args):
    f = getattr(kernel, name)
    f.argtypes = args
    f.restype = result
    return f


def _encode(item, finger):
    off = bytes(_FINGER.size)
    if not item:
        return off
    control = check_control(item["control"])
    if not control["enabled"] or not item.get("target"):
        return off
    profile = item["profile"]
    values = []
    for j in FINGER[finger]["joints"]:
        o, u = profile["o"][j], profile["u"][j]
        if len(o) != 4 or len(u) != 3:
            raise ValueError("invalid joint")
        values.extend((*o, *u, profile["C"][j], profile["sigma"][j], item["target"][j]))
    if not all(map(math.isfinite, values)):
        raise ValueError("nonfinite profile")
    opening = control["openOverride"]
    d = control["deadZone"]
    return _FINGER.pack(item["gen"], d, control["level"], d if opening is None else opening, *values)


class Client:
    def __init__(self):
        if C.sizeof(C.c_void_p) != 8 or platform.machine().lower() not in ("amd64", "x86_64"):
            raise OSError("Windows x64 required")
        k = C.WinDLL("kernel32", use_last_error=True)
        p, s, i = C.c_void_p, C.c_wchar_p, C.c_uint32
        self._release = _function(k, "CloseHandle", i, p)
        self._unmap = _function(k, "UnmapViewOfFile", i, p)
        self._now = _function(k, "GetTickCount64", C.c_uint64)
        self._seen = [0, 0]
        self._address = self._mapping = None
        mutex = _function(k, "CreateMutexW", p, p, i, s)
        open_mapping = _function(k, "OpenFileMappingW", p, i, i, s)
        view = _function(k, "MapViewOfFile", p, p, i, i, i, C.c_size_t)
        self._owner = mutex(None, 0, _NAME + "GUI")
        try:
            if not self._owner or C.get_last_error() == 183:
                raise OSError("Alpha GUI already connected or unavailable")
            self._mapping = open_mapping(6, 0, _NAME)
            if not self._mapping:
                raise OSError("Alpha driver unavailable")
            self._address = view(self._mapping, 6, 0, 0, _SIZE)
            if not self._address:
                raise OSError("Alpha mapping unavailable")
            self.publish(False, 0, {})
        except BaseException:
            self._dispose()
            raise

    def _check(self):
        if not self._address or C.c_uint64.from_address(self._address).value != 0xA101:
            raise OSError("Alpha disconnected")

    def publish(self, enabled, revision, fingers):
        self._check()
        # Aligned 64-bit accesses are atomic on x64. Its store order and
        # separate ctypes calls keep the odd sequence visible before the payload.
        seq = C.c_uint64.from_address(self._address + 8)
        odd = seq.value | 1
        try:
            payload = bytes(4 * _FINGER.size)
            if enabled:
                payload = b"".join(_encode(fingers.get((h, f)), f)
                                   for h in HANDS for f in FINGERS)
            data = struct.pack("<QQ", self._now(), revision if enabled else 0) + payload
            seq.value = odd
            C.memmove(self._address + 16, data, len(data))
        except BaseException:
            seq.value = odd
            C.memset(self._address + 16, 0, _FRAME_BASE - 16)
            raise
        finally:
            seq.value = odd + 1

    def read(self):
        self._check()
        frames = []
        for index, hand in enumerate(HANDS):
            addr = self._address + _FRAME_BASE + index * (_FRAME.size + 8)
            seq = C.c_uint64.from_address(addr)
            before = seq.value
            if before & 1 or not before:
                continue
            data = C.string_at(addr + 8, _FRAME.size)
            if before != seq.value:
                continue
            t, gen, serial, revision, ring, pinky, *values = _FRAME.unpack(data)
            if self._seen[index] >= serial or not 0 <= self._now() - t <= 400:
                continue
            self._seen[index] = serial

            def pose(start):
                return {bone: values[i*7:i*7+7] for i, bone in enumerate(_BONES, start)}

            frames.append(dict(hand=hand, t=t, gen=gen, serial=serial, revision=revision,
                               delta=dict(ring=ring, pinky=pinky), raw=pose(0), sent=pose(14)))
        return frames

    def _dispose(self):
        if self._address:
            self._unmap(self._address)
        if self._mapping:
            self._release(self._mapping)
        if self._owner:
            self._release(self._owner)
        self._address = self._mapping = self._owner = None

    def close(self):
        try:
            if self._address:
                self.publish(False, 0, {})
        except OSError:
            pass
        finally:
            self._dispose()
