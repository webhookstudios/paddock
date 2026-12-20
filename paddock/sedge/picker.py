"""The Sedge theme picker for GTK 4 / libadwaita apps written in Python.

Three lines in an app, after sedge.apply():

    from .sedge import picker
    store = picker.FileStore('io.github.webhookstudios.Grove')   # or picker.GSettingsStore(settings)
    picker.ThemeManager(store)                    # keeps the whole app in the chosen theme
    picker.add_to_menu(menu_button, store)        # a "Themes · Sedge" fold at the top of the main menu

For the theme shared by every Sedge app, wrap the app's own store:

    store = picker.SharedStore(APP_ID, 'Grove', picker.FileStore(APP_ID))

It follows ~/.config/webhookstudios/theme.json (open apps switch when it changes), adds the
"Apply to all apps" switch under the picker, the once-ever "Pick a look" popup and the short
"Using your Ember theme" note. With the switch off the app keeps its own look in its own store.

An app without a main menu can put picker.ThemePicker(store) in its settings instead.
FileStore keeps the choice in ~/.config/<app id>/theme.json, so no settings schema is needed.
GSettingsStore uses an app's own settings; its schema needs string keys 'theme' (default 'sedge'),
'scheme' (default 'system') and 'accent' (default '').

This file is copied in by sedge-design/sync.py. Change the kit there.
"""
import json
import math
import os
import subprocess
import time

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


SHARED_DIR = os.path.join(GLib.get_user_config_dir(), 'webhookstudios')


def _read_json(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path, data):
    """Writes a .tmp file and renames it over the real one, so a reader never sees half a file."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    except OSError:
        pass


def _theme_path():
    return os.path.join(SHARED_DIR, 'theme.json')


def _app_path(app_id):
    return os.path.join(SHARED_DIR, 'apps', app_id + '.json')


def load_shared():
    """The look every following app uses, or None if nobody has set one."""
    data = _read_json(_theme_path())
    return themes.clean(data) if data is not None else None


def save_shared(state, by):
    data = _read_json(_theme_path()) or {}
    data.pop('apply_to_all', None)  # an older format kept the per-app switch here
    data.update(version=1, by=by, **{k: state[k] for k in themes.DEFAULTS})
    _write_json(_theme_path(), data)


def load_follow(app_id):
    data = _read_json(_app_path(app_id))
    return data.get('follow') if data and isinstance(data.get('follow'), bool) else None


def save_follow(app_id, name, follow):
    data = _read_json(_app_path(app_id)) or {}
    data.update(name=name, follow=follow)
    _write_json(_app_path(app_id), data)


def list_apps():
    """[(app id, name, follows)] of every app that has joined the shared theme, by name."""
    out = []
    folder = os.path.join(SHARED_DIR, 'apps')
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for fn in names:
        if not fn.endswith('.json'):
            continue
        data = _read_json(os.path.join(folder, fn))
        if data is None:
            continue
        app_id = fn[:-5]
        out.append((app_id, data.get('name') or app_id.rsplit('.', 1)[-1], data.get('follow', True) is not False))
    return sorted(out, key=lambda a: a[1].lower())


def welcome_shown():
    return os.path.exists(os.path.join(SHARED_DIR, 'welcome.json'))


def mark_welcome(by):
    _write_json(os.path.join(SHARED_DIR, 'welcome.json'), {'shown_by': by, 'at': int(time.time())})


def register_grove(argv):
    """Grove calls this so other apps' "Manage in Grove" link can start it on its Appearance page."""
    _write_json(os.path.join(SHARED_DIR, 'grove.json'), {'exe': argv[0], 'args': list(argv[1:])})


def grove_command():
    data = _read_json(os.path.join(SHARED_DIR, 'grove.json'))
    if not data or not isinstance(data.get('exe'), str):
        return None
    exe = data['exe']
    if not (os.path.exists(exe) or GLib.find_program_in_path(exe)):
        return None
    return [exe] + [a for a in data.get('args', []) if isinstance(a, str)]


def open_grove():
    cmd = grove_command()
    if cmd:
        try:
            subprocess.Popen(cmd, start_new_session=True)
        except OSError:
            pass


