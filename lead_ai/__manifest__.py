{
    "name": "Lead AI Assistant",          # display name in Apps
    "version": "1.2",
    "summary": "Chatbot phân tích lead và vẽ biểu đồ",
    "depends": ["crm"],
    "external_dependencies": {"python": ["requests"]},
    "data": ["security/ir.access.csv", "views/menu.xml"],
    "assets": {"web.assets_backend": ["lead_ai/static/src/**/*"]},
    "license": "LGPL-3",
    "installable": True,
}
