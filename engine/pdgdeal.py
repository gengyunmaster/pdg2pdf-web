"""DES/DEAL decoding for the fixed-key AA and derived-key AB PDG variants."""
from __future__ import annotations

import base64
import struct
import zlib
from functools import lru_cache

_MASK = 0xFFFFFFFF
_DATA = zlib.decompress(base64.b64decode(
    "eNplVYmWgjgQDMglh6IICiqgKAICHlxyiDN/5s6XLyTBmX07T0io7qqupAMDyB8AANld7zcgf97d2D2S/e2NMLLHu/hPn9bN"
    "3ygH/sG8fvJG024ONT65OAZQDPzgea/xM4ggDswdapF/+D9/+NgPNPDGdfo4if1hbyTA/sGwNhSD2uD9R/NN2ZQM02yqu1Fy"
    "d5cpu38GMsS6OYVwiHXzPlcGA9ZHES7DXKgDZBxBMRtxKITLmNPn/urhvAHDuVAL+kFqsAbCkDbmYicAeoJr+qyH+tRDNcDg"
    "G+eA7y9AEF/dpLu+AYDT/tbjPUbAX5fTp3RYhwOcTnyjysTXHw2YgzhQr8/vYn24zyGGrkNs4GE9gLSHXPCNAgOP+OMP1v5C"
    "ujCPGOp+/c8/LDf4/kZ1IUaQeHvgcRha2m0RCTHUZhJuLeix/thQkINbTILPFqM3oZuTFG5Fj1HDKcRHBulSJD4OaI6ODImO"
    "2sfP4GNoLomPBK75ifRagycS+UUalDzU/V3TwPk91iTclW6XuG9Acl/dM9GNcHdRjAPwIvtd5gic842WizoEsT4GPlzMgVyE"
    "wRyA9FHuN9LBmv+vR6C3FNbF9bA20kA1yaHDH/9IE3cb5qE1EVgbr62v0e2MLUO0D3Bo3v1krn+ruH7sLs7uYugLwPX5MGbL"
    "HHIqQ4yzh0XLv1o25KKYLf/GAORyCPvoQoz74wfYOAaQPtePHz+wqx9vg4+/3j5+bLge7GXwATVl9DV/A/S2/CN3Y48NX58e"
    "g1dPQG/huxv7eY/1sV6j5/Rc8EfrDfFeE3F67j8Yew/aMtaVhxrgE0PYwAdYG73hBK4DsIc3rjdoIC9fn7qDPwJjAK/TBjYH"
    "3jZnD/+N3v2mwG3vMBs3FfQ5oM+x0YiaAbkY6zk9jjho89827sDAseEcbfigjZ5hY359fPg29NHXx74w7289MPj9j0/kzwa4"
    "1tseGop8YN+CqhK2Sk2YjJgvZiNaGs2kxrjabixS8nwsuCSvR2dSTrwdYOeymy6Yg1Qk3JMTV86CUrmnxzupLm6ui0e1t4FX"
    "jwAvbm78ymX1gKAegu4xvq2NZJtSnjGx1XiHGcvEdMQDdxEGxDq00vEtHu+zO726VRpdNNzaKo9c+EolKSXcOiCSY1XQSRuM"
    "LHrXmJeMag4r1yL9e2Q19Kzm9xfLXl2thG2d8m45RCCcK1rZCtTUlFe+mUlVrDtWChrHZ2hha9DbZyyH61QyG78VTWYTPSWr"
    "EQit3LR0+rjuHmvCOd2KiXm756fTyqDzWCjjiD6Zivdo1VtMqKzhTNqNn2mTW7AIL5OGUHZSUei7bBruE8eONpFhCeujEeil"
    "NzGMi3Mf7eaxIi/T9lSEN9lkzO0yc6L7+JQcVFV88FIhspmoOPs2AIdMoRx3wz5uEluPArGs9YXO2Eo18Wk9NPy5IGancEau"
    "54KsHGfVWjtumOkoPKtcc9jcruIx5jKd9lWHrB/6bMHGObeapq4zYfahc1Zf3vwizSLZ5RKZU0anIKS1J2HOZkHLRldw1cLS"
    "5puxSa3sJj60gCulPZksdtFsyRp7euWZD1PhVhp13gmz8OrPR1pm7AhhtOZ1jZ3kZ80mF1fHnbCKd5KTsXaltulKlMQ9r4im"
    "XTmF6nlkynPFo51pq+ski3UuuPremLm1Y+JFVHt9Vhf5izkEvO+cRpu5f6JPup7u14danEbHeRIs9rG7XbpXLR2F+y2bBaZ6"
    "dxpWmHvzfFXa26mxLvljRqcm0GjJHRWLKps9tVxkV+MKbPabZFssBbYw3EKK1TZ4xhP2qWvBOS79Z71sz2Pfb/Vnnejxq5U2"
    "Z/+1XzfTySVUbqvmJcWv2ea19CqLYcvKSupMU73W0dqs3ca5YxrW5pJq64TfWn72EpJoUZTSiZ0+l0XIbpvEaZ7WhLoVoeCy"
    "7eN6iR8uu/TO1UUQ881cb++610xXgpZoUfsczTNlnj2L6TK7MONzLajlM5WnCns8R7JuWDR7yRrenexjIb8q+eu0b5aRU0RJ"
    "uKmnclkvNqke5VbdeKd6n67vq+clcpjiHoVH0T63tSk8o+dccPOADxf5y3DJizFtNSnXlwU7vzbNrF2oxfP1JMNa0c5Zvrz5"
    "xCRLxOr1qHZ8IdTOkfcvqbA5x2aQTT1z+3JLV5pejaVTNsk2bUeT8foy3qilZ9WaW9TWVlaSMJu6I2s8nVijUeNeVsH5auYP"
    "ecok25tVBV5rkAtTl5Kp4Qt0oYQvSm2YekceVV48mWbJtofokYrh5MLd4yAz9mVhtHdmF1byyar19GW0nHCNeHNDVOyFV0s5"
    "od02tdevjW0smBOXH0KLtsjj7awuYiL32CBcz5x4ueYet1FB1y4jLMLUJxlNuWgzKy9z/aAHubSz7W16LpLMutgVNw8PFfUS"
    "J5pcnff+rKIsXz1wl1TaidLSPDQ6sJqlU4PkdSt3d3t9n4/Z7d4iS3smL9sHfyknNAvEB0HSW3oXy+vrLlLzMT8nEu+gq/O7"
    "NYnsFbHkRlOqPRwWK/LQzPNq8dgylMdNb5EjMrrNZDP76ArHMyhuu/uulh1t0e49nY7ZNQ8c7+BKZKQojHsQtrIOdLal/wWH"
    "/T/f"
))
_KEY_DATA = zlib.decompress(base64.b64decode(
    "eNpl1UGS6ygQBFDAqBt5hW9AOLzQUvc/3bwqPDET/3dHOkkVpRRFIZVSyiz5t/AqpdKVrHRdZYgDXpgWB0zXJaHcJRMXpitd"
    "6UqLy70BL0yLA6bd341nSQN+gz7pkz7pk584YH7iQxwwfa54wLvkg/Eb9Emf9EmLy70B8xOXewOmz/Vdeul+e6wiBzTuPcNR"
    "lkmCR+p0p7H4zErJO/ARqzaxyjvw0aMaxZw1xcF8eeJTHKLkYfjxG/+fso1p3DFhzod3hw9vutNY3L07jw/vDh/etLwDH1jc"
    "nA/vDubLE+dN41hgy+0t5fkVDQY8WxYnhrkDz5jWaHBxiEd3uDRzF59RqkbDgGeL209TZ+7iMzqp0SAun1aglu3EL4r5oGHA"
    "85HFHeJDfIgP8SE+xIe4fH4w4AnlQcOAJ4jL5wfi8mkQl5+dXcpu+vJt/J5buXf62NXxBBPPeNIm3sTxbMe3fI9vGeKJf+DX"
    "+Ad+dzU98cQzVtbEmzieeGX71TxE++D0bKcb39FS0hffG9948V18b3y3aLkGD3MbPIx/4Nf4B9yf7+J74xsvvovvjW+8/6JQ"
    "UYa5z0H0enbW3Ec7ni7Oar3FFuCK673fHtPPC79m34XDL/xyfcqb5r3wS96UN/ELv+5v3WecEpjR7TCjayEiC8zjP/nTgPnT"
    "aT39TP6TvyFg/rSYPP6T/+RPA+ZPl2/vl28PxuLH7oAyjn0goulLxVA6hnJgiJR4W1WDs5Y8/2e8A+SeR9y2iZsn94Qq94Qq"
    "9zzygLURJiaOmNwx8G/88zSO6KGKgb84PjBEQ57RoHL5N/6Nf+Pf+Is3cfPk8hfHwF+87RP+vwrs7RjZEDMrEtt/RRsYX3Vv"
    "xxXbYnzVfTz+W8E+JiOOi3GsSH6T3+Q3+fSksfH1V8X39o9oA+PYgWi3K9rO+Dr29l/RBsbX8WfF+Ha+ID8rKL/Jb/KbfJov"
    "yKe/r/9dhJUfoPiIxaWRH5fxXX6MLtfiW3bl92zgkY+/8tTI7yOP74ojbEzn0q5conzX6EVj+X1k+Va+RAYeb/pN44FHlvbK"
    "Eg883vSbxgOPXH4skR+W3+UDjUeW5soSyXeNftNYvmfSmfH3L/0De78/DQ=="
))
_FIXED = bytes.fromhex("08028200080222013850800008029200")
_MASTER = bytes.fromhex("0123456789abcdef")


