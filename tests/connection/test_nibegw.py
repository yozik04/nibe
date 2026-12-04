import asyncio
import binascii
import time
from typing import Any
from unittest.mock import Mock, call

import pytest

from nibe.coil import Coil, CoilData
from nibe.connection.nibegw import ConnectionStatus, NibeGW, xor8
from nibe.exceptions import (
    NoMappingException,
    ReadException,
    ReadTimeoutException,
    WriteException,
)
from nibe.heatpump import HeatPump, Model, ProductInfo


@pytest.fixture(name="heatpump")
async def fixture_heatpump() -> HeatPump:
    heatpump = HeatPump(Model.F1255)
    heatpump.word_swap = True
    await heatpump.initialize()
    return heatpump


@pytest.fixture(name="transport")
async def fixture_transport():
    return Mock()


@pytest.fixture(name="nibegw")
async def fixture_nibegw(heatpump: HeatPump, transport: Mock):
    nibegw = NibeGW(heatpump, "127.0.0.1")
    assert nibegw.status == ConnectionStatus.UNKNOWN
    nibegw.connection_made(transport)
    return nibegw


def _enqueue_datagram(nibegw: NibeGW, data: str):
    asyncio.get_event_loop().call_soon(
        nibegw.datagram_received, binascii.unhexlify(data), ("127.0.0.1", 12345)
    )


def _modbus_response(command: int, data: bytes) -> bytes:
    escaped = data.replace(b"\x5c", b"\x5c\x5c")
    body = bytes((0, 0x20, command, len(escaped))) + escaped
    return b"\x5c" + body + bytes((xor8(body),))


def _receive_logset(nibegw: NibeGW, words: list[tuple[int, int]]) -> None:
    payload = b"".join(
        address.to_bytes(2, "little") + word.to_bytes(2, "little")
        for address, word in words
    )
    nibegw.datagram_received(_modbus_response(0x68, payload), ("127.0.0.1", 12345))


@pytest.mark.parametrize("word_swap", [False, True, None])
async def test_logset_32bit_word_order_ignores_word_swap(
    transport: Mock, word_swap: bool | None
):
    # LOG.SET captured from a VVM 320 with 48852 = 0
    heatpump = HeatPump(Model.VVM320)
    heatpump.word_swap = word_swap
    await heatpump.initialize()
    nibegw = NibeGW(heatpump, "127.0.0.1")
    nibegw.connection_made(transport)
    coil = heatpump.get_coil_by_address(44069)
    received = Mock()
    heatpump.subscribe(HeatPump.COIL_UPDATE_EVENT, received)

    _enqueue_datagram(
        nibegw,
        "5c00206850d4be000025ac089e26ac00008f9c1500909c0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ffff0000ed",
    )
    await asyncio.sleep(0)

    received.assert_any_call(CoilData(coil, 40456))


@pytest.fixture(name="colliding_coil")
def fixture_colliding_coil(heatpump: HeatPump, monkeypatch: pytest.MonkeyPatch):
    coil = Coil(
        32473,
        "energy",
        "Energy",
        "u32",
        1000,
        low_word_sufficient=True,
        f_series_word_collision=True,
    )
    monkeypatch.setitem(heatpump._address_to_coil, str(coil.address), coil)
    return coil


@pytest.mark.parametrize(
    "high_word_slots",
    [[(40080, 0)], [(40080, 251)], [(0xFFFF, 0)], []],
    ids=["high-word", "neighbour-value", "dropped", "missing"],
)
async def test_logset_low_word_sufficient(
    nibegw: NibeGW, heatpump: HeatPump, high_word_slots: list[tuple[int, int]]
):
    nibegw._table_processing_mode = "strict"
    coil = heatpump.get_coil_by_address(40079)
    other_coil = heatpump.get_coil_by_address(40004)
    received = Mock()
    heatpump.subscribe(HeatPump.COIL_UPDATE_EVENT, received)

    _receive_logset(nibegw, [(40004, 123), (coil.address, 123), *high_word_slots])

    assert received.call_args_list == [
        call(CoilData(other_coil, 12.3)),
        call(CoilData(coil, 12.3)),
    ]


