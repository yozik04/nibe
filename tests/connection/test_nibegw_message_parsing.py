import binascii
import unittest

from construct import ChecksumError, Container, Int16sl, Int32ul
import pytest

from nibe.connection.nibegw import Request, RequestData, Response, RmuData


class MessageResponseParsingTestCase(unittest.TestCase):
    def test_parse_read_response(self):
        data = self._parse_hexlified_raw_message("5c00206a060cb901000000f8")

        assert data.address == "MODBUS40"
        assert data.cmd == "MODBUS_READ_RESP"
        assert data.data.coil_address == 47372
        assert data.data.value == b"\x01\x00\x00\x00"

    def test_parse_token_response_16bit_address(self):
        data = self._parse_hexlified_raw_message("5c41c9f7007f06")
        assert data.address == "HEATPUMP_1"
        assert data.cmd == "HEATPUMP_REQ_F7"
        assert data.data == b""

    def test_parse_escaped_read_response(self):
        data = self._parse_hexlified_raw_message("5c00206a074f9c5c5c002c00b2")

        assert data.address == "MODBUS40"
        assert data.cmd == "MODBUS_READ_RESP"
        assert data.data.coil_address == 40015

        assert Int16sl.parse(data.data.value) / 10 == 9.2

    def test_parse_read_response_with_wrong_crc(self):
        with pytest.raises(ChecksumError):
            self._parse_hexlified_raw_message("5c00206a060cb901000000f9")

    def test_parse_multiple_read_request(self):
        data = self._parse_hexlified_raw_message(
            "5c00206850449c9600489c49014c9c21014d9cb4014e9c8d014f9c2401509c0d01619ce400fda700004ea80"
            + "a0080a80000ada90000afa9000004bc000067be0000a3b7fd0063bef6006d9cec006e9c0101eeac4600fb"
        )
        assert data.address == "MODBUS40"
        assert data.cmd == "MODBUS_DATA_MSG"
        assert isinstance(data.data, list)
        assert data.data == [
            dict(coil_address=40004, value=b"\x96\x00"),
            dict(coil_address=40008, value=b"I\x01"),
            dict(coil_address=40012, value=b"!\x01"),
            dict(coil_address=40013, value=b"\xb4\x01"),
            dict(coil_address=40014, value=b"\x8d\x01"),
            dict(coil_address=40015, value=b"$\x01"),
            dict(coil_address=40016, value=b"\r\x01"),
            dict(coil_address=40033, value=b"\xe4\x00"),
            dict(coil_address=43005, value=b"\x00\x00"),
            dict(coil_address=43086, value=b"\n\x00"),
            dict(coil_address=43136, value=b"\x00\x00"),
            dict(coil_address=43437, value=b"\x00\x00"),
            dict(coil_address=43439, value=b"\x00\x00"),
            dict(coil_address=48132, value=b"\x00\x00"),
            dict(coil_address=48743, value=b"\x00\x00"),
            dict(coil_address=47011, value=b"\xfd\x00"),
            dict(coil_address=48739, value=b"\xf6\x00"),
            dict(coil_address=40045, value=b"\xec\x00"),
            dict(coil_address=40046, value=b"\x01\x01"),
            dict(coil_address=44270, value=b"F\x00"),
        ]

    def test_parse_multiple_with_5c_checksum(self):
        data = self._parse_hexlified_raw_message(
            "5c00206850449c2d00489cf4014c9c56014d9cf8014e9cc4014f9c4b00509c2800619cef00fda700004ea80a0080a80000ada90000afa9000004bc000067be0000a3b7010063befd006d9cf8006e9cff00eeacc800c5"
        )
        assert data.address == "MODBUS40"
        assert data.cmd == "MODBUS_DATA_MSG"
        assert isinstance(data.data, list)

    def test_parse_multiple_escaped_value(self):
        data = self._parse_hexlified_raw_message(
            "5c00206851449c2c00489cf1014c9c59014d9cf8014e9cc4014f9c5c5c00509c2d00619cee00fda700004ea80a0080a80000ada90000afa9000004bc000067be0000a3b7010063befd006d9cf8006e9cff00eeacc80019"
        )
        assert data.address == "MODBUS40"
        assert data.cmd == "MODBUS_DATA_MSG"
        assert isinstance(data.data, list)

        assert data.data[4].value == b"\xc4\x01"
        assert data.data[5].coil_address == 40015
        assert data.data[5].value == b"\x5c\x00"
        assert data.data[6].coil_address == 40016

        assert data.data[19].coil_address == 44270
        assert data.data[19].value == b"\xc8\x00"

    def test_parse_multiple_heavily_escaped_value(self):
        data = self._parse_hexlified_raw_message(
            "5c0020685401a81f0100a86400fda7d003449c1e004f9ca000509c7800519c0301529c1b01879c14014e9cc601479c010115b9b0ff3ab94b00c9af0000489c0d014c9ce7004b9c0000ffff0000ffff00005c5c5c5c5c5c5c5c41"
        )
        assert data.address == "MODBUS40"
        assert data.cmd == "MODBUS_DATA_MSG"
        assert isinstance(data.data, list)

    def test_special_len(self):
        data = self._parse_hexlified_raw_message(
            "5c00206851449c2500489cfc004c9cf1004e9cc7014d9c0b024f9c2500509c3300519c0b01529c5c5c01569c3100c9af000001a80c01fda716fafaa9070098a91b1bffff0000a0a9ca02ffff00009ca99212ffff0000be"
        )
        assert data.address == "MODBUS40"
        assert data.cmd == "MODBUS_DATA_MSG"
        assert isinstance(data.data, list)

    def test_succesfull_write_response(self):
        data = self._parse_hexlified_raw_message("5c00206c01014c")

        assert data.data.result

    def test_failed_write_response(self):
        data = self._parse_hexlified_raw_message("5c00206c01004d")

        assert not data.data.result

    def test_parse_product_data(self):
        data = self._parse_hexlified_raw_message("5c00206d0b0124e346313135352d3136ec")
        assert data.data._unknown == b"\x01"
        assert data.data.model == "F1155-16"
        assert data.data.version == 9443

        data = self._parse_hexlified_raw_message(
            "5c00206d100724575465686f7761747469204169721a"
        )
        assert data.data._unknown == b"\x07"
        assert data.data.model == "Tehowatti Air"
        assert data.data.version == 9303

        data = self._parse_hexlified_raw_message(
            "5c00206d0d0124e346313235352d313220529f"
        )
        assert data.data._unknown == b"\x01"
        assert data.data.model == "F1255-12 R"
        assert data.data.version == 9443

    def test_parse_rmu_data(self):
        self.maxDiff = None

        data = self._parse_hexlified_raw_message(
            "5c001a62199b0029029ba00000e20000000000000239001f0003000001002e"
        )
        assert data.data == Container(
            alarm=0,
            bt1_outdoor_temperature=15.0,
            bt50_room_temp_sX=22.1,
            bt7_hw_top=54.8,
            clock_time_hour=0,
            clock_time_min=31,
            fan_mode=0,
            fan_time_hour=0,
            fan_time_min=0,
            flags=Container(
                unknown_8000=False,
                unknown_4000=False,
                unknown_2000=False,
                unknown_1000=False,
                unknown_0800=False,
                allow_cooling=False,
                allow_heating=True,
                allow_additive_heating=False,
                use_room_sensor_s4=False,
                use_room_sensor_s3=False,
                use_room_sensor_s2=True,
                use_room_sensor_s1=True,
                unknown_0008=True,
                unknown_0004=False,
                unknown_0002=False,
                hw_production=True,
            ),
            hw_time_hour=0,
            hw_time_min=0,
            operational_mode=0,
            setpoint_or_offset_s1=20.5,
            setpoint_or_offset_s2=21.0,
            setpoint_or_offset_s3=0.0,
            setpoint_or_offset_s4=0.0,
            temporary_lux=0,
            unknown4=b"\x03",
            unknown5=b"\x01\x00",
        )

        data = self._parse_hexlified_raw_message(
            "5c001962199b0028029ba00000e20000000000000239002100030000010012"
        )

        assert data.data == Container(
            alarm=0,
            bt1_outdoor_temperature=15.0,
            bt50_room_temp_sX=22.1,
            bt7_hw_top=54.7,
            clock_time_hour=0,
            clock_time_min=33,
            fan_mode=0,
            fan_time_hour=0,
            fan_time_min=0,
            flags=Container(
                unknown_8000=False,
                unknown_4000=False,
                unknown_2000=False,
                unknown_1000=False,
                unknown_0800=False,
                allow_cooling=False,
                allow_heating=True,
                allow_additive_heating=False,
                use_room_sensor_s4=False,
                use_room_sensor_s3=False,
                use_room_sensor_s2=True,
                use_room_sensor_s1=True,
                unknown_0008=True,
                unknown_0004=False,
                unknown_0002=False,
                hw_production=True,
            ),
            hw_time_hour=0,
            hw_time_min=0,
            operational_mode=0,
            setpoint_or_offset_s1=20.5,
            setpoint_or_offset_s2=21.0,
            setpoint_or_offset_s3=0.0,
            setpoint_or_offset_s4=0.0,
            temporary_lux=0,
            unknown4=b"\x03",
            unknown5=b"\x01\x00",
        )

    def test_parse_rmu_data_high_setpoints(self):
        data = self._parse_hexlified_raw_message(
            "5c001962199b002802ffcd0000e2000000000000023900210003000001001b"
        )
        assert data.data.setpoint_or_offset_s1 == 30.5
        assert data.data.setpoint_or_offset_s2 == 25.5

    def test_parse_strings(self):
        data = self._parse_hexlified_raw_message("5c0019b10901382776e4726d650057")
        self.assertEqual(data.cmd, "STRING_MSG")
        self.assertEqual(data.data.unknown, 1)
        self.assertEqual(data.data.id, 10040)
        self.assertEqual(data.data.string, "värme")

    def test_parse_aa5_msg_1(self):
        data = self._parse_hexlified_raw_message("5c00025502087a27")
        assert data.address == "ECS_S2"
        assert data.cmd == "AA5_RELAYS_MSG"
        assert data.data.relays.k4
        assert not data.data.relays.k3
        assert not data.data.relays.k2
        assert data.data.unknown == 0x7A

    def test_parse_aa5_msg_1_mixing_valve_open(self):
        data = self._parse_hexlified_raw_message("5c000255020c7a23")
        assert data.data.relays.k4
        assert data.data.relays.k3
        assert not data.data.relays.k2

    def test_parse_aa5_msg_1_mixing_valve_close(self):
        data = self._parse_hexlified_raw_message("5c000255020a7a25")
        assert data.data.relays.k4
        assert not data.data.relays.k3
        assert data.data.relays.k2

    def test_parse_aa5_msg_2(self):
        data = self._parse_hexlified_raw_message("5c0002a002000cac")
        assert data.address == "ECS_S2"
        assert data.cmd == "AA5_SHUNT_MSG"
        assert data.data.unknown == 0
        assert data.data.mixing_valve_position == 12

    def test_parse_aa5_msg_2_fully_open(self):
        data = self._parse_hexlified_raw_message("5c0002a0020064c4")
        assert data.data.mixing_valve_position == 100

    def test_parse_aa5_msg_2_escaped(self):
        data = self._parse_hexlified_raw_message("5c0002a003005c5ca1")
        assert data.data.mixing_valve_position == 0x5C

    def test_parse_mhi_opdata_running(self):
        data = self._parse_hexlified_raw_message(
            "5c41c98b148010840081108f0083109200871097001101e00ce0"
        )
        assert data.address == "HEATPUMP_1"
        assert data.cmd == "MHI_OPDATA_MSG"
        assert [item.code for item in data.data] == [
            "TWIN",
            "THI_L",
            "CST",
            "TWOUT",
            "COMPRESSOR",
        ]
        assert data.data[0].data.type == 0x10
        assert [item.data.raw for item in data.data[:4]] == [0x84, 0x8F, 0x92, 0x97]
        assert data.data[4].data.frequency.flags == 0
        assert data.data[4].data.frequency.value == 480
        assert data.data[4].data.status == 0x0C

    def test_parse_mhi_opdata_high_frequency(self):
        data = self._parse_hexlified_raw_message(
            "5c41c98b148010ac008110ae008310b9008710b7001103020c02"
        )
        assert data.data[4].data.frequency.value == 770

    def test_parse_mhi_opdata_stopped_escaped(self):
        data = self._parse_hexlified_raw_message(
            "5c41c98b158010790081105c5c0083105a0087107800110000045d"
        )
        assert data.data[1].code == "THI_L"
        assert data.data[1].data.raw == 0x5C
        assert data.data[4].data.frequency.value == 0
        assert data.data[4].data.status == 0x04

    def test_parse_aa5_msg_2_address_2b(self):
        data = self._parse_hexlified_raw_message("5c002ba0026400ed")
        assert data.address == 0x2B
        assert data.data.unknown == 100
        assert data.data.mixing_valve_position == 0

    def test_parse_aa5_msg_1_single_byte_heatpump(self):
        data = self._parse_hexlified_raw_message("5c41c9550101dd")
        assert data.address == "HEATPUMP_1"
        assert data.cmd == "AA5_RELAYS_MSG"
        assert data.data.relays.k1
        assert not data.data.relays.k2
        assert not data.data.relays.k3
        assert not data.data.relays.k4
        assert data.data.unknown is None

    def test_parse_aa5_msg_2_heatpump(self):
        data = self._parse_hexlified_raw_message("5c41c9a00200002a")
        assert data.address == "HEATPUMP_1"
        assert data.cmd == "AA5_SHUNT_MSG"
        assert data.data.mixing_valve_position == 0

    def test_parse_aa5_req_token(self):
        data = self._parse_hexlified_raw_message("5c0002900092")
        assert data.address == "ECS_S2"
        assert data.cmd == "AA5_INPUTS_REQ"
        assert data.data == b""

    @staticmethod
    def _parse_hexlified_raw_message(txt_raw):
        raw = binascii.unhexlify(txt_raw)
        data = Response.parse(raw)
        value = data.fields.value
        return value