class SharedStore(GObject.Object):
    """The theme shared by every Sedge app, with this app's own store underneath.

    With follow on (the default) get() and set() use webhookstudios/theme.json; with it off they
    use the app's own store, so the app keeps a look of its own."""
    __gsignals__ = {'changed': (GObject.SignalFlags.RUN_FIRST, None, (str,)),
                    'follow-changed': (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, app_id, name, own, existing_user=None):
        super().__init__()
        self.app_id, self.name, self.own = app_id, name, own
        own_state = state_of(own)
        if existing_user is None:
            path = getattr(own, 'path', None)
            existing_user = (path is not None and os.path.exists(path)) or own_state != themes.DEFAULTS
        self.greet = False   # show "Using your … theme" once: this app just joined an existing shared look
        self.welcome = False  # show the once-ever "Pick a look" popup
        follow = load_follow(app_id)
        if follow is None:
            shared = load_shared()
            if shared is None:  # the first app with the shared theme: its look becomes the shared one
                self.welcome = not existing_user and own_state == themes.DEFAULTS and not welcome_shown()
                save_shared(own_state, app_id)
                follow = True
            elif shared == own_state:
                follow = True
            elif not existing_user:  # a new app starts in the look the person already picked
                self.greet = shared != themes.DEFAULTS
                follow = True
            else:  # nobody's look changes on update
                follow = False
            save_follow(app_id, name, follow)
        self.follow = follow
        self.shared = load_shared() or dict(own_state)
        self.following = sum(1 for a in list_apps() if a[2])
        self.grove = grove_command() is not None
        self.open = False  # the menu's themes fold; closed at start
        own.connect('changed', lambda _s, key: None if self.follow else self.emit('changed', key))
        self._pending = 0
        self._stamp = self._stamps()
        try:
            os.makedirs(os.path.join(SHARED_DIR, 'apps'), exist_ok=True)
            d = Gio.File.new_for_path(SHARED_DIR)
            self._monitors = [d.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None),
                              d.get_child('apps').monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)]
            for m in self._monitors:
                m.connect('changed', self._file_changed)
        except (GLib.Error, OSError):
            # No free file watchers: look at the files' times every 2 seconds instead.
            self._monitors = []
            GLib.timeout_add_seconds(2, self._poll)

    def _stamps(self):
        out = []
        for p in (_theme_path(), os.path.join(SHARED_DIR, 'apps'), _app_path(self.app_id),
                  os.path.join(SHARED_DIR, 'grove.json')):
            try:
                out.append(os.stat(p).st_mtime_ns)
            except OSError:
                out.append(None)
        return out

    def _poll(self):
        stamp = self._stamps()
        if stamp != self._stamp:
            self._stamp = stamp
            self._reload()
        return True

    def _file_changed(self, *_args):
        if not self._pending:  # one reload for a burst of events
            self._pending = GLib.timeout_add(150, self._reload)

    def _reload(self):
        self._pending = 0
        before = state_of(self)
        follow = load_follow(self.app_id)
        if follow is not None and follow != self.follow:
            self.follow = follow
            self.emit('follow-changed')
        self.shared = load_shared() or self.shared
        self.following = sum(1 for a in list_apps() if a[2])
        self.grove = grove_command() is not None
        self.emit('follow-changed')  # the count line under the switch
        after = state_of(self)
        for key in themes.DEFAULTS:
            if before[key] != after[key]:
                self.emit('changed', key)
        return False

    def get(self, key):
        return self.shared[key] if self.follow else self.own.get(key)

    def set(self, key, value):
        if not self.follow:
            self.own.set(key, value)
            return
        if self.shared.get(key) == value:
            return
        self.shared = themes.clean({**self.shared, key: value})
        save_shared(self.shared, self.app_id)
        self.emit('changed', key)

    def set_follow(self, on):
        """Turning it on makes this app's look the shared one; off, the app keeps the current look."""
        if on == self.follow:
            return
        current = state_of(self)
        if on:
            self.shared = dict(current)
            save_shared(current, self.app_id)
        else:
            for key in themes.DEFAULTS:
                self.own.set(key, current[key])
        self.follow = on
        save_follow(self.app_id, self.name, on)
        self.following = sum(1 for a in list_apps() if a[2])
        self.emit('follow-changed')


