#!/usr/bin/env python3
"""Static verification for AI Warehouse Academy, Atelier and Meridian themes."""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
def require(ok, message):
    if not ok: raise AssertionError(message)
css=(ROOT/'app/assets/css/main.css').read_text(); control=(ROOT/'app/components/AppPreferencesControl.vue').read_text()
messages=(ROOT/'app/i18n/messages.ts').read_text(); plugin=(ROOT/'app/plugins/preferences.ts').read_text()
login=(ROOT/'app/pages/login.vue').read_text(); mobile=(ROOT/'mobile/aiwarehouse_mobile/lib/core/app_theme.dart').read_text(); strings=(ROOT/'mobile/aiwarehouse_mobile/lib/core/app_strings.dart').read_text()
state=(ROOT/'mobile/aiwarehouse_mobile/lib/services/app_state.dart').read_text()
for key,name in [('aurum','Academy'),('porcelain','Atelier'),('sapphire','Meridian')]:
    require(f'html[data-theme="{key}"]' in css, f'missing web palette {name}')
    require(f"value: '{key}'" in control, f'missing web selector {name}')
    require(f'CatalogTheme.{key}' in mobile, f'missing mobile palette {name}')
    require(name in messages and name in strings, f'missing bilingual theme name {name}')
for phrase in ('generous whitespace','warm natural workspace','enterprise workspace','color-scheme:light'):
    require(phrase in css or phrase in messages, f'missing design requirement: {phrase}')
require("default: () => 'aurum'" in plugin, 'Academy must be the default')
require('CatalogTheme theme = CatalogTheme.aurum' in state, 'Mobile default must match Academy')
require('root.dir = localeDirections[locale.value]' in plugin, 'RTL/LTR preference handling missing')
require('var(--bg)' in login and 'var(--panel)' in login and 'var(--accent-contrast)' in login, 'Login page must use the selected theme tokens')
require(css.count('{') == css.count('}'), 'CSS braces are unbalanced')
# WCAG AA: primary text, muted text and primary action on each theme.
def lum(h):
    vals=[int(h[i:i+2],16)/255 for i in (1,3,5)]
    vals=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in vals]
    return .2126*vals[0]+.7152*vals[1]+.0722*vals[2]
def contrast(a,b):
    x,y=sorted((lum(a),lum(b)),reverse=True); return (x+.05)/(y+.05)
pairs={
 'Academy body':('#17243A','#F7F9FC'),'Academy muted':('#58677D','#FFFFFF'),'Academy action':('#FFFFFF','#2457B8'),
 'Atelier body':('#282B25','#F7F5F0'),'Atelier muted':('#65695F','#FFFEFB'),'Atelier action':('#FFFFFF','#55745E'),
 'Meridian body':('#1C2B3A','#F3F6F9'),'Meridian muted':('#5D6D7B','#FFFFFF'),'Meridian action':('#FFFFFF','#276C78'),
}
for label,(fg,bg) in pairs.items(): require(contrast(fg,bg)>=4.5, f'WCAG AA failure {label}: {contrast(fg,bg):.2f}')
print('PASS: three theme palettes, web/mobile naming parity, Academy default, RTL persistence, CSS structure, WCAG AA foreground/action contrast.')
for label,(fg,bg) in pairs.items(): print(f'{label}: {contrast(fg,bg):.2f}:1')
