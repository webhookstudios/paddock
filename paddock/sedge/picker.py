"""The Sedge theme picker for GTK 4 / libadwaita apps written in Python.

Three lines in an app, after sedge.apply():

    from .sedge import picker
    store = picker.FileStore('io.github.webhookstudios.Grove')   # or picker.GSettingsStore(settings)
    picker.ThemeManager(store)                    # keeps the whole app in the chosen theme
    picker.add_to_menu(menu_button, store)        # theme, light/dark and accent at the top of the main menu

An app without a main menu can put picker.ThemePicker(store) in its settings instead.
FileStore keeps the choice in ~/.config/<app id>/theme.json, so no settings schema is needed.
GSettingsStore uses an app's own settings; its schema needs string keys 'theme' (default 'sedge'),
'scheme' (default 'system') and 'accent' (default '').

This file is copied in by sedge-design/sync.py. Change the kit there.
"""
import json
import math
import os

import gi

gi.require_version('Adw', '1')
gi.require_version('Gdk', '4.0')
gi.require_version('Gtk', '4.0')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from . import themes  # noqa: E402


class FileStore(GObject.Object):
    """The theme choice in a small JSON file in the user's config folder.

    The file is watched, so every running copy of the app (some apps run one per window)
    follows a change made in another."""
    __gsignals__ = {'changed': (GObject.SignalFlags.RUN_FIRST, None, (str,))}

    def __init__(self, app_id):
        super().__init__()
        self.path = os.path.join(GLib.get_user_config_dir(), app_id, 'theme.json')
        self.state = self._read()
        self._pending = 0
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)  # a missing folder can't be watched
            self._monitor = Gio.File.new_for_path(self.path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
            self._monitor.connect('changed', self._file_changed)
        except (GLib.Error, OSError):
            self._monitor = None  # No free file watchers: changes from other copies show after a restart.

    def _read(self):
        try:
            with open(self.path) as f:
                return themes.clean(json.load(f))
        except (OSError, ValueError):
            return dict(themes.DEFAULTS)

    def _file_changed(self, *_args):
        if not self._pending:  # one reload for a burst of events
            self._pending = GLib.timeout_add(150, self._reload)

    def _reload(self):
        self._pending = 0
        new = self._read()
        changed = [k for k in themes.DEFAULTS if new[k] != self.state[k]]
        self.state = new
        for key in changed:
            self.emit('changed', key)
        return False

    def get(self, key):
        return self.state[key]

    def set(self, key, value):
        if self.state.get(key) == value:
            return
        self.state = themes.clean({**self.state, key: value})
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + '.tmp'
            with open(tmp, 'w') as f:
                json.dump(self.state, f)
            os.replace(tmp, self.path)
        except OSError:
            pass  # The choice still applies until the app closes.
        self.emit('changed', key)


class GSettingsStore(GObject.Object):
    """The theme choice in an app's own GSettings (string keys theme, scheme and accent)."""
    __gsignals__ = {'changed': (GObject.SignalFlags.RUN_FIRST, None, (str,))}

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        settings.connect('changed', lambda _s, key: self.emit('changed', key) if key in themes.DEFAULTS else None)

    def get(self, key):
        return self.settings.get_string(key)

    def set(self, key, value):
        if self.get(key) != value:
            self.settings.set_string(key, value)


def state_of(store):
    return themes.clean({key: store.get(key) for key in themes.DEFAULTS})


PICKER_CSS = '''
.sedge-theme-picker .sedge-picker-label { margin: 2px 4px 0 4px; }
.sedge-swatch { padding: 2px; border-radius: 999px; min-width: 0; min-height: 0; background: none; box-shadow: none; }
.sedge-swatch:hover { box-shadow: 0 0 0 2px alpha(currentColor, 0.25); }
.sedge-swatch.selected { box-shadow: 0 0 0 2px var(--accent-bg-color); }
.sedge-scheme button { padding: 2px 10px; min-height: 28px; }
'''


class ThemeManager:
    """Keeps the app's colors, and light or dark, in step with the choice and the system."""

    def __init__(self, store):
        self.store = store
        self.style = Adw.StyleManager.get_default()
        display = Gdk.Display.get_default()
        static = Gtk.CssProvider()
        static.load_from_string(PICKER_CSS)
        Gtk.StyleContext.add_provider_for_display(display, static, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        # One step above the app's own stylesheet, so the theme's colors win everywhere.
        self.provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(display, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        store.connect('changed', lambda *_: self.refresh())
        self.style.connect('notify::dark', lambda *_: self.refresh())
        self.refresh()

    def refresh(self):
        state = state_of(self.store)
        forced = themes.forced_dark(state)
        scheme = (Adw.ColorScheme.DEFAULT if forced is None
                  else Adw.ColorScheme.FORCE_DARK if forced else Adw.ColorScheme.FORCE_LIGHT)
        if self.style.get_color_scheme() != scheme:
            self.style.set_color_scheme(scheme)  # notify::dark runs refresh again
        pal, _dark = themes.palette(state, self.style.get_dark())
        self.provider.load_from_string(themes.gtk4_css(pal))

    def palette(self):
        """The current colors, for anything an app draws itself."""
        return themes.palette(state_of(self.store), self.style.get_dark())[0]


def _rgb(color):
    return tuple(c / 255 for c in themes._rgb(color))


class _Swatch(Gtk.Button):
    SIZE = 28

    def __init__(self, tip, draw, on_click):
        super().__init__(tooltip_text=tip, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.add_css_class('sedge-swatch')
        self.area = Gtk.DrawingArea(content_width=self.SIZE, content_height=self.SIZE)
        self.area.set_draw_func(lambda _a, cr, w, h: draw(cr, w, h))
        self.set_child(self.area)
        self.connect('clicked', lambda *_: on_click())


def _half_circles(cr, w, h, a, b):
    """A circle in color a with its lower-left half in color b."""
    r = w / 2 - 1
    cr.arc(w / 2, h / 2, r, 0, 2 * math.pi)
    cr.set_source_rgb(*_rgb(a))
    cr.fill_preserve()
    cr.set_source_rgba(0.5, 0.5, 0.5, 0.45)
    cr.set_line_width(1)
    cr.stroke()
    cr.arc(w / 2, h / 2, r - 1, -math.pi / 4, 3 * math.pi / 4)
    cr.close_path()
    cr.set_source_rgb(*_rgb(b))
    cr.fill()


class ThemePicker(Gtk.Box):
    """Theme swatches, light/dark/system, and accent colors."""

    def __init__(self, store, show_scheme=True):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6, margin_bottom=4,
                         margin_start=6, margin_end=6)
        self.add_css_class('sedge-theme-picker')
        self.store = store
        self.append(self._label('Theme'))
        self.theme_btns = {}
        grid = self._grid()
        for tid, theme in themes.THEMES.items():
            b = _Swatch(theme['label'], lambda cr, w, h, tid=tid: _half_circles(cr, w, h, *themes.swatch(tid)),
                        lambda tid=tid: store.set('theme', tid))
            self.theme_btns[tid] = b
            grid.append(b)
        self.append(grid)

        self.scheme_btns = {}
        if show_scheme:
            self.scheme_box = Gtk.Box(halign=Gtk.Align.CENTER, margin_top=2)
            self.scheme_box.add_css_class('linked')
            self.scheme_box.add_css_class('sedge-scheme')
            first = None
            for key, label in themes.SCHEMES:
                b = Gtk.ToggleButton(label=label, group=first)
                first = first or b
                b.connect('toggled', lambda btn, key=key: btn.get_active() and store.set('scheme', key))
                self.scheme_btns[key] = b
                self.scheme_box.append(b)
            self.append(self.scheme_box)

        self.append(self._label('Accent color'))
        self.accent_btns = {}
        grid = self._grid()
        for color, name in themes.ACCENTS:
            b = _Swatch(name, lambda cr, w, h, c=color: self._draw_accent(cr, w, h, c),
                        lambda c=color: store.set('accent', c))
            self.accent_btns[color] = b
            grid.append(b)
        self.append(grid)
        handler = store.connect('changed', lambda *_: self._sync())
        self.connect('destroy', lambda *_: store.disconnect(handler))
        self._sync()

    @staticmethod
    def _label(text):
        lab = Gtk.Label(label=text, xalign=0)
        for cls in ('caption-heading', 'dim-label', 'sedge-picker-label'):
            lab.add_css_class(cls)
        return lab

    @staticmethod
    def _grid():
        return Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6, min_children_per_line=6,
                           column_spacing=4, row_spacing=4, homogeneous=True)

    def _draw_accent(self, cr, w, h, color):
        if color:
            r = w / 2 - 1
            cr.arc(w / 2, h / 2, r, 0, 2 * math.pi)
            cr.set_source_rgb(*_rgb(color))
            cr.fill()
        else:  # the theme's own accent: half accent, half window color
            win, accent = themes.swatch(self.store.get('theme'))
            _half_circles(cr, w, h, accent, win)

    def _sync(self):
        state = state_of(self.store)
        for tid, b in self.theme_btns.items():
            (b.add_css_class if tid == state['theme'] else b.remove_css_class)('selected')
        for color, b in self.accent_btns.items():
            (b.add_css_class if color == state['accent'] else b.remove_css_class)('selected')
            b.area.queue_draw()
        if self.scheme_btns:
            follows = themes.THEMES[state['theme']]['dark'] is None
            self.scheme_box.set_sensitive(follows)
            self.scheme_box.set_tooltip_text(
                None if follows else 'Pick the Sedge theme first. The other themes are always light or always dark.')
            for key, b in self.scheme_btns.items():
                if b.get_active() != (key == state['scheme']):
                    b.set_active(key == state['scheme'])


def add_to_menu(target, store, show_scheme=True):
    """Puts a ThemePicker at the top of a Gtk.MenuButton's (or Gtk.PopoverMenu's) menu."""
    popover = target.get_popover() if isinstance(target, Gtk.MenuButton) else target
    model = popover.get_menu_model()
    section = Gio.Menu()
    item = Gio.MenuItem()
    item.set_attribute_value('custom', GLib.Variant('s', 'sedge-theme'))
    section.append_item(item)
    model.prepend_section(None, section)
    picker = ThemePicker(store, show_scheme)
    popover.add_child(picker, 'sedge-theme')
    return picker