async def test_logset_adjacent_u32_registers(
    nibegw: NibeGW, heatpump: HeatPump, monkeypatch: pytest.MonkeyPatch
):
    coils = [
        Coil(address, f"u32-{address}", "U32", "u32") for address in (32473, 32474)
    ]
    for coil in coils:
        monkeypatch.setitem(heatpump._address_to_coil, str(coil.address), coil)
    received = Mock()
    heatpump.subscribe(HeatPump.COIL_UPDATE_EVENT, received)

    _receive_logset(nibegw, [(32473, 1), (32474, 1), (32474, 2), (32475, 2)])

    assert received.call_args_list == [
        call(CoilData(coils[0], 0x10001)),
        call(CoilData(coils[1], 0x20002)),
    ]


@pytest.mark.parametrize(("low_word", "expected"), [(0x1234, 4.66), (0xFFFF, None)])
async def test_read_colliding_coil_low_word(
    nibegw: NibeGW, colliding_coil: Coil, low_word: int, expected: float | None
):
    # The second word is the value of register 32474
    payload = (
        colliding_coil.address.to_bytes(2, "little")
        + low_word.to_bytes(2, "little")
        + b"\xfb\x00"
    )
    _enqueue_datagram(nibegw, _modbus_response(0x6A, payload).hex())

    assert await nibegw.read_coil(colliding_coil, timeout=0.1) == CoilData(
        colliding_coil, expected
    )


@pytest.mark.parametrize("word_swap", [False, None])
async def test_read_colliding_coil_requires_word_swap(
    nibegw: NibeGW, colliding_coil: Coil, word_swap: bool | None
):
    nibegw.coil_encoder.word_swap = word_swap
    payload = colliding_coil.address.to_bytes(2, "little") + b"\x34\x12\xfb\x00"
    _enqueue_datagram(nibegw, _modbus_response(0x6A, payload).hex())

    with pytest.raises(ReadException, match="word swap"):
        await nibegw.read_coil(colliding_coil, timeout=0.1)


async def test_read_coil_with_incomplete_broadcast(
    nibegw: NibeGW, heatpump: HeatPump
):
    coil = heatpump.get_coil_by_address(43416)
    _enqueue_datagram(
        nibegw,
        "5c00206850449c38004f9c8a00509c5f004e9c7c014d9ca301489c10014c9cfe00ada93c0080a8c80098a9ad0cffff0000ec9f52ffffff00000aad41a1ffff000012ad2399ffff0000889c870001a810014ea81e0002",
    )
    _enqueue_datagram(nibegw, "5c00206a0698a9ad0c0000dc")

    data = await nibegw.read_coil(coil)

    assert data.value == 3245


async def test_status(nibegw: NibeGW, heatpump: HeatPump):
    assert nibegw.status == ConnectionStatus.LISTENING

    connection_status_handler_mock = Mock()
    nibegw.subscribe(NibeGW.CONNECTION_STATUS_EVENT, connection_status_handler_mock)

    coil = heatpump.get_coil_by_address(43424)

    _enqueue_datagram(nibegw, "5c00206a06a0a9f5120000a2")

    await nibegw.read_coil(coil)

    assert nibegw.status == ConnectionStatus.CONNECTED
    connection_status_handler_mock.assert_called_once_with(
        status=ConnectionStatus.CONNECTED
    )

    connection_status_handler_mock.reset_mock()
    _enqueue_datagram(nibegw, "5c00206a06a0a9f5120000a2")
    await nibegw.read_coil(coil)
    connection_status_handler_mock.assert_not_called()


async def test_read_s32_coil(nibegw: NibeGW, heatpump: HeatPump, transport: Mock):
    coil = heatpump.get_coil_by_address(43424)

    _enqueue_datagram(nibegw, "5c00206a06a0a9f5120000a2")

    coil_data = await nibegw.read_coil(coil)
    assert coil_data.value == 4853

    transport.sendto.assert_called_once_with(
        binascii.unhexlify("c06902a0a9a2"), ("127.0.0.1", 9999)
    )


async def test_write_s32_coil(nibegw: NibeGW, heatpump: HeatPump, transport: Mock):
    coil = heatpump.get_coil_by_address(40940)
    coil_data = CoilData(coil, -10)

    _enqueue_datagram(nibegw, "5c00206c01014c")
    await nibegw.write_coil(coil_data)

    transport.sendto.assert_called_once_with(
        binascii.unhexlify("c06b06ec9f9cffffffbd"), ("127.0.0.1", 10000)
    )


@pytest.mark.parametrize("word_swap", [False, True, None])
async def test_write_s32_coil_ignores_word_swap(
    nibegw: NibeGW, heatpump: HeatPump, transport: Mock, word_swap: bool | None
):
    nibegw.coil_encoder.word_swap = word_swap
    coil = heatpump.get_coil_by_address(40940)

    _enqueue_datagram(nibegw, "5c00206c01014c")
    await nibegw.write_coil(CoilData(coil, -164.0))

    # Write captured from a VVM 320 with 48852 = 0
    transport.sendto.assert_called_once_with(
        binascii.unhexlify("c06b06ec9f98f9ffffbf"), ("127.0.0.1", 10000)
    )


async def test_read_coil_decode_failed(
    nibegw: NibeGW, heatpump: HeatPump, transport: Mock
):
    coil = heatpump.get_coil_by_address(43086)

    _enqueue_datagram(nibegw, "5c00206a064ea8f51200004d")

    start = time.time()
    data = await nibegw.read_coil(coil, timeout=0.1)
    assert data.value == "UNKNOWN (245)"

    with pytest.raises(NoMappingException):
        data.validate()

    assert 1 == transport.sendto.call_count
    duration = time.time() - start
    assert duration <= 0.1


async def test_read_coil_timeout(nibegw: NibeGW, heatpump: HeatPump, transport: Mock):
    coil = heatpump.get_coil_by_address(43086)

    start = time.time()
    with pytest.raises(ReadTimeoutException):
        await nibegw.read_coil(coil, timeout=0.1)
    duration = time.time() - start
    assert (
        0.3 <= duration <= 0.4
    ), "Timeout should be between 0.3 and 0.4 seconds. We do 3 retries"
    assert 3 == transport.sendto.call_count, "Should do 3 retries"
    transport.sendto.assert_called_with(b"\xc0i\x02N\xa8M", ("127.0.0.1", 9999))


async def test_write_coil(nibegw: NibeGW, heatpump: HeatPump, transport: Mock):
    coil = heatpump.get_coil_by_address(48132)
    coil_data = CoilData(coil, "One time increase")

    _enqueue_datagram(nibegw, "5c00206c01014c")
    await nibegw.write_coil(coil_data)

    transport.sendto.assert_called_once_with(
        binascii.unhexlify("c06b0604bc0400000011"), ("127.0.0.1", 10000)
    )


async def test_write_coil_failed(nibegw: NibeGW, heatpump: HeatPump, transport: Mock):
    coil = heatpump.get_coil_by_address(48132)
    coil_data = CoilData(coil, "One time increase")

    _enqueue_datagram(nibegw, "5c00206c01004d")
    with pytest.raises(WriteException):
        await nibegw.write_coil(coil_data)

    assert 1 == transport.sendto.call_count, "Should only send once, no retry"


async def test_read_product_info(nibegw: NibeGW):
    _enqueue_datagram(nibegw, "5c00206d0d0124e346313235352d313220529f")
    product = await nibegw.read_product_info()

    assert isinstance(product, ProductInfo)
    assert "F1255-12 R" == product.model


async def test_read_product_info_with_extras(nibegw: NibeGW):
    _enqueue_datagram(
        nibegw,
        "5c0019ee00f7"  # token accessory version
        "c0ee03ee0101c3"  # accessory version from accessory
        "06"  # ack from pump
        "5c41c9550101dd"  # 1-byte heatpump 0x55 msg
        "5c00206d0d0124e346313235352d313220529f",
    )
    product = await nibegw.read_product_info()

    assert isinstance(product, ProductInfo)
    assert "F1255-12 R" == product.model


