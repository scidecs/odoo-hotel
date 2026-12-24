# -*- coding: utf-8 -*-
"""Small shims so one code base installs on Odoo 18, 19 and 20."""
from odoo import models, release

ODOO_MAJOR = int(str(release.version_info[0]).split("~")[-1].split(".")[0])

# Odoo 19+ ignores ``_sql_constraints``; ``models.Constraint`` does not exist on
# Odoo 18. Both forms yield the same PostgreSQL constraint name.
HAS_CONSTRAINT = hasattr(models, "Constraint")

# ``type='json'`` is a deprecated alias of ``jsonrpc`` since Odoo 19.
JSON_ROUTE = "jsonrpc" if ODOO_MAJOR >= 19 else "json"


def sql_constraints(namespace, *specs):
    """Declare ``(key, definition, message)`` constraints in a model body."""
    if HAS_CONSTRAINT:
        for key, definition, message in specs:
            namespace["_%s" % key] = models.Constraint(definition, message)
    else:
        namespace["_sql_constraints"] = [tuple(spec) for spec in specs]


def has_field(env, model, field):
    return field in env[model]._fields


def document_tax_mode(company):
    """Odoo 20 decides per document whether prices include tax; 18 and 19 decide per tax (``None``)."""
    if ODOO_MAJOR >= 20:
        return company.account_price_include
    return None


def compute_taxes(taxes, price, currency, quantity=1.0, product=None, partner=None, mode=None):
    kwargs = {"document_tax_mode": mode} if ODOO_MAJOR >= 20 and mode else {}
    return taxes.compute_all(price, currency=currency, quantity=quantity, product=product, partner=partner, **kwargs)
