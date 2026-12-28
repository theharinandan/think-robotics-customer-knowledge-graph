"""Open the browser once SUTRA answers. Used by run.bat."""
import sys
import time
import urllib.request
import webbrowser

url = f"http://127.0.0.1:{sys.argv[1] if len(sys.argv) > 1 else 8000}"
for _ in range(120):
    try:
        urllib.request.urlopen(url + "/api/health", timeout=2).close()
    except OSError:
        time.sleep(0.5)
    else:
        webbrowser.open(url)
        break
