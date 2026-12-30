# -*- coding: utf-8 -*-
{
    "name": "Hotel PMS & Front Desk",
    "summary": "Rooms, bookings, check-in, guest folio and housekeeping",
    "description": """
Hotel PMS & Front Desk
======================
Rooms, bookings, check-in, guest folio and housekeeping. Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.

What this app sends: nothing, until an administrator allows it. It then sends Scidecs, once a day and after an update,
an install ID, the Odoo address, company names and country, Odoo and app versions, user counts, record counts for this app and an alert contact if you entered one.
Never guests, ID documents, bookings, rates or amounts. Scidecs may look up public information about your company to understand who uses its apps.
Privacy policy: www.scidecs.com/privacy
""",
    "version": "17.0.1.0.2",
    "category": "Services",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-hotel",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "mail", "product", "account"],
    "data": [
        "security/hotel_groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "data/hotel_data.xml",
        "report/hotel_reports.xml",
        "views/hotel_room_views.xml",
        "views/hotel_reservation_views.xml",
        "views/hotel_folio_views.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
        "data/hotel_cron_data.xml",
    ],
    "demo": ["demo/hotel_demo.xml"],
    "assets": {
        "web.assets_backend": [
            "scidecs_hotel/static/src/board/board.scss",
            "scidecs_hotel/static/src/board/board.js",
            "scidecs_hotel/static/src/board/board.xml",
        ],
    },
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}