def state_of(store):
    return themes.clean({key: store.get(key) for key in themes.DEFAULTS})


PICKER_CSS = '''
.sedge-theme-picker .sedge-picker-label { margin: 2px 4px 0 4px; }
.sedge-swatch { padding: 2px; border-radius: 999px; min-width: 0; min-height: 0; background: none; box-shadow: none; }
.sedge-swatch:hover { box-shadow: 0 0 0 2px alpha(currentColor, 0.25); }
.sedge-swatch.selected { box-shadow: 0 0 0 2px var(--accent-bg-color); }
.sedge-scheme button { padding: 2px 10px; min-height: 28px; }
.sedge-fold { padding: 4px 8px; }
.sedge-link { padding: 0 2px; min-height: 0; color: var(--accent-color); font-weight: bold; }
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
            # Only Sedge has both; for the others a line says which it is instead.
            self.fixed_label = Gtk.Label(xalign=0, margin_start=4, margin_top=2)
            for cls in ('caption', 'dim-label'):
                self.fixed_label.add_css_class(cls)
            self.append(self.fixed_label)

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
            fixed = themes.THEMES[state['theme']]['dark']
            self.scheme_box.set_visible(fixed is None)
            self.fixed_label.set_visible(fixed is not None)
            if fixed is not None:
                kind = 'dark' if fixed else 'light'
                self.fixed_label.set_label(f"{themes.THEMES[state['theme']]['label']} is a {kind} theme")
            for key, b in self.scheme_btns.items():
                if b.get_active() != (key == state['scheme']):
                    b.set_active(key == state['scheme'])


class FollowRow(Gtk.Box):
    """"Apply to all apps", under the picker: a switch, how many apps follow, and a link to Grove."""

    def __init__(self, store):
        super().__init__(spacing=10, margin_start=6, margin_end=6, margin_top=4, margin_bottom=4)
        self.store = store
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        text.append(Gtk.Label(label='Apply to all apps', xalign=0))
        line = Gtk.Box(spacing=4)
        self.count = Gtk.Label(xalign=0)
        for cls in ('caption', 'dim-label'):
            self.count.add_css_class(cls)
        self.dot = Gtk.Label(label='·')
        self.dot.add_css_class('dim-label')
        self.link = Gtk.Button(label='Manage in Grove')
        for cls in ('flat', 'caption', 'sedge-link'):
            self.link.add_css_class(cls)
        self.link.connect('clicked', lambda *_: open_grove())
        for w in (self.count, self.dot, self.link):
            line.append(w)
        text.append(line)
        self.append(text)
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text='Keep the same look in every Sedge app')
        self.switch.connect('notify::active', lambda sw, _p: store.set_follow(sw.get_active()))
        self.append(self.switch)
        handler = store.connect('follow-changed', lambda *_: self._sync())
        self.connect('destroy', lambda *_: store.disconnect(handler))
        self._sync()

    def _sync(self):
        s = self.store
        if self.switch.get_active() != s.follow:
            self.switch.set_active(s.follow)
        if not s.follow:
            self.count.set_label(f'Only {s.name} uses this look')
        elif s.following > 1:
            self.count.set_label(f'{s.following} apps follow')
        else:
            self.count.set_label('Apps you install later use it too')
        self.dot.set_visible(s.grove)
        self.link.set_visible(s.grove)


def picker_with_follow(store, show_scheme=True):
    """The picker, plus "Apply to all apps" when the store is a SharedStore."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    box.append(ThemePicker(store, show_scheme))
    if isinstance(store, SharedStore):
        box.append(Gtk.Separator(margin_top=4))
        box.append(FollowRow(store))
    return box


class ThemeFold(Gtk.Box):
    """A "Themes · Ember" header with a small swatch; the picker opens under it. Starts closed."""

    def __init__(self, store, show_scheme=True):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.store = store
        self.header = Gtk.Button()
        self.header.add_css_class('flat')
        self.header.add_css_class('sedge-fold')
        row = Gtk.Box(spacing=8)
        self.chev = Gtk.Image.new_from_icon_name('pan-end-symbolic')
        self.title = Gtk.Label(xalign=0, hexpand=True)
        self.dot = Gtk.DrawingArea(content_width=16, content_height=16, valign=Gtk.Align.CENTER)
        self.dot.set_draw_func(lambda _a, cr, w, h: _half_circles(cr, w, h, *themes.swatch(store.get('theme'))))
        for w in (self.chev, Gtk.Image.new_from_icon_name('applications-graphics-symbolic'), self.title, self.dot):
            row.append(w)
        self.header.set_child(row)
        self.header.connect('clicked', lambda *_: self.set_open(not self.revealer.get_reveal_child()))
        self.append(self.header)
        self.revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.revealer.set_child(picker_with_follow(store, show_scheme))
        self.append(self.revealer)
        handler = store.connect('changed', lambda *_: self._sync())
        self.connect('destroy', lambda *_: store.disconnect(handler))
        self.set_open(getattr(store, 'open', False))
        self._sync()

    def set_open(self, on):
        self.revealer.set_reveal_child(on)
        self.chev.set_from_icon_name('pan-down-symbolic' if on else 'pan-end-symbolic')
        if hasattr(self.store, 'open'):
            self.store.open = on  # stays as left while the app runs

    def _sync(self):
        self.title.set_label(f"Themes  ·  {themes.THEMES[self.store.get('theme')]['label']}")
        self.dot.queue_draw()


def show_dialog(parent, store, welcome=False):
    """The once-ever "Pick a look" popup (welcome) or a theme dialog."""
    dialog = Adw.Dialog(title='Pick a look' if welcome else 'Theme', content_width=340)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12, margin_bottom=18,
                  margin_start=18, margin_end=18)
    note = Gtk.Label(wrap=True, xalign=0, max_width_chars=40, label=(
        "It applies to every Sedge app, including ones you install later. You can change it in any app's menu."
        if welcome else "Change it here, or in any app's menu."))
    note.add_css_class('dim-label')
    box.append(note)
    box.append(ThemePicker(store) if welcome else picker_with_follow(store))
    done = Gtk.Button(label='Done', halign=Gtk.Align.END, margin_top=6)
    done.add_css_class('suggested-action')
    done.add_css_class('pill')
    done.connect('clicked', lambda *_: dialog.close())
    box.append(done)
    view = Adw.ToolbarView()
    view.add_top_bar(Adw.HeaderBar())
    view.set_content(box)
    dialog.set_child(view)
    dialog.present(parent)
    return dialog


def _greet(target, store, fold):
    """Once, when the menu button first shows: the popup or the "Using your … theme" note."""
    window = target.get_root()
    if store.welcome:
        store.welcome = False
        if not welcome_shown():
            mark_welcome(store.app_id)
            show_dialog(window, store, welcome=True)
        return
    if not store.greet:
        return
    store.greet = False
    content = window.get_content() if isinstance(window, Adw.ApplicationWindow) else None
    if content is None:
        return
    overlay = content if isinstance(content, Adw.ToastOverlay) else None
    if overlay is None:
        window.set_content(None)
        overlay = Adw.ToastOverlay(child=content)
        window.set_content(overlay)
    toast = Adw.Toast(title=f"Using your {themes.THEMES[store.get('theme')]['label']} theme", button_label='Change',
                      timeout=7)

    def change(*_):
        fold.set_open(True)
        if isinstance(target, Gtk.MenuButton):
            target.popup()
    toast.connect('button-clicked', change)
    overlay.add_toast(toast)


def add_to_menu(target, store, show_scheme=True):
    """Puts the themes fold at the top of a Gtk.MenuButton's (or Gtk.PopoverMenu's) menu."""
    popover = target.get_popover() if isinstance(target, Gtk.MenuButton) else target
    model = popover.get_menu_model()
    section = Gio.Menu()
    item = Gio.MenuItem()
    item.set_attribute_value('custom', GLib.Variant('s', 'sedge-theme'))
    section.append_item(item)
    model.prepend_section(None, section)
    fold = ThemeFold(store, show_scheme)
    popover.add_child(fold, 'sedge-theme')
    if isinstance(store, SharedStore) and isinstance(target, Gtk.Widget) and (store.welcome or store.greet):
        handler = [0]

        def mapped(*_):
            target.disconnect(handler[0])
            GLib.idle_add(lambda: _greet(target, store, fold) and False)
        handler[0] = target.connect('map', mapped)
    return fold