def _schedules(data: bytes) -> tuple[tuple[int, ...], ...]:
    return tuple(
        struct.unpack_from("<32I", data, offset)
        for offset in range(0, len(data), 128)
    )


_sp_values = struct.unpack_from("<512I", _DATA)
_SP = tuple(_sp_values[i:i + 64] for i in range(0, 512, 64))
_AUX = _schedules(_DATA[2048:2816])
_AA = _schedules(_DATA[2816:3584])
_KEY_TABLES = tuple(
    struct.unpack_from("<64I", _KEY_DATA, index * 0x100)
    for index in range(8)
)
_KEY_ROT = _KEY_DATA[2048:2064]


def _ror(value: int, count: int) -> int:
    return ((value >> count) | (value << (32 - count))) & _MASK


def _permute(a: int, b: int, shift: int, mask: int) -> tuple[int, int]:
    change = ((a >> shift) ^ b) & mask
    return (a ^ (change << shift)) & _MASK, b ^ change


def _des_encrypt(block: bytes, schedule: tuple[int, ...]) -> bytes:
    right, left = struct.unpack("<II", block)
    left, right = _permute(left, right, 4, 0x0F0F0F0F)
    right, left = _permute(right, left, 16, 0xFFFF)
    left, right = _permute(left, right, 2, 0x33333333)
    right, left = _permute(right, left, 8, 0x00FF00FF)
    left, right = _permute(left, right, 1, 0x55555555)

    def round_value(current: int, other: int, index: int) -> int:
        u = (other ^ schedule[index]) & 0x3F3F3F3F
        t = (_ror(other, 4) ^ schedule[index + 1]) & 0x3F3F3F3F
        mixed = (
            _SP[0][u & 0xFF] | _SP[1][t & 0xFF]
            | _SP[2][(u >> 8) & 0xFF] | _SP[3][(t >> 8) & 0xFF]
            | _SP[4][(u >> 16) & 0xFF] | _SP[5][(t >> 16) & 0xFF]
            | _SP[6][(u >> 24) & 0xFF] | _SP[7][(t >> 24) & 0xFF]
        )
        return current ^ mixed

    for index in range(0, 32, 4):
        left = round_value(left, right, index)
        right = round_value(right, left, index + 2)

    left, right = _permute(left, right, 1, 0x55555555)
    right, left = _permute(right, left, 8, 0x00FF00FF)
    left, right = _permute(left, right, 2, 0x33333333)
    right, left = _permute(right, left, 16, 0xFFFF)
    left, right = _permute(left, right, 4, 0x0F0F0F0F)
    return struct.pack("<II", left, right)


