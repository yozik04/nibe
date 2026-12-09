import asyncio
from typing import List, Union
from unittest.mock import AsyncMock, MagicMock, patch

from async_modbus import AsyncRTUClient, AsyncTCPClient
import pytest

from nibe.coil import Coil, CoilData
from nibe.connection.modbus import Modbus
from nibe.exceptions import (
    DecodeException,
    ReadException,
    ReadExceptionGroup,
    WriteException,
)
from nibe.heatpump import HeatPump, Model


@pytest.fixture(name="modbus_for_url", autouse=True)
def fixture_modbus_for_url():
    with patch("nibe.connection.modbus.modbus_for_url") as mock_modbus_for_url:
        mock_modbus_for_url.return_value = AsyncMock(AsyncTCPClient)
        yield mock_modbus_for_url


@pytest.fixture(name="modbus_client")
def fixture_modbus_client(modbus_for_url: MagicMock):
    yield modbus_for_url.return_value


@pytest.fixture(name="heatpump")
async def fixture_heatpump():
    heatpump = HeatPump(Model.S1255)
    heatpump.word_swap = True
    await heatpump.initialize()
    yield heatpump


@pytest.fixture(name="connection")
def fixture_connection(heatpump: HeatPump):
    yield Modbus(heatpump, "tcp://127.0.0.1", 0)


@pytest.fixture(name="heatpump_f_series")
async def fixture_heatpump_f_series():
    heatpump = HeatPump(Model.F1255)
    heatpump.word_swap = True
    await heatpump.initialize()
    yield heatpump


@pytest.fixture(name="connection_f_series")
def fixture_connection_f_series(heatpump_f_series: HeatPump):
    yield Modbus(heatpump_f_series, "tcp://127.0.0.1", 0)


async def test_read_colliding_coil_low_word(
    connection_f_series: Modbus, modbus_client: AsyncMock
):
    coil = Coil(
        40001,
        "test",
        "test",
        "u32",
        1000,
        low_word_sufficient=True,
        f_series_word_collision=True,
    )
    # The second word is the value of register 40002
    modbus_client.read_holding_registers.return_value = [1440, 251]

    assert await connection_f_series.read_coil(coil) == CoilData(coil, 1.44)


async def test_read_colliding_coil_requires_word_swap(
    connection_f_series: Modbus, modbus_client: AsyncMock
):
    coil = Coil(
        40001,
        "test",
        "test",
        "u32",
        low_word_sufficient=True,
        f_series_word_collision=True,
    )
    connection_f_series.coil_encoder.word_swap = False
    modbus_client.read_holding_registers.return_value = [0, 0]

    with pytest.raises(ReadException, match="word swap"):
        await connection_f_series.read_coil(coil)


async def test_read_colliding_coil_without_low_word_sufficient(
    connection_f_series: Modbus, modbus_client: AsyncMock
):
    coil = Coil(40001, "test", "test", "s32", f_series_word_collision=True)
    modbus_client.read_holding_registers.return_value = [0xFF9C, 0xFF9C]

    with pytest.raises(ReadException, match="low word only"):
        await connection_f_series.read_coil(coil)


async def test_read_reports_value_out_of_range(
    connection: Modbus, modbus_client: AsyncMock
):
    coil = Coil(40001, "test", "test", "u16", min=0, max=100)
    modbus_client.read_holding_registers.return_value = [101]

    with pytest.raises(ReadException) as error:
        await connection.read_coil(coil)

    assert isinstance(error.value.__cause__, DecodeException)
    assert "[101]" in str(error.value)
    assert "out of range" in str(error.value)


@pytest.mark.parametrize(
    ("size", "raw", "value"),
    [
        ("u32", [1, 0], 0x00000001),
        ("u32", [0, 32768], 0x80000000),
        ("u16", [1], 0x0001),
        ("u16", [32768], 0x8000),
        ("u8", [1], 0x01),
        ("u8", [128], 0x80),
    ],
)
async def test_read_holding_register_coil(
    connection: Modbus,
    modbus_client: AsyncMock,
    size: str,
    raw: List[int],
    value: Union[int, float, str],
):
    coil = Coil(40001, "test", "test", size, 1)
    modbus_client.read_holding_registers.return_value = raw
    coil_data = await connection.read_coil(coil)
    assert coil_data.value == value
    modbus_client.read_holding_registers.assert_called()


@pytest.mark.parametrize(
    ("size", "raw", "value"),
    [
        ("u32", [0, 1], 0x00000001),
        ("u32", [32768, 0], 0x80000000),
        ("u16", [1], 0x0001),
        ("u16", [32768], 0x8000),
        ("u8", [1], 0x01),
        ("u8", [128], 0x80),
    ],
)
async def test_write_holding_register(
    connection: Modbus,
    modbus_client: AsyncMock,
    size: str,
    raw: List[bytes],
    value: Union[int, float, str],
):
    """S series pumps expect the high word first when writing 32 bit registers over TCP."""
    coil = Coil(40002, "test", "test", size, 1, write=True)
    coil_data = CoilData(coil, value)
    await connection.write_coil(coil_data)
    modbus_client.write_registers.assert_called_with(
        slave_id=0, starting_address=1, values=raw
    )