@pytest.mark.parametrize(
    ("raw", "table_processing_mode", "calls"),
    [
        (
            "5c00206850449c38004f9c8a00509c5f004e9c7c014d9ca301489c10014c9cfe00ada93c0080a8c80098a9ad0cffff0000ec9f52ffffff00000aad41a1ffff000012ad2399ffff0000889c870001a810014ea81e0002",
            "permissive",
            [
                (40004, 5.6),
                (40008, 27.2),
                (40012, 25.4),
                (40013, 41.9),
                (40014, 38.0),
                (40015, 13.8),
                (40016, 9.5),
                (40072, 13.5),
                (43009, 27.2),
                (43086, "HEAT"),
                (43136, 20.0),
                (43437, 60),
            ],
        ),
        (
            "5c00206850449c38004f9c8a00509c5f004e9c7c014d9ca301489c10014c9cfe00ada93c0080a8c80098a9ad0cffff0000ec9f52ffffff00000aad41a1ffff000012ad2399ffff0000889c870001a810014ea81e0002",
            "strict",
            [],
        ),
        (
            "5c00206850c9af0000889c7100a9a90a00a3a91400aba90000939c0000949c0000919c3c00929c00008f9c0000909c00003ab95000ada94600a7a91400faa90200ffff0000ffff0000ffff0000ffff0000ffff0000f0",
            "strict",
            [
                (40072, 11.3),
                (40079, 0.0),
                (40081, 6.0),
                (40083, 0.0),
                (43427, "STOPPED"),
                (43431, "ON"),
                (43433, "OFF"),
                (43435, "OFF"),
                (43437, 70),
                (43514, 2),
                (45001, 0),
                (47418, 80),
            ],
        ),
        (
            "5c00206850c9af0000889c7100a9a90a00a3a91400aba90000939c0000949c0000919c3c00929c00008f9c0000909c0000 3ab97000 ada94600 a7a91400 faa90200 ffff0000 ffff0000 ffff0000 ffff0000 ffff0000 d0",
            "permissive",
            [
                (40072, 11.3),
                (40079, 0.0),
                (40081, 6.0),
                (40083, 0.0),
                (43427, "STOPPED"),
                (43431, "ON"),
                (43433, "OFF"),
                (43435, "OFF"),
                (43437, 70),
                (43514, 2),
                (45001, 0),
                # (47418, 80), # This coil will be ignored because of decoding error
            ],
        ),
        (
            "5c00206850c9af0000889c7100a9a90a00a3a91400aba90000939c0000949c0000919c3c00929c00008f9c0000909c0000 3ab97000 ada94600 a7a91400 faa90200 ffff0000 ffff0000 ffff0000 ffff0000 ffff0000 d0",
            "strict",
            [
                # All will be ignored because of single decoding error
            ],
        ),
        (
            "5c00206850 489ce400 4c9ce300 4e9ca101 889c4500 d5a1ae00 d6a1a300 fda718f8 c5a5ad98c6a50100 cda5d897cea50100 cfa51fb7d0a50600 98a96d23 99a90000 a0a9cf05 a1a90000 9ca9a01a 9da90000 449c4500 e5",
            "strict",
            [
                (40004, 6.9),
                (40008, 22.8),
                (40012, 22.7),
                (40014, 41.7),
                (40072, 6.9),
                (41429, 17.4),
                (41430, 16.3),
                (
                    42437,
                    10462.1,
                ),  # 32-bit register occupies two addresses (42437, 42438): c5a5 ad98 c6a5 0100
                (
                    42445,
                    10440.8,
                ),  # 32-bit register occupies two addresses (42445, 42446): cda5 d897 cea5 0100
                (
                    42447,
                    44009.5,
                ),  # 32-bit register occupies two addresses (42447, 42448): cfa5 1fb7 d0a5 0600
                (43005, -202.4),
                (43416, 9069),
                (43420, 6816),
                (43424, 1487),
            ],
        ),
    ],
)
async def test_read_multiple_with_u32(
    nibegw: NibeGW,
    heatpump: HeatPump,
    raw: str,
    table_processing_mode: str,
    calls: list[tuple[int, Any]],
):
    nibegw._table_processing_mode = table_processing_mode
    on_coil_update_mock = Mock()
    heatpump.subscribe("coil_update", on_coil_update_mock)
    nibegw.datagram_received(
        binascii.unhexlify(raw.replace(" ", "")),
        ("127.0.0.1", 12345),
    )

    def _call(address, value):
        return call(CoilData(heatpump.get_coil_by_address(address), value))

    # Values with 0000 will not be included in the call list
    assert on_coil_update_mock.mock_calls == [_call(*call) for call in calls]