class MessageRmuDataParsingTestCase(unittest.TestCase):
    def test_negative_outdoor(self):
        data = self.parse("faff12029b9b9bff1200000000000003791534000300000100")

        assert data == Container(
            alarm=0,
            bt1_outdoor_temperature=-0.1,
            bt50_room_temp_sX=1.3,
            bt7_hw_top=52.5,
            clock_time_hour=21,
            clock_time_min=52,
            fan_mode=0,
            fan_time_hour=0,
            fan_time_min=0,
            flags=Container(
                unknown_8000=False,
                unknown_4000=False,
                unknown_2000=False,
                unknown_1000=False,
                unknown_0800=False,
                allow_cooling=False,
                allow_heating=True,
                allow_additive_heating=True,
                use_room_sensor_s4=False,
                use_room_sensor_s3=True,
                use_room_sensor_s2=True,
                use_room_sensor_s1=True,
                unknown_0008=True,
                unknown_0004=False,
                unknown_0002=False,
                hw_production=True,
            ),
            hw_time_hour=0,
            hw_time_min=0,
            operational_mode=0,
            setpoint_or_offset_s1=20.5,
            setpoint_or_offset_s2=20.5,
            setpoint_or_offset_s3=20.5,
            setpoint_or_offset_s4=-1.0,
            temporary_lux=0,
            unknown4=b"\x03",
            unknown5=b"\x01\x00",
        )

    def test_zero_outdoor(self):
        data = self.parse("050012029b9b9bff1200000000000003791534000300000100")

        assert data == Container(
            alarm=0,
            bt1_outdoor_temperature=0.0,
            bt50_room_temp_sX=1.3,
            bt7_hw_top=52.5,
            clock_time_hour=21,
            clock_time_min=52,
            fan_mode=0,
            fan_time_hour=0,
            fan_time_min=0,
            flags=Container(
                unknown_8000=False,
                unknown_4000=False,
                unknown_2000=False,
                unknown_1000=False,
                unknown_0800=False,
                allow_cooling=False,
                allow_heating=True,
                allow_additive_heating=True,
                use_room_sensor_s4=False,
                use_room_sensor_s3=True,
                use_room_sensor_s2=True,
                use_room_sensor_s1=True,
                unknown_0008=True,
                unknown_0004=False,
                unknown_0002=False,
                hw_production=True,
            ),
            hw_time_hour=0,
            hw_time_min=0,
            operational_mode=0,
            setpoint_or_offset_s1=20.5,
            setpoint_or_offset_s2=20.5,
            setpoint_or_offset_s3=20.5,
            setpoint_or_offset_s4=-1.0,
            temporary_lux=0,
            unknown4=b"\x03",
            unknown5=b"\x01\x00",
        )

    def test_invalid_values(self):
        data = self.parse(
            "0500 0080 9b 9b 9b ff 0080 00 00 00 00 00 03 79 15 34 00 03 00 00 01 00"
        )

        assert data == Container(
            bt1_outdoor_temperature=0.0,
            bt7_hw_top=None,
            setpoint_or_offset_s1=20.5,
            setpoint_or_offset_s2=20.5,
            setpoint_or_offset_s3=20.5,
            setpoint_or_offset_s4=-1.0,
            bt50_room_temp_sX=None,
            temporary_lux=0,
            hw_time_hour=0,
            hw_time_min=0,
            fan_mode=0,
            operational_mode=0,
            flags=Container(
                unknown_8000=False,
                unknown_4000=False,
                unknown_2000=False,
                unknown_1000=False,
                unknown_0800=False,
                allow_cooling=False,
                allow_heating=True,
                allow_additive_heating=True,
                use_room_sensor_s4=False,
                use_room_sensor_s3=True,
                use_room_sensor_s2=True,
                use_room_sensor_s1=True,
                unknown_0008=True,
                unknown_0004=False,
                unknown_0002=False,
                hw_production=True,
            ),
            clock_time_hour=21,
            clock_time_min=52,
            alarm=0,
            unknown4=b"\x03",
            fan_time_hour=0,
            fan_time_min=0,
            unknown5=b"\x01\x00",
        )

    @staticmethod
    def parse(txt_raw):
        raw = binascii.unhexlify(txt_raw.replace(" ", ""))
        return RmuData.parse(raw)


