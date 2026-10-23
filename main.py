import deluge_client        # pyright: ignore[reportMissingTypeStubs]
from py1337x import Py1337x # pyright: ignore[reportMissingTypeStubs]

print(deluge_client.__path__)

# === Init libs ===
d_client = deluge_client.DelugeRPCClient('127.0.0.1', 58846, 'localclient', '66fc95f565b77b3cd797fe7dde223d29a9839aec')
tors = Py1337x()

for method in d_client.call('daemon.get_method_list'):
    print(method)

