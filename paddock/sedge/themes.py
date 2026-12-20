"""Sedge color themes: one list for every app, from sedge-design/themes.json.

Plain Python with no GTK, so GTK 4 apps (through picker.py) and GTK 3 apps can both use it.

A theme choice is three strings:
  theme   a key of THEMES ('sedge' by default)
  scheme  'system', 'light' or 'dark'. Only the Sedge theme follows it; the others are
          always light or always dark.
  accent  '' for the theme's own accent, or a '#rrggbb' color

This file is copied in by sedge-design/sync.py. Change the kit there.
"""
from .themes_data import ACCENTS, THEMES  # noqa: F401  (ACCENTS is for pickers)

DEFAULTS = {'theme': 'sedge', 'scheme': 'system', 'accent': ''}
SCHEMES = (('system', 'System'), ('light', 'Light'), ('dark', 'Dark'))


def _rgb(color):
    h = color.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return '#' + ''.join(f'{max(0, min(255, round(c))):02x}' for c in rgb)


def mix(a, b, t):
    """a moved t of the way toward b (both '#rrggbb')."""
    return _hex(tuple(x + (y - x) * t for x, y in zip(_rgb(a), _rgb(b))))


def luma(color):
    r, g, b = (c / 255 for c in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def clean(state):
    """A full, valid choice from whatever was stored."""
    s = dict(DEFAULTS)
    s.update({k: v for k, v in (state or {}).items() if k in DEFAULTS and isinstance(v, str)})
    if s['theme'] not in THEMES:
        s['theme'] = 'sedge'
    if s['scheme'] not in ('system', 'light', 'dark'):
        s['scheme'] = 'system'
    if s['accent'] and not (len(s['accent']) == 7 and s['accent'].startswith('#')):
        s['accent'] = ''
    return s


def forced_dark(state):
    """True or False when the choice fixes light or dark, None to follow the system."""
    s = clean(state)
    theme = THEMES[s['theme']]
    if theme['dark'] is None:
        return {'light': False, 'dark': True}.get(s['scheme'])
    return theme['dark']


def palette(state, system_dark=False):
    """The colors for a choice, accent applied, and whether they are dark."""
    s = clean(state)
    theme = THEMES[s['theme']]
    forced = forced_dark(s)
    dark = system_dark if forced is None else forced
    if theme['dark'] is None:
        pal = dict(theme['dark_colors' if dark else 'light_colors'])
    else:
        pal = dict(theme['colors'])
    if s['accent']:
        pal['accent_bg'] = s['accent']
        pal['accent'] = mix(s['accent'], '#ffffff', 0.45) if dark else mix(s['accent'], '#000000', 0.12)
        pal.pop('accent_fg', None)
    pal.setdefault('accent_fg', '#1a1206' if luma(pal['accent_bg']) > 0.55 else '#ffffff')
    pal['badge_bg'] = mix(pal['accent_bg'], pal['view_bg'], 0.72 if dark else 0.84)
    return pal, dark


def swatch(theme_id):
    """(window, accent) colors for a theme's swatch, light variant for the Sedge theme."""
    pal, _dark = palette({'theme': theme_id, 'scheme': 'light'})
    return pal['window_bg'], pal['accent_bg']


# libadwaita's CSS variables, and the Sedge kit's own, with the palette color each one takes.
LIBADWAITA = (
    ('accent-bg-color', 'accent_bg'), ('accent-fg-color', 'accent_fg'), ('accent-color', 'accent'),
    ('window-bg-color', 'window_bg'), ('window-fg-color', 'window_fg'),
    ('view-bg-color', 'view_bg'), ('view-fg-color', 'window_fg'),
    ('headerbar-bg-color', 'headerbar_bg'), ('headerbar-fg-color', 'window_fg'),
    ('headerbar-backdrop-color', 'window_bg'),
    ('sidebar-bg-color', 'sidebar_bg'), ('sidebar-fg-color', 'window_fg'), ('sidebar-backdrop-color', 'sidebar_bg'),
    ('secondary-sidebar-bg-color', 'sidebar_bg'), ('secondary-sidebar-fg-color', 'window_fg'),
    ('card-bg-color', 'card_bg'), ('card-fg-color', 'window_fg'),
    ('dialog-bg-color', 'dialog_bg'), ('dialog-fg-color', 'window_fg'),
    ('popover-bg-color', 'popover_bg'), ('popover-fg-color', 'window_fg'),
    ('thumbnail-bg-color', 'popover_bg'), ('thumbnail-fg-color', 'window_fg'),
    ('sedge-muted', 'muted'), ('sedge-line', 'line'), ('sedge-badge-bg', 'badge_bg'),
)


def gtk4_css(pal, selector=':root'):
    """The palette as CSS variables for GTK 4 and libadwaita.

    ':root' themes a whole app. An extension's preferences window passes 'window.sedge', since
    every extension's preferences share one process."""
    css = selector + ' {\n' + ''.join(f'  --{var}: {pal[key]};\n' for var, key in LIBADWAITA) + '}\n'
    if selector == ':root':  # older stylesheets that still use named colors
        css += ''.join(f'@define-color {var.replace("-", "_")} {pal[key]};\n'
                       for var, key in LIBADWAITA if not var.startswith('sedge-'))
    return css


def gtk3_css(pal):
    """The palette for a GTK 3 app's popovers, menus and dialogs (Leaf themes only those)."""
    bg, fg, line = pal['popover_bg'], pal['window_fg'], pal['line']
    return f'''
@define-color theme_selected_bg_color {pal['accent_bg']};
@define-color theme_selected_fg_color {pal['accent_fg']};
popover, popover.background, menu, .menu, .context-menu {{ background-color: {bg}; color: {fg}; }}
popover modelbutton, menu menuitem, .menu menuitem {{ color: {fg}; }}
popover modelbutton:hover, menu menuitem:hover {{ background-color: {mix(bg, fg, 0.08)}; }}
dialog, dialog .background, messagedialog, messagedialog .background {{ background-color: {pal['dialog_bg']}; color: {fg}; }}
dialog headerbar, messagedialog headerbar {{ background: {pal['headerbar_bg']}; color: {fg}; border-color: {line}; }}
dialog entry, dialog spinbutton {{ background-color: {pal['view_bg']}; color: {fg}; border-color: {line}; }}
dialog button.suggested-action, dialog button.default {{
  background-image: none; background-color: {pal['accent_bg']}; color: {pal['accent_fg']}; border-color: {pal['accent']}; }}
dialog button.suggested-action:hover, dialog button.default:hover {{
  background-image: none; background-color: {mix(pal['accent_bg'], '#000000', 0.12)}; }}
dialog entry:focus, dialog spinbutton:focus, dialog button:focus, popover button:focus, popover entry:focus {{ border-color: {pal['accent_bg']}; }}
dialog *:selected, dialog selection {{ background-color: {pal['accent_bg']}; color: {pal['accent_fg']}; }}
'''