def _des_key_schedule(raw: bytes) -> tuple[int, ...]:
    if len(raw) != 8:
        raise ValueError("DES key must be 8 bytes")
    d, a = struct.unpack("<II", raw)
    change = ((a >> 4) ^ d) & 0x0F0F0F0F
    d ^= change
    a ^= (change << 4) & 0xFFFFFFFF
    change = ((d >> 4) ^ a) & 0x01010101
    a ^= change
    d ^= (change << 4) & 0xFFFFFFFF
    values = [d, a]
    for index, value in enumerate(values):
        change = ((value >> 9) ^ value) & 0x550055
        value ^= change
        value ^= (change << 9) & 0xFFFFFFFF
        change = ((value >> 18) ^ value) & 0x3333
        value ^= change
        value ^= (change << 18) & 0xFFFFFFFF
        values[index] = value
    d, a = values
    change = ((a >> 16) ^ a) & 0xFF
    a ^= change
    a ^= (change << 16) & 0xFFFFFFFF
    d &= 0x0FFFFFFF
    a &= 0x0FFFFFFF
    output = []
    for round_index in range(16):
        shift = 2 if _KEY_ROT[round_index] else 1
        d = ((d >> shift) | (d << (28 - shift))) & 0xFFFFFFFF
        a = ((a >> shift) | (a << (28 - shift))) & 0xFFFFFFFF
        first = _KEY_TABLES[0][d & 0x3F]
        first |= _KEY_TABLES[1][((d >> 8) & 0xFF) >> 1 & 0x3F]
        index = ((d >> 16) & 0x1D) | ((d >> 17) & 0x20) | ((d >> 22) & 2)
        first |= _KEY_TABLES[2][index]
        index = ((d >> 2) & 0x30) | (((d >> 8) & 0xFF) >> 7) | ((d >> 24) & 0x0E)
        first |= _KEY_TABLES[3][index]
        second = _KEY_TABLES[4][a & 0x3F]
        index = ((a >> 8) & 0x3D) | ((a >> 14) & 2)
        second |= _KEY_TABLES[5][index]
        second |= _KEY_TABLES[6][(a >> 16) & 0x3F]
        index = ((a >> 6) & 2) | ((a >> 18) & 0x30) | ((a >> 24) & 0x0D)
        second |= _KEY_TABLES[7][index]
        output.extend((
            (first & 0xFFFF) | ((second & 0xFFFF) << 16),
            (second & 0xFFFF0000) | (first >> 16),
        ))
    return tuple(output)