class MessageRequestParsingTestCase(unittest.TestCase):
    @staticmethod
    def _parse_hexlified_raw_message(txt_raw):
        raw = binascii.unhexlify(txt_raw)
        data = Request.parse(raw)
        value = data.fields.value
        return value

    def test_build_read_request(self):
        raw = Request.build(
            dict(
                fields=dict(
                    value=dict(
                        cmd="MODBUS_READ_REQ",
                        data=dict(coil_address=12345),
                    )
                )
            )
        )

        assert binascii.hexlify(raw) == b"c069023930a2"

    def test_build_write_request(self):
        raw = Request.build(
            dict(
                fields=dict(
                    value=dict(
                        cmd="MODBUS_WRITE_REQ",
                        data=dict(coil_address=12345, value=Int32ul.build(987654)),
                    )
                )
            )
        )

        assert binascii.hexlify(raw) == b"c06b06393006120f00bf"

    def test_parse_write_request(self):
        hex = bytes([192, 107, 6, 115, 176, 1, 0, 0, 0, 111]).hex()
        self._parse_hexlified_raw_message(hex)

    def test_parse_version_request(self):
        hex = bytes([192, 238, 3, 238, 3, 1, 193]).hex()
        data = self._parse_hexlified_raw_message(hex)
        assert data.cmd == "ACCESSORY_VERSION_REQ"
        assert data.data.modbus.version == 1006
        assert data.data.modbus.unknown == 1

        hex = bytes([192, 238, 3, 238, 3, 1, 193]).hex()
        data = self._parse_hexlified_raw_message(hex)
        assert data.cmd == "ACCESSORY_VERSION_REQ"
        assert data.data.rmu.version == 259
        assert data.data.rmu.unknown == 238

    def test_parse_rmu_write_request(self):
        hex = bytes([192, 96, 2, 99, 2, 195]).hex()
        data = self._parse_hexlified_raw_message(hex)
        assert data.cmd == "RMU_WRITE_REQ"
        assert data.data.index == 99
        assert data.data.value == 2

        hex = bytes([192, 96, 3, 6, 217, 0, 124]).hex()
        data = self._parse_hexlified_raw_message(hex)
        assert data.cmd == "RMU_WRITE_REQ"
        assert data.data.index == "TEMPERATURE"
        assert data.data.value == 21.0

        hex = bytes([192, 96, 3, 9, 230, 0, 76]).hex()
        data = self._parse_hexlified_raw_message(hex)
        assert data.cmd == "RMU_WRITE_REQ"
        assert data.data.index == "SETPOINT_S1"
        assert data.data.value == 23.0

    def test_parse_rmu_write_request_setpoints(self):
        for raw, index, value in (
            ([192, 96, 3, 11, 210, 0, 122], "SETPOINT_S2", 21.0),
            ([192, 96, 3, 13, 225, 0, 79], "SETPOINT_S3", 22.5),
            ([192, 96, 3, 15, 44, 1, 129], "SETPOINT_S4", 30.0),
        ):
            data = self._parse_hexlified_raw_message(bytes(raw).hex())
            assert data.cmd == "RMU_WRITE_REQ"
            assert data.data.index == index
            assert data.data.value == value


