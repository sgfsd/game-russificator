"""Distribution of patched UnityFS files without packaging the game itself."""
import random
import struct

import lz4.block
import pytest

from russificator.core import delta


def bundle(data, *, compressed, tail=False):
    # Plain UnityFS 7, combined directory, mix of raw and LZ4 blocks.
    blocks, rows = [], []
    stride = 128 << 10 if compressed else len(data)
    for i in range(0, len(data), stride):
        chunk = data[i:i + stride]
        codec = 2 if compressed and i % (stride * 4) else 0
        packed = lz4.block.compress(chunk, store_size=False) if codec else chunk
        blocks.append(packed)
        rows.append(struct.pack(">IIH", len(chunk), len(packed), codec))
    meta = (bytes(16) + struct.pack(">I", len(rows)) + b"".join(rows)
            + struct.pack(">IQQI", 1, 0, len(data), 0) + b"test.assets\0")
    info = lz4.block.compress(meta, store_size=False) if compressed else meta
    flags = 0x40 | (0x203 if compressed else 0) | (0x80 if tail else 0)
    base = b"UnityFS\0" + struct.pack(">I", 7) + b"5.x.x\0" + b"2021.3.18f1\0"
    pad = bytes(-(len(base) + 20) % 16)
    offset = bytes(-len(info) % 16) if compressed and not tail else b""
    payload = b"".join(blocks)
    body = payload + info if tail else info + offset + payload
    length = len(base) + 20 + len(pad) + len(body)
    return base + struct.pack(">QIII", length, len(info), len(meta), flags) + pad + body


@pytest.mark.parametrize("tail", [False, True])
def test_compressed_source_prepared_archive_roundtrip(tmp_path, tail):
    orig, new, patch, out = (tmp_path / n for n in ("a", "b", "patch", "target"))
    rng = random.Random(17)
    # LZ4 must actually change most bytes, while leaving many unique anchors.
    data = b"".join(rng.randbytes(128) * 4 for _ in range(9200))
    orig.write_bytes(bundle(data, compressed=True, tail=tail))
    new.write_bytes(bundle(data[:770011] + rng.randbytes(128901) + data[770018:], compressed=False))
    info = delta.make_patch(orig, new, patch)
    assert info and info["patch_size"] < 200_000
    assert info["orig_size"] == orig.stat().st_size and info["orig_sha1"] == delta.sha1_file(orig)
    assert delta.read_header(patch)["basis"] == "unityfs-lz4-v1"
    delta.apply_patch(orig, patch, out)
    assert out.read_bytes() == new.read_bytes()

    # Only a byte-identical original can be the basis. No partial writes on failure.
    out.write_bytes(b"keep")
    changed = orig.read_bytes()
    orig.write_bytes(changed[:-1] + bytes([changed[-1] ^ 1]))
    with pytest.raises(delta.PatchError):
        delta.apply_patch(orig, patch, out)
    orig.write_bytes(changed)
    patch.write_bytes(patch.read_bytes()[:-1])
    with pytest.raises(delta.PatchError):
        delta.apply_patch(orig, patch, out)
    assert out.read_bytes() == b"keep" and not list(tmp_path.glob("*.rutmp"))


def test_legacy_raw_patch_and_unsupported_bundle(tmp_path):
    orig, new, patch = (tmp_path / n for n in ("a", "b", "p"))
    orig.write_bytes(b"A" * 5000)
    new.write_bytes(b"A" * 5000 + b"changed")
    assert delta.make_patch(orig, new, patch)
    assert patch.read_bytes().startswith(b"RUDELTA1")
    delta.apply_patch(orig, patch, orig)
    assert orig.read_bytes() == new.read_bytes()
    orig.write_bytes(b"UnityFS\0" + b"\0" * 70)
    new.write_bytes(bundle(random.Random(1).randbytes(2 << 20), compressed=False))
    assert delta.make_patch(orig, new, patch) is None


def test_sparse_atlas_growth_is_copied_as_empty_blocks(tmp_path):
    # An atlas with extra blank rows should fit a small literal budget.
    orig, new, patch, out = (tmp_path / n for n in ("orig", "expanded", "diff", "out"))
    rng = random.Random(8)
    left = rng.randbytes(65536 * 24)
    right = rng.randbytes(65536 * 27)
    orig.write_bytes(bundle(left + bytes(256 << 10) + right, compressed=True))
    new.write_bytes(bundle(left + bytes(4096 << 10) + right, compressed=False))
    info = delta.make_patch(orig, new, patch, max_literal_ratio=0.1)
    assert info and info["literal"] < 500_000
    delta.apply_patch(orig, patch, out)
    assert out.read_bytes() == new.read_bytes()
