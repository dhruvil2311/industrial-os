import socket
import struct
import threading

import pytest

from tmt_mlops.industrial.documents import ping_clamav, scan_with_clamav


def _read_exact(connection, length):
    received = bytearray()
    while len(received) < length:
        chunk = connection.recv(length - len(received))
        if not chunk:
            raise ConnectionError("Scanner closed before completing its request")
        received.extend(chunk)
    return bytes(received)


@pytest.mark.parametrize(
    ("scanner_response", "expected_status"),
    [(b"stream: OK\0", "clean"), (b"stream: Eicar FOUND\0", "infected")],
)
def test_clamav_instream_protocol(scanner_response, expected_status, monkeypatch):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    monkeypatch.setenv("CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setenv("CLAMAV_PORT", str(server.getsockname()[1]))
    scanned = []

    def serve():
        with server.accept()[0] as connection:
            assert _read_exact(connection, len(b"zINSTREAM\0")) == b"zINSTREAM\0"
            payload = bytearray()
            while True:
                size = struct.unpack("!I", _read_exact(connection, 4))[0]
                if size == 0:
                    break
                payload.extend(_read_exact(connection, size))
            scanned.append(bytes(payload))
            connection.sendall(scanner_response)

    worker = threading.Thread(target=serve)
    worker.start()
    try:
        assert scan_with_clamav(b"test document bytes") == expected_status
    finally:
        worker.join(timeout=3)
        server.close()
    assert not worker.is_alive()
    assert scanned == [b"test document bytes"]


def test_clamav_invalid_response_fails_closed(monkeypatch):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    monkeypatch.setenv("CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setenv("CLAMAV_PORT", str(server.getsockname()[1]))

    def serve():
        with server.accept()[0] as connection:
            _read_exact(connection, len(b"zINSTREAM\0"))
            while struct.unpack("!I", _read_exact(connection, 4))[0]:
                raise AssertionError("Unexpected document payload")
            connection.sendall(b"unknown response\0")

    worker = threading.Thread(target=serve)
    worker.start()
    try:
        with pytest.raises(RuntimeError, match="invalid response"):
            scan_with_clamav(b"")
    finally:
        worker.join(timeout=3)
        server.close()
    assert not worker.is_alive()


def test_clamav_ping_confirms_service_health(monkeypatch):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    monkeypatch.setenv("CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setenv("CLAMAV_PORT", str(server.getsockname()[1]))

    def serve():
        with server.accept()[0] as connection:
            assert _read_exact(connection, len(b"zPING\0")) == b"zPING\0"
            connection.sendall(b"PONG\0")

    worker = threading.Thread(target=serve)
    worker.start()
    try:
        ping_clamav()
    finally:
        worker.join(timeout=3)
        server.close()
    assert not worker.is_alive()


def test_clamav_ping_requires_configured_service(monkeypatch):
    monkeypatch.delenv("CLAMAV_HOST", raising=False)
    with pytest.raises(RuntimeError, match="CLAMAV_HOST is required"):
        ping_clamav()
