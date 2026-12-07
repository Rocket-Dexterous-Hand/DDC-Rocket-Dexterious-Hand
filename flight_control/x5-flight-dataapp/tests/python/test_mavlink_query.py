import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "scripts"))

import mavlink_query as query


class FakeConnection:
    def __init__(self, response):
        self.response = response
        self.sent = False

    def write(self, data):
        self.sent = True
        self.command = data

    def read(self, _size):
        if self.response is None:
            return b""
        response, self.response = self.response, None
        return response


class QueryTests(unittest.TestCase):
    def test_version_request_and_response(self):
        payload = struct.pack("<QIIII8s8s8sHHQ", 1, 0x04030201, 0, 0, 42,
                              b"\0" * 8, b"\0" * 8, b"\0" * 8, 1, 2, 123)
        response = query.make_frame(148, payload, 0, 178)
        connection = FakeConnection(response)
        result = query.query_version(connection)
        self.assertTrue(connection.sent)
        self.assertEqual(result["flight_sw_version_raw"], 0x04030201)
        self.assertEqual(result["board_version"], 42)
        self.assertEqual(result["uid"], "0x000000000000007b")

    def test_serial_parameter_response(self):
        name = b"SERIAL5_PROTOCOL".ljust(16, b"\0")
        payload = struct.pack("<fHH16sB", 2.0, 1, 0, name, 9)
        response = query.make_frame(22, payload, 0, 220)
        connection = FakeConnection(response)
        result = query.query_serial_parameters(connection, 1.0)
        self.assertEqual(result["parameters_received"], 1)
        self.assertEqual(result["serial_parameters"]["SERIAL5_PROTOCOL"], 2.0)


if __name__ == "__main__":
    unittest.main()
