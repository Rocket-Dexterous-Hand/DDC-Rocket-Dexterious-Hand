import math
import struct
from dataclasses import dataclass


CRC_EXTRA = {
    0: 50,
    1: 124,
    24: 24,
    26: 170,
    29: 115,
    30: 39,
    33: 104,
    36: 222,
    65: 118,
    74: 20,
    77: 143,
    111: 34,
    132: 85,
    147: 154,
    173: 83,
    193: 71,
    241: 90,
    245: 130,
    253: 83,
}

MESSAGE_NAMES = {
    0: "HEARTBEAT",
    1: "SYS_STATUS",
    24: "GPS_RAW_INT",
    26: "SCALED_IMU",
    29: "SCALED_PRESSURE",
    30: "ATTITUDE",
    33: "GLOBAL_POSITION_INT",
    36: "SERVO_OUTPUT_RAW",
    65: "RC_CHANNELS",
    74: "VFR_HUD",
    77: "COMMAND_ACK",
    111: "TIMESYNC",
    132: "DISTANCE_SENSOR",
    140: "ACTUATOR_CONTROL_TARGET",
    147: "BATTERY_STATUS",
    173: "RANGEFINDER",
    193: "EKF_STATUS_REPORT",
    230: "ESC_TELEMETRY",
    241: "VIBRATION",
    245: "EXTENDED_SYS_STATE",
    253: "STATUSTEXT",
    262: "ESC_INFO",
    291: "ESC_STATUS",
    340: "RPM",
    375: "ACTUATOR_OUTPUT_STATUS",
}


@dataclass(frozen=True)
class Frame:
    protocol: str
    system_id: int
    component_id: int
    message_id: int
    payload: bytes
    crc_verified: bool | None


@dataclass(frozen=True)
class TelemetryPacket:
    sequence: int
    timestamp_ns: int
    flags: int
    frame: Frame


def x25_crc(data):
    crc = 0xFFFF
    for byte in data:
        temporary = (byte ^ (crc & 0xFF)) & 0xFF
        temporary = (temporary ^ ((temporary << 4) & 0xFF)) & 0xFF
        crc = ((crc >> 8) ^ (temporary << 8) ^ (temporary << 3) ^ (temporary >> 4)) & 0xFFFF
    return crc


def make_frame(message_id, payload, sequence=0, system_id=1, component_id=1):
    header = bytes([len(payload), 0, 0, sequence, system_id, component_id])
    header += message_id.to_bytes(3, "little")
    checksum = x25_crc(header + payload + bytes([CRC_EXTRA[message_id]]))
    return b"\xfd" + header + payload + checksum.to_bytes(2, "little")


def next_frame(buffer):
    for start, marker in enumerate(buffer):
        if marker not in (0xFD, 0xFE):
            continue
        if marker == 0xFE:
            if len(buffer) - start < 8:
                return None
            length = buffer[start + 1]
            end = start + 8 + length
            if len(buffer) < end:
                return None
            message_id = buffer[start + 5]
            payload_start = start + 6
            checksum_start = start + 6 + length
            body = buffer[start + 1:payload_start + length]
            system_id = buffer[start + 3]
            component_id = buffer[start + 4]
            protocol = "MAVLink1"
        else:
            if len(buffer) - start < 12:
                return None
            length = buffer[start + 1]
            signature_length = 13 if buffer[start + 2] & 1 else 0
            end = start + 12 + length + signature_length
            if len(buffer) < end:
                return None
            message_id = int.from_bytes(buffer[start + 7:start + 10], "little")
            payload_start = start + 10
            checksum_start = start + 10 + length
            body = buffer[start + 1:payload_start + length]
            system_id = buffer[start + 5]
            component_id = buffer[start + 6]
            protocol = "MAVLink2"
        checksum = int.from_bytes(buffer[checksum_start:checksum_start + 2], "little")
        verified = None
        if message_id in CRC_EXTRA:
            verified = checksum == x25_crc(body + bytes([CRC_EXTRA[message_id]]))
        frame = Frame(protocol, system_id, component_id, message_id,
                      bytes(buffer[payload_start:payload_start + length]), verified)
        del buffer[:end]
        return frame
    if len(buffer) > 65536:
        del buffer[:-4096]
    return None


