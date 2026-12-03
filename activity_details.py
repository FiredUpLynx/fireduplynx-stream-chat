"""Display text and source-provided fields for a private activity event."""


class ActivityText(str):
    def __new__(cls, text, actor='', quantity=1, detail='', *, event_id='', occurred_at=None,
                gift_report='', gift_group=''):
        value = super().__new__(cls, text)
        value.actor = str(actor)
        value.detail = str(detail)
        value.event_id = str(event_id) if event_id else ''
        value.occurred_at = occurred_at
        value.gift_report = gift_report
        value.gift_group = gift_group
        try:
            number = int(quantity)
            value.quantity = number if 0 < number <= 2**31 - 1 else None
        except (ValueError, TypeError, OverflowError):
            value.quantity = None
        return value
