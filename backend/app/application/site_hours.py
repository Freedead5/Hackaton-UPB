def hours_for_date(store, site_code, local_date):
    site = store.one("""
        SELECT opening_time,closing_time,sunday_opening_time,sunday_closing_time,
               holiday_opening_time,holiday_closing_time
        FROM warehouses WHERE code=%s
    """, (site_code,))
    holiday = store.one(
        "SELECT label FROM warehouse_holidays WHERE site_code=%s AND holiday=%s",
        (site_code, local_date),
    )
    if holiday:
        return site["holiday_opening_time"], site["holiday_closing_time"]
    if local_date.weekday() == 6:
        return site["sunday_opening_time"], site["sunday_closing_time"]
    return site["opening_time"], site["closing_time"]


def is_open_at(store, site_code, local_datetime):
    opening, closing = hours_for_date(store, site_code, local_datetime.date())
    local_time = local_datetime.time().replace(tzinfo=None)
    return opening <= local_time < closing