class MavlinkParser:
    def __init__(self):
        self.buffer = bytearray()
        self.bytes_received = 0
        self.crc_valid = 0
        self.crc_invalid = 0

    def feed(self, data):
        self.bytes_received += len(data)
        self.buffer.extend(data)
        frames = []
        while True:
            frame = next_frame(self.buffer)
            if frame is None:
                break
            if frame.crc_verified is False:
                self.crc_invalid += 1
                continue
            if frame.crc_verified:
                self.crc_valid += 1
            frames.append(frame)
        return frames


def decode_frame(frame):
    data = frame.payload
    message = frame.message_id
    result = {
        "message": MESSAGE_NAMES.get(message, f"UNKNOWN_{message}"),
        "source_system": frame.system_id,
        "source_component": frame.component_id,
        "protocol": frame.protocol,
        "crc_verified": frame.crc_verified,
    }
    if message == 0 and len(data) >= 9:
        result.update(custom_mode=int.from_bytes(data[0:4], "little"),
                      vehicle_type=data[4], autopilot=data[5], base_mode=data[6],
                      armed=bool(data[6] & 128), system_status=data[7])
    elif message == 1 and len(data) >= 18:
        result.update(load_percent=struct.unpack_from("<H", data, 12)[0] / 10,
                      battery_voltage_v=struct.unpack_from("<H", data, 14)[0] / 1000,
                      battery_current_a=struct.unpack_from("<h", data, 16)[0] / 100)
        if len(data) >= 19:
            result["battery_remaining_percent"] = struct.unpack_from("<b", data, 18)[0]
    elif message == 24 and len(data) >= 30:
        result.update(latitude_deg=struct.unpack_from("<i", data, 8)[0] / 1e7,
                      longitude_deg=struct.unpack_from("<i", data, 12)[0] / 1e7,
                      altitude_m=struct.unpack_from("<i", data, 16)[0] / 1000,
                      groundspeed_mps=struct.unpack_from("<H", data, 24)[0] / 100,
                      fix_type=data[28], satellites=data[29])
    elif message == 30 and len(data) >= 28:
        values = struct.unpack_from("<6f", data, 4)
        result.update(roll_deg=math.degrees(values[0]), pitch_deg=math.degrees(values[1]),
                      yaw_deg=math.degrees(values[2]),
                      roll_speed_dps=math.degrees(values[3]),
                      pitch_speed_dps=math.degrees(values[4]),
                      yaw_speed_dps=math.degrees(values[5]))
    elif message == 33 and len(data) >= 28:
        result.update(latitude_deg=struct.unpack_from("<i", data, 4)[0] / 1e7,
                      longitude_deg=struct.unpack_from("<i", data, 8)[0] / 1e7,
                      altitude_m=struct.unpack_from("<i", data, 12)[0] / 1000,
                      relative_altitude_m=struct.unpack_from("<i", data, 16)[0] / 1000,
                      vx_mps=struct.unpack_from("<h", data, 20)[0] / 100,
                      vy_mps=struct.unpack_from("<h", data, 22)[0] / 100,
                      vz_mps=struct.unpack_from("<h", data, 24)[0] / 100)
    elif message == 36 and len(data) >= 4:
        channel_count = min(16, (len(data) - 4) // 2)
        channels = list(struct.unpack_from("<" + "H" * channel_count, data, 4))
        channels.extend([None] * (16 - channel_count))
        port_offset = 4 + channel_count * 2
        result.update(port=data[port_offset] if port_offset < len(data) else 0,
                      servo_pwm_us=channels)
    elif message == 65 and len(data) >= 42:
        result.update(channel_count=data[40], channels=list(struct.unpack_from("<18H", data, 4)),
                      rssi=data[41])
    elif message == 74 and len(data) >= 16:
        airspeed, groundspeed, altitude, climb = struct.unpack_from("<4f", data)
        result.update(airspeed_mps=airspeed, groundspeed_mps=groundspeed,
                      altitude_m=altitude, climb_mps=climb)
        if len(data) >= 18:
            result["heading_deg"] = struct.unpack_from("<h", data, 16)[0]
        if len(data) >= 20:
            result["throttle_percent"] = struct.unpack_from("<H", data, 18)[0]
    elif message == 77 and len(data) >= 3:
        result.update(command=int.from_bytes(data[0:2], "little"), result=data[2])
    elif message == 132 and len(data) >= 14:
        result.update(min_distance_m=struct.unpack_from("<H", data, 4)[0] / 100,
                      max_distance_m=struct.unpack_from("<H", data, 6)[0] / 100,
                      current_distance_m=struct.unpack_from("<H", data, 8)[0] / 100,
                      sensor_type=data[10], sensor_id=data[11], orientation=data[12],
                      covariance=data[13])
        if len(data) >= 39:
            result["signal_quality"] = data[38]
    elif message == 147 and len(data) >= 36:
        result.update(battery_id=data[32],
                      voltages_mv=list(struct.unpack_from("<10H", data, 10)),
                      temperature_c=struct.unpack_from("<h", data, 8)[0] / 100,
                      current_a=struct.unpack_from("<h", data, 30)[0] / 100,
                      consumed_mah=struct.unpack_from("<i", data, 0)[0],
                      remaining_percent=struct.unpack_from("<b", data, 35)[0])
    elif message == 173 and len(data) >= 8:
        result.update(distance_m=struct.unpack_from("<f", data, 0)[0],
                      voltage_v=struct.unpack_from("<f", data, 4)[0])
    elif message == 193 and len(data) >= 22:
        result.update(velocity_variance=struct.unpack_from("<f", data, 0)[0],
                      position_horizontal_variance=struct.unpack_from("<f", data, 4)[0],
                      position_vertical_variance=struct.unpack_from("<f", data, 8)[0],
                      compass_variance=struct.unpack_from("<f", data, 12)[0],
                      terrain_altitude_variance=struct.unpack_from("<f", data, 16)[0],
                      flags=struct.unpack_from("<H", data, 20)[0])
    elif message == 241 and len(data) >= 20:
        result.update(vibration=struct.unpack_from("<3f", data, 8))
        if len(data) >= 32:
            result["clipping"] = struct.unpack_from("<3I", data, 20)
    elif message == 245 and len(data) >= 2:
        result.update(vtol_state=data[0], landed_state=data[1])
    elif message == 253:
        result.update(severity=data[0], text=data[1:].split(b"\x00", 1)[0].decode(errors="replace"))
    elif message in (140, 230, 262, 291, 340, 375):
        result.update(payload_length=len(data), payload_hex=data.hex())
    else:
        result["payload_hex"] = data.hex()
    return result


def encode_telemetry(frame, sequence, timestamp_ns, flags=0):
    header = struct.pack(">4sHHQqBBHHH", b"X5T1", 1, frame.message_id, sequence,
                         timestamp_ns, frame.system_id, frame.component_id,
                         len(frame.payload), flags, 0)
    return header + frame.payload


def decode_telemetry(data):
    if len(data) < 32:
        raise ValueError("telemetry packet is shorter than its header")
    magic, version, message_id, sequence, timestamp_ns, system_id, component_id, payload_len, flags, reserved = struct.unpack_from(">4sHHQqBBHHH", data)
    if magic != b"X5T1" or version != 1 or reserved != 0:
        raise ValueError("invalid telemetry header")
    if len(data) != 32 + payload_len:
        raise ValueError("invalid telemetry payload length")
    protocol = "MAVLink2" if flags & 1 else "MAVLink1"
    frame = Frame(protocol, system_id, component_id, message_id, data[32:], None)
    return TelemetryPacket(sequence, timestamp_ns, flags, frame)
