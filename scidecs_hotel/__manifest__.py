# -*- coding: utf-8 -*-
{
    "name": "Hotel PMS & Front Desk",
    "summary": "Rooms, bookings, check-in, guest folio and housekeeping",
    "description": """
Hotel PMS & Front Desk
======================
Rooms, bookings, check-in, guest folio and housekeeping. Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.
""",
    "version": "18.0.1.0.1",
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
