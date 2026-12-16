import json

import config
import xmlrpc.client

_c = json.loads(config.ODOO_CONN_FILE.read_text(encoding="utf-8"))

URL = _c["url"].replace("//localhost", "//127.0.0.1")
UID = xmlrpc.client.ServerProxy(f"{URL}/xmlrpc/2/common").authenticate(_c["db"], _c["login"], _c["key"], {})


def odoo(model, method, *args, **kw):
    proxy = xmlrpc.client.ServerProxy(f"{URL}/xmlrpc/2/object", allow_none=True)
    return proxy.execute_kw(_c["db"], UID, _c["key"], model, method, list(args), kw)


if __name__ == '__main__':
    print(URL, UID, odoo('crm.lead', 'search_count', []))