"""DES/DEAL decoding for the fixed-key AA PDG payload variant."""
from __future__ import annotations

import base64
import struct
import zlib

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


def _schedules(data: bytes) -> tuple[tuple[int, ...], ...]:
    return tuple(
        struct.unpack_from("<32I", data, offset)
        for offset in range(0, len(data), 128)
    )


_sp_values = struct.unpack_from("<512I", _DATA)
_SP = tuple(_sp_values[i:i + 64] for i in range(0, 512, 64))
_AUX = _schedules(_DATA[2048:2816])
_AA = _schedules(_DATA[2816:3584])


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


def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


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


def decrypt_aa_payload(data: bytes) -> bytes:
    """Recover the first payload from an AA container."""
    if not is_aa_container(data):
        raise ValueError("not an AA JPEG PDG container")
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
