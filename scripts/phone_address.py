"""Show the address to type on a phone in the same Wi-Fi. Used by run-on-phone.bat. Sends nothing."""
import socket
import sys

port = sys.argv[1] if len(sys.argv) > 1 else "8000"
try:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))  # picks the network card; a UDP connect sends no data
        ip = s.getsockname()[0]
except OSError:
    ip = "127.0.0.1"
if ip.startswith("127."):
    print("  This computer is not on a network. Join a Wi-Fi or a phone hotspot and start again.")
else:
    print(f"  ON YOUR PHONE, open:   http://{ip}:{port}")
print()
