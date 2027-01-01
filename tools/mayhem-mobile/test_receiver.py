import unittest
from unittest.mock import MagicMock, patch
from server import validate
from gps import fix, area


class TestReceiver(unittest.TestCase):
    @patch("urllib.request.urlopen")
    def test_coarse_area(self, urlopen):
        response = urlopen.return_value.__enter__.return_value
        response.read.return_value = (
            b'{"success":true,"latitude":10.234,"longitude":-12.765}'
        )
        self.assertEqual(area(), dict(lat=10.2, lon=-12.8))
        response.read.return_value = b'{"success":false}'
        self.assertIn("error", area())

    def test_invalid(self):
        for args in [
            [0, "AM", 0, 0, 40],
            [98100000, "WFM", 2, 0, 50],
            [1000000, "AM", 8, 2, 101],
            [True, "NFM", 8, 2, 10],
        ]:
            with self.assertRaises(ValueError):
                validate({"config": args})

    def test_valid(self):
        self.assertEqual(
            validate({"config": [98100000, "WFM", 16, 24, 38]}),
            ((98100000, "WFM", 16, 24), 38, 0),
        )

    @patch("gps.socket.create_connection")
    def test_gps(self, connection):
        stream = MagicMock()
        connection.return_value.__enter__.return_value = stream
        stream.recv.side_effect = [
            b'{"class":"TPV","mode":1}\n{"class":"TP',
            b'V","mode":3,"lat":41,"lon":-5}\n',
        ]
        self.assertEqual(fix(), dict(lat=41, lon=-5))

    @patch("gps.socket.create_connection", side_effect=ConnectionRefusedError)
    def test_missing_gps(self, connection):
        self.assertIn("error", fix())


if __name__ == "__main__":
    unittest.main()