class MessageHeatpumpReqParsingTestCase(unittest.TestCase):
    def test_packet_f1(self):
        data = self.parse(
            "c0f126 e300ee00eb00e300aa00ef00a6007900a50077009f00e7007800a300d70000000a004119370a 5f"
        )

        assert data == Container(
            cmd="HEATPUMP_REQ_F1",
            data=Container(
                unknown1=227,
                return_temp=23.8,
                condenser_out=23.5,
                hot_gas_temp=22.7,
                evaporator=17.0,
                suction=23.9,
                outdoor_temp=16.6,
                low_pressure_sensor=12.1,
                unknown2=165,
                high_pressure_sensor=11.9,
                unknown3=159,
                unknown4=231,
                unknown5=120,
                unknown6=163,
                unknown7=215,
                unknown8=0,
                unknown9=10,
                unknown10=6465,
                unknown11=2615,
            ),
        )

    def test_packet_f2(self):
        """Unknown fields real data"""
        data = self.parse(
            "c0f222 0000ffff0000000022017c0100000000000000009808551310000050000000000000 d8"
        )

        assert data == Container(
            cmd="HEATPUMP_REQ_F2",
            data=b'\x00\x00\xff\xff\x00\x00\x00\x00"\x01|\x01\x00\x00\x00\x00\x00\x00\x00\x00\x98\x08U\x13\x10\x00\x00P\x00\x00\x00\x00\x00\x00',
        )

    def test_packet_73(self):
        """Unknown fields real data"""
        data = self.parse("c07309 fc0400000026e72b0f a7")

        assert data == Container(
            cmd="HEATPUMP_REQ_73",
            data=b"\xfc\x04\x00\x00\x00&\xe7+\x0f",
        )

    def test_packet_ed(self):
        """Unknown fields but real data"""
        data = self.parse("c0ed18 7d310000b25a100011470000abe50f006a00000001000000 fd")

        assert data == Container(
            cmd="HEATPUMP_REQ_ED",
            data=b"}1\x00\x00\xb2Z\x10\x00\x11G\x00\x00\xab\xe5\x0f\x00j\x00\x00\x00\x01\x00\x00\x00",
        )

    def test_packet_b7(self):
        """Unknown fields real data"""
        data = self.parse("c0b7180 0000000000000000000000000000200d40000000000f100 48")

        assert data == Container(
            cmd="HEATPUMP_REQ_B7",
            data=b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xd4\x00\x00\x00\x00\x00\xf1\x00",
        )

    def test_packet_f7(self):
        """Unknown fields real data"""
        data = self.parse(
            "c0f7205 0003f00efff8d0000008800000000005a004100e7ff84000000850085000000 ea"
        )

        assert data == Container(
            cmd="HEATPUMP_REQ_F7",
            data=b"P\x00?\x00\xef\xff\x8d\x00\x00\x00\x88\x00\x00\x00\x00\x00Z\x00A\x00\xe7\xff\x84\x00\x00\x00\x85\x00\x85\x00\x00\x00",
        )

    def test_packet_fc(self):
        """Unknown fields real data"""
        data = self.parse("c0fc130 0000006ff0006ff0006ff0000ceff00ceff00 d6")

        assert data == Container(
            cmd="HEATPUMP_REQ_FC",
            data=b"\x00\x00\x00\x06\xff\x00\x06\xff\x00\x06\xff\x00\x00\xce\xff\x00\xce\xff\x00",
        )

    def test_packet_aa5_inputs_req(self):
        """Real reply from internal module at 0x2B (elupus/esphome-nibe#115)"""
        data = self.parse("c09010 ff03ff03b602ff03ff03ff03ff03ff03 08")
        assert data.cmd == "AA5_INPUTS_REQ"
        assert data.data.x2_23_24 == 1023
        assert data.data.x2_21_22 == 1023
        assert data.data.x2_19_20 == 694
        assert data.data.x2_17_18 == 1023
        assert data.data.x2_13_14 == 1023
        assert data.data.unknown_7 == 1023

    def test_packet_aa5_inputs_req_single_word(self):
        """DEH accepts a reply with only the first sensor"""
        data = self.parse("c09002 c802 98")
        assert data.cmd == "AA5_INPUTS_REQ"
        assert data.data.x2_23_24 == 712
        assert data.data.x2_21_22 is None
        assert data.data.unknown_7 is None

    @staticmethod
    def parse(txt_raw):
        raw = binascii.unhexlify(txt_raw.replace(" ", ""))
        return RequestData.parse(raw)


if __name__ == "__main__":
    unittest.main()
