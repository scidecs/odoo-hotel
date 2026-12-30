# Hotel PMS & Front Desk

A room board, bookings, check-in and check-out, guest folio, Odoo invoice, housekeeping and end of day for a small or
medium independent hotel, guest house or serviced apartment. Free, LGPL-3, for Odoo 17, 18, 19 and 20, Community and
Enterprise. Published by [Scidecs](https://www.scidecs.com).

## What it does

| Area | What you get |
|---|---|
| Room board | Rooms by type against 7, 14 or 31 days, free rooms per night, cleaning status, one click to book |
| Bookings | One short screen for dates, room, guest and price; returning guests found by phone number; groups with one bill |
| No double booking | A unique index in the database on room and night, plus a check on rooms per type for bookings without a room number |
| Prices | Rate plans by season, weekday and room type, extra adult and child charges, agreed fixed prices |
| Stay | Check-in, room move (with or without a new price), longer or shorter stay, no-show, check-out, registration card |
| Folio | Room charge once per night, extras, deposits, payments, refunds, split by charge or percentage |
| Invoice | A normal posted Odoo invoice, compared with the folio before it is posted, payments matched to it |
| Housekeeping | Board by cleaning status, cleaner, notes; out-of-order periods that block booking |
| End of day | Posts the night's charges and stores the figures; safe to run again; can run by itself every morning |
| Reports | Arrivals, departures, in house, end-of-day sheet, occupancy, ADR and RevPAR with their formulas |

## Set up

1. Install the app. Make sure the company has a chart of accounts and a cash or bank journal.
2. Open **Hotel**, press **Set Up Rooms** and fill in one line per room type and floor.
3. **Configuration > Property Settings**: time zone, default rate plan, ID rules, automatic end of day.
4. **Configuration > Room Types**: pick your taxes. If a tax is not in the list, switch it on under
   *Invoicing > Configuration > Taxes* (Odoo 19 leaves the Indian ones off at first). If the tax depends on the nightly price, fill in **Room Tax Bands**.
5. **Configuration > Extras**: what guests can put on their folio.
6. Give staff a role on their user form: *Housekeeping*, *Front Desk* or *Hotel Manager*.

## Roles

- **Housekeeping** sees rooms and their cleaning status. No guests, prices or folios.
- **Front Desk** books, checks in and out, posts extras, takes payments and invoices folios. It needs no accounting
  role and sees only the invoices and payments that belong to folios.
- **Hotel Manager** also sets rooms and prices, gives discounts, corrects charged nights and reopens folios.

## Figures

- Rooms available = active rooms - rooms out of order
- Occupancy = rooms sold / rooms available
- ADR = room revenue / rooms sold
- RevPAR = room revenue / rooms available

Room revenue is the nightly price before tax. Extras are not in it, and a discount entered as a separate line on the
folio is not taken off. Past nights use the number of rooms that are active today.

## Taxes

The app contains no tax rates. You choose Odoo taxes on room types, extras and, if you need them, on tax bands by
nightly price. The folio uses Odoo's own invoice tax engine and the invoice takes the taxes from the folio as they are;
fiscal positions are not applied.

For India, Odoo's localisation sets the place of supply from the guest's address. The property setting *Place of Supply
Is the Hotel* puts the hotel's own state there instead. It is **off by default**: we could not read the text of the IGST
Act on an official site while building this version, so ask your accountant whether it applies to you.

## Guest ID numbers

Only the Front Desk and Hotel Manager roles can open an ID number; lists and the printed card show the last digits.
Set a number of days in Property Settings and older numbers are erased after the guest's last check-out. The default is
to keep them, because the legal period differs per country. The numbers are stored as normal text in your database.
Files that someone attaches to a guest are not covered by the erasing.

## Limits

- No channel manager, OTA or GDS link, door locks, payment gateway, police or immigration reporting, restaurant point of
  sale or online booking page.
- One company is one property, in the company's currency. Stays are per night; no hourly or day-use booking.
- A booking without a room number is held against its room type. When such bookings overlap in an awkward way, no single
  room may be free for the whole stay and someone has to move.
- A folio becomes one invoice. To bill two payers, split the folio first.
- Cancellation and no-show fees are added by hand as an extra.
- Don't install it next to another hotel app that uses the model names `hotel.room` or `hotel.reservation`.

## Development

The source tree is in Odoo 19 form. `python3 scripts/make_series.py <17|18|19|20> <dest>` writes the version for one Odoo series.

## Usage reporting and update alerts

The app sends nothing until an administrator allows it. After an install or upgrade from Apps, an administrator is asked once:
*Allow* or *No thanks*. Leaving the page counts as no. The answer can be changed in *Hotel > Updates & Alerts*.

If allowed, the app sends Scidecs a short report once a day and shows new versions and critical fixes on that screen. The report contains
an install ID, the Odoo address, company names and country, Odoo and app versions, user counts, record counts for this app and an alert contact if you entered one.
Never guests, ID documents, bookings, rates or amounts. Scidecs may look up public information about your company to understand who uses its apps.
Privacy policy: https://www.scidecs.com/privacy

Each administrator gets one to-do per new version, removed after the upgrade.
