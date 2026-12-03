"""An offline settings preview with its own panel and sample data."""

from dataclasses import replace

from chat_settings import _valid_handle


def _preview_preferences(dialog):
    prefs = dialog.preferences()
    names = {}
    for platform, switch, field in (
        ('Twitch', dialog.twitch_box, 'twitch_channel'),
        ('TikTok', dialog.tiktok_box, 'tiktok_channel'),
    ):
        name = getattr(prefs, field)
        names[field] = name if _valid_handle(platform, name) else 'sample_lynx'
        names['show_' + platform.lower()] = switch.isChecked()
    return replace(prefs, **names)


def _sample_events(panel, prefs):
    platforms = [p for p, active in (('Twitch', prefs.show_twitch), ('TikTok', prefs.show_tiktok)) if active]
    if not platforms:
        return
    primary, secondary = platforms[0], platforms[-1]
    for platform in platforms:
        panel.set_status(platform, 'Connected')
        panel.set_viewers(platform, '12' if platform == 'Twitch' else '8')
    panel.add_message(primary, 'Nova', 'That last fight was so close! Which legend would you pick for the next match?')
    channel = prefs.tiktok_channel if secondary == 'TikTok' else prefs.twitch_channel
    panel.add_message(secondary, 'Ember', f'@{channel} great clutch!')

    samples = [
        ('TikTok', 'gift', 'Gift', 'Ember sent a rose ×3'),
        ('Twitch', 'gifted_sub', 'Gift subs', 'Nova gifted 3 community subs'),
        (primary, 'subscription', 'Subscription', 'Luna subscribed'),
        ('Twitch', 'bits', 'Bits', 'Nova cheered 100 Bits'),
        ('Streamlabs', 'tip', 'Tip', 'Ember tipped $5'),
        (secondary, 'follow', 'Follow', 'Luna followed'),
        ('TikTok', 'likes', 'Likes', '28 new likes'),
        ('TikTok', 'share', 'Share', 'Nova shared the LIVE'),
        ('Twitch', 'raid', 'Raid', 'Ember raided with 8 viewers'),
        (primary, 'other', 'Activity', 'Luna joined the community'),
    ]
    # Show examples of both pending and ordinary activity without filling the preview
    # with multiple similar rows. The real panel applies the user's filter and pin choices.
    shown = set()
    for platform, category, kind, summary in samples:
        if platform not in platforms and not (platform == 'Streamlabs' and prefs.show_streamlabs):
            continue
        is_pinned = category in prefs.pin_types
        if category in prefs.activity_types and is_pinned not in shown:
            panel.add_activity(platform, kind, summary)
            shown.add(is_pinned)


class OverlayPreview:
    def __init__(self, dialog, panel, panel_factory, protect):
        self.dialog = dialog
        self.panel = panel
        self.panel_factory = panel_factory
        self.protect = protect
        self.sample = None
        self.restore_live = False
        self.seed_key = None
        dialog.preview_requested.connect(self.toggle)
        dialog.appearance_changed.connect(self.refresh)
        dialog.finished.connect(self.close)
        panel.mode_changed.connect(self._set_sample_mode)

    def _set_sample_mode(self, active):
        if self.sample is not None and self.sample.match_mode != active:
            self.sample.toggle_match_mode()

    def toggle(self):
        if self.sample is not None:
            self.close()
            return
        self.restore_live = self.panel.isVisible()
        self._update(_preview_preferences(self.dialog))
        self.panel.hide()
        self.sample.show()
        self.dialog.preview_button.setText('Close sample preview')

    def refresh(self):
        if self.sample is not None:
            self._update(_preview_preferences(self.dialog))

    def _update(self, prefs):
        seed_key = (prefs.twitch_channel, prefs.tiktok_channel, prefs.show_twitch,
                    prefs.show_tiktok, prefs.show_streamlabs, prefs.activity_types, prefs.pin_types)
        if self.sample is not None and self.seed_key == seed_key:
            self.sample.apply_preferences(prefs)
            return
        old = self.sample
        sample = self.panel_factory(prefs, preview=True)
        self.protect(sample)
        sample.position_chosen.connect(self.dialog.set_preview_position)
        _sample_events(sample, prefs)
        self.sample = sample
        self._set_sample_mode(self.panel.match_mode)
        self.seed_key = seed_key
        if old is not None:
            old.hide()
            old.deleteLater()
            sample.show()

    def close(self, *_):
        if self.sample is None:
            return
        self.sample.hide()
        self.sample.deleteLater()
        self.sample = None
        self.seed_key = None
        self.dialog.preview_button.setText('Preview with sample chat')
        if self.restore_live:
            self.panel.show()
        self.restore_live = False
