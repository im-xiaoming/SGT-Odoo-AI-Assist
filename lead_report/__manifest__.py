{
    "name": "Lead Reports",
    "version": "1.5",
    "summary": "Weekly, monthly and yearly CRM lead reports sent as Odoo notifications",
    "depends": ["crm", "mail"],
    "data": ["security/ir.access.csv", "views/lead_report_views.xml", "data/ir_cron.xml"],
    "license": "LGPL-3",
}