def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


@lru_cache(maxsize=64)
def _deal_schedules(raw: bytes) -> tuple[tuple[int, ...], ...]:
    if len(raw) != 16:
        raise ValueError("DEAL-128 key must be 16 bytes")
    master = _des_key_schedule(_MASTER)
    temporary = raw[:8]
    schedules = []
    steps = ((8, 0), (0, 0x80), (8, 0x40), (0, 0x20), (8, 0x10))
    for index in range(6):
        temporary = _des_encrypt(temporary, master)
        schedules.append(_des_key_schedule(temporary))
        if index < 5:
            offset, flag = steps[index]
            part = bytearray(raw[offset:offset + 8])
            part[0] ^= flag
            temporary = _xor(temporary, part)
    return tuple(schedules)


def _deal_decrypt(block: bytes, schedules: tuple[tuple[int, ...], ...]) -> bytes:
    a, b = block[:8], block[8:]
    for index in range(5, -1, -1):
        if index & 1:
            a = _xor(a, _des_encrypt(b, schedules[index]))
        else:
            b = _xor(b, _des_encrypt(a, schedules[index]))
    return a + b


def _deal_encrypt(block: bytes, schedules: tuple[tuple[int, ...], ...]) -> bytes:
    a, b = block[:8], block[8:]
    for index in range(6):
        if index & 1:
            a = _xor(a, _des_encrypt(b, schedules[index]))
        else:
            b = _xor(b, _des_encrypt(a, schedules[index]))
    return a + b


def is_aa_container(data: bytes) -> bool:
    return len(data) >= 140 and data[:2] == b"HH" and data[0x0F] == 0xAA


def is_aa_jpeg(data: bytes) -> bool:
    return is_aa_container(data) and data[0x0E] == 0x4A


def is_aa_djvu(data: bytes) -> bool:
    return is_aa_container(data) and data[0x0E] == 0x44


def decrypt_aa_payload(data: bytes) -> bytes:
    """Recover the first payload from an AA container."""
    if not is_aa_container(data):
        raise ValueError("not an AA PDG container")
    offset, length = struct.unpack_from("<II", data, 0x18)
    if offset < 140 or length < 544 or offset + length > len(data):
        raise ValueError("invalid AA PDG payload bounds")
    auxiliary = data[0x38] != 0
    if auxiliary and data[0x39] != 0x86:
        raise ValueError("unsupported PDG auxiliary encryption")
    payload = bytearray(data[offset:offset + length])
    for position in range(0, 544, 32):
        block = bytes(payload[position:position + 16])
        if auxiliary:
            block = _deal_decrypt(block, _AUX)
        block = _deal_decrypt(block, _AA)
        payload[position:position + 16] = block
    return bytes(payload)


def decrypt_aa_jpeg(data: bytes) -> bytes:
    payload = decrypt_aa_payload(data)
    if not payload.startswith(b"\xff\xd8\xff"):
        raise ValueError("AA PDG decryption did not produce a JPEG")
    return payload


def decrypt_aa_djvu(data: bytes) -> bytes:
    if not is_aa_djvu(data):
        raise ValueError("not an AA DjVu PDG container")
    payload = decrypt_aa_payload(data)
    if not payload.startswith(b"AT&TFORM"):
        raise ValueError("AA PDG decryption did not produce DjVu")
    return payload


def decrypt_ab_payload(data: bytes) -> bytes:
    if len(data) < 140 or not data.startswith(b"HH") or data[0x0F] != 0xAB:
        raise ValueError("not an AB PDG container")
    offset, length = struct.unpack_from("<II", data, 0x18)
    if offset < 140 or length < 544 or offset + length > len(data):
        raise ValueError("invalid AB PDG payload bounds")
    auxiliary = data[0x38] != 0
    if auxiliary and data[0x39] != 0x86:
        raise ValueError("unsupported AB auxiliary encryption")
    width, height = struct.unpack_from("<HH", data, 0x10)
    if auxiliary:
        width -= 49
    if width <= 0:
        raise ValueError("invalid corrected AB width")
    header = bytearray(data[:140])
    struct.pack_into("<HH", header, 0x10, height, width)
    raw_key = _xor(header[0x0C:0x1C], _FIXED)
    schedules = _deal_schedules(raw_key)
    payload = bytearray(data[offset:offset + length])
    for position in range(0, 544, 32):
        block = bytes(payload[position:position + 16])
        if auxiliary:
            block = _deal_decrypt(block, _AUX)
        payload[position:position + 16] = _deal_decrypt(block, schedules)
    return bytes(payload)


def decrypt_ab_jpeg(data: bytes) -> bytes:
    payload = decrypt_ab_payload(data)
    if not payload.startswith(b"\xff\xd8\xff"):
        raise ValueError("AB PDG decryption did not produce a JPEG")
    return payload
