import pytest
from cryptography.exceptions import InvalidTag
from synopsis.vault import _HEADER, _SLOT, CHUNK, SealedFile, Vault


@pytest.fixture
def key(tmp_path):
    vault = Vault.open(tmp_path / "key")
    return vault.unwrap(vault.new_record_key())


def test_master_key_is_private_and_stable(tmp_path):
    first = Vault.open(tmp_path / "key")
    assert (tmp_path / "key").stat().st_mode & 0o777 == 0o600
    assert Vault.open(tmp_path / "key").database_key() == first.database_key()


def test_append_reopen_and_random_reads(tmp_path, key):
    data = bytes(range(256)) * 400
    with SealedFile(tmp_path / "a", key, create=True) as f:
        for i in range(0, 50_000, 777):
            f.append(data[i : min(i + 777, 50_000)])
    with SealedFile(tmp_path / "a", key, create=True) as f:
        assert f.size == 50_000
        f.append(data[50_000:])
    with SealedFile(tmp_path / "a", key) as f:
        assert b"".join(f.read()) == data
        assert b"".join(f.read(CHUNK - 5, CHUNK + 9)) == data[CHUNK - 5 : CHUNK + 9]
        assert b"".join(f.read(len(data) - 3, len(data) + 99)) == data[-3:]


def test_nothing_readable_on_disk_and_tampering_is_noticed(tmp_path, key):
    with SealedFile(tmp_path / "a", key, create=True) as f:
        f.append(b"secret words " * 5000)
    raw = bytearray((tmp_path / "a").read_bytes())
    assert b"secret" not in raw
    raw[_HEADER + 100] ^= 1
    (tmp_path / "a").write_bytes(raw)
    with SealedFile(tmp_path / "a", key) as f, pytest.raises(InvalidTag):
        b"".join(f.read())


def test_slots_cannot_be_swapped(tmp_path, key):
    with SealedFile(tmp_path / "a", key, create=True) as f:
        f.append(b"a" * CHUNK + b"b" * CHUNK)
    raw = (tmp_path / "a").read_bytes()
    one, two = raw[_HEADER : _HEADER + _SLOT], raw[_HEADER + _SLOT :]
    (tmp_path / "a").write_bytes(raw[:_HEADER] + two + one)
    with pytest.raises(InvalidTag):
        SealedFile(tmp_path / "a", key)


def test_a_power_cut_costs_only_the_last_second(tmp_path, key):
    with SealedFile(tmp_path / "a", key, create=True) as f:
        f.append(b"x" * (CHUNK * 3))
    path = tmp_path / "a"
    raw = bytearray(path.read_bytes())
    raw[-40:] = bytes(40)
    path.write_bytes(raw)
    with pytest.raises(InvalidTag):
        SealedFile(path, key)
    with SealedFile(path, key, torn=True) as f:
        assert f.size == CHUNK * 2
    with SealedFile(path, key, create=True) as f:
        assert f.size == CHUNK * 2
        f.append(b"y" * 10)
        assert b"".join(f.read()) == b"x" * (CHUNK * 2) + b"y" * 10


def test_another_key_cannot_open_it(tmp_path, key):
    with SealedFile(tmp_path / "a", key, create=True) as f:
        f.append(b"hello")
    with pytest.raises(InvalidTag):
        SealedFile(tmp_path / "a", b"0" * 32)


def test_the_wrong_key_does_not_wipe_a_recording(tmp_path, key):
    with SealedFile(tmp_path / "a", key, create=True) as f:
        f.append(b"x" * (CHUNK * 9))
    with pytest.raises(InvalidTag):
        SealedFile(tmp_path / "a", b"0" * 32, create=True)
