import json
import socket

import config
import xmlrpc.client

# A call to an Odoo that is still starting can block forever and hang agent startup; fail instead.
# shortcut: process-wide socket timeout, use a custom xmlrpc Transport if something needs longer calls.
socket.setdefaulttimeout(60)

_c = json.loads(config.ODOO_CONN_FILE.read_text(encoding="utf-8"))

URL = config.ODOO_URL or _c["url"].replace("//localhost", "//127.0.0.1")
UID = xmlrpc.client.ServerProxy(f"{URL}/xmlrpc/2/common").authenticate(_c["db"], _c["login"], _c["key"], {})


def odoo(model, method, *args, **kw):
    proxy = xmlrpc.client.ServerProxy(f"{URL}/xmlrpc/2/object", allow_none=True)
    return proxy.execute_kw(_c["db"], UID, _c["key"], model, method, list(args), kw)


if __name__ == '__main__':
    print(URL, UID, odoo('crm.lead', 'search_count', []))