@pytest.mark.parametrize(
    ("size", "raw", "value"),
    [
        ("u32", [1, 0], 0x00000001),
        ("u32", [0, 32768], 0x80000000),
        ("u16", [1], 0x0001),
        ("u8", [1], 0x01),
    ],
)
async def test_write_holding_register_f_series(
    connection_f_series: Modbus,
    modbus_client: AsyncMock,
    size: str,
    raw: List[bytes],
    value: Union[int, float, str],
):
    """F series pumps use the same word order for reading and writing."""
    coil = Coil(40002, "test", "test", size, 1, write=True)
    coil_data = CoilData(coil, value)
    await connection_f_series.write_coil(coil_data)
    modbus_client.write_registers.assert_called_with(
        slave_id=0, starting_address=1, values=raw
    )


@pytest.mark.parametrize(
    ("size", "raw", "value"),
    [
        ("u32", [1, 0], 0x00000001),
        ("u32", [0, 32768], 0x80000000),
        ("u16", [1], 0x0001),
        ("u8", [1], 0x01),
    ],
)
async def test_write_holding_register_serial(
    heatpump: HeatPump,
    modbus_for_url: MagicMock,
    size: str,
    raw: List[bytes],
    value: Union[int, float, str],
):
    """S series pumps over serial keep the word order used for reading."""
    client = AsyncMock(AsyncRTUClient)
    modbus_for_url.return_value = client
    connection = Modbus(heatpump, "serial:///dev/ttyS0", 0)

    coil = Coil(40002, "test", "test", size, 1, write=True)
    coil_data = CoilData(coil, value)
    await connection.write_coil(coil_data)
    client.write_registers.assert_called_with(
        slave_id=0, starting_address=1, values=raw
    )


@pytest.mark.parametrize(
    ("size", "raw", "value"),
    [
        ("u32", [1, 0], 0x00000001),
        ("u32", [0, 32768], 0x80000000),
        ("s32", [0xFFF6, 0xFFFF], -0xA),
        ("u16", [1], 0x0001),
        ("u16", [32768], 0x8000),
        ("s16", [0xFFF6], -0xA),
        ("u8", [1], 0x01),
        ("u8", [128], 0x80),
    ],
)
async def test_read_input_register_coil(
    connection: Modbus,
    modbus_client: AsyncMock,
    size: str,
    raw: List[bytes],
    value: Union[int, float, str],
):
    coil = Coil(30001, "test", "test", size, 1)
    modbus_client.read_input_registers.return_value = raw
    coil_data = await connection.read_coil(coil)
    assert coil_data.value == value
    modbus_client.read_input_registers.assert_called()


@pytest.mark.parametrize(
    ("size", "raw", "value"),
    [
        ("u8", [1], 0x01),
        ("u8", [0], 0x00),
    ],
)
async def test_read_discrete_input_coil(
    connection: Modbus,
    modbus_client: AsyncMock,
    size: str,
    raw: List[bytes],
    value: Union[int, float, str],
):
    coil = Coil(10001, "test", "test", size, 1)
    modbus_client.read_discrete_inputs.return_value = raw
    coil_data = await connection.read_coil(coil)
    assert coil_data.value == value
    modbus_client.read_discrete_inputs.assert_called()


@pytest.mark.parametrize(
    ("size", "raw", "value"),
    [
        ("u8", [1], 0x01),
        ("u8", [0], 0x00),
    ],
)
async def test_read_coil_coil(
    connection: Modbus,
    modbus_client: AsyncMock,
    size: str,
    raw: List[bytes],
    value: Union[int, float, str],
):
    coil = Coil(1, "test", "test", size, 1)
    modbus_client.read_coils.return_value = raw
    coil_data = await connection.read_coil(coil)
    assert coil_data.value == value
    modbus_client.read_coils.assert_called()


async def test_read_coil_out_of_range(
    connection: Modbus,
    modbus_client: AsyncMock,
):
    coil = Coil(1, "test", "test", "u8", 1, min=1, max=2)
    modbus_client.read_coils.return_value = bytes([0])
    with pytest.raises(ReadException):
        await connection.read_coil(coil)


async def test_read_coils_failed_read(
    connection: Modbus,
    modbus_client: AsyncMock,
):
    coil = Coil(1, "test", "test", "u8", 1, min=1, max=2)
    modbus_client.read_coils.side_effect = asyncio.IncompleteReadError(bytes([]), 9)
    with pytest.raises(ReadExceptionGroup):
        async for coil in connection.read_coils([coil]):
            pass


@pytest.mark.parametrize(
    ("size", "raw", "value"),
    [
        ("u8", [1], 0x01),
        ("u8", [0], 0x00),
        ("s8", [0xFFF6], -0xA),
        ("s16", [0xFFF6], -0xA),
        ("s32", [0xFFFF, 0xFFF6], -0xA),
    ],
)
async def test_write_coil_coil(
    connection: Modbus,
    modbus_client: AsyncMock,
    size: str,
    raw: List[bytes],
    value: Union[int, float, str],
):
    coil = Coil(2, "test", "test", size, 1, write=True)
    coil_data = CoilData(coil, value)
    await connection.write_coil(coil_data)
    modbus_client.write_coils.assert_called_with(
        slave_id=0, starting_address=1, values=raw
    )


async def test_write_coil_failed_read(
    connection: Modbus,
    modbus_client: AsyncMock,
):
    coil = Coil(1, "test", "test", "u8", 1, min=1, max=2, write=True)
    coil_data = CoilData(coil, 1)
    modbus_client.write_coils.side_effect = asyncio.IncompleteReadError(bytes([]), 9)
    with pytest.raises(WriteException):
        await connection.write_coil(coil_data)
