"""What boB's emails look like: his face on his screen, in the page's colors, with a plain text version beside it.

Mail apps are far behind browsers. So: tables, styles on every tag, no scripts, no web fonts, and his face as a picture
that travels with the message, because most of them leave out SVG and won't load pictures from elsewhere.
"""

from dataclasses import dataclass
from html import escape
from pathlib import Path

FACE = Path(__file__).with_name("face.png")  # 560 x 336, shown at half that. The same shapes as in login.html
_FONT = "font-family:ui-rounded,'SF Pro Rounded',Nunito,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;"
_MOOD, _BACK, _PANEL, _LINE, _INK, _DIM, _SCREEN = "#58c98b", "#0d1512", "#16211d", "#2a3a34", "#e9f2ed", "#93a89f", "#0a110e"


@dataclass(frozen=True)
class Letter:
    subject: str
    text: str
    html: str


def letter(name: str, subject: str, title: str, lines: list[str], *, code: str = "", rows: list[str] = (), small: str = "") -> Letter:
    """`code` gets a big box of its own, `rows` become a list, and `small` is the fine print. All of it plain text."""
    spaced = f"{code[:len(code) // 2]} {code[len(code) // 2:]}" if code.isdigit() else code
    text = "\n\n".join([title, *([spaced] if code else []), *lines, *(["\n".join(f"- {r}" for r in rows)] if rows else []),
                        *([small] if small else []), f"{name}\n"])
    cell = f'<tr><td align="center" style="{_FONT}padding:'
    parts = [f'{cell}26px 28px 0;font-size:22px;line-height:1.3;font-weight:700;color:{_INK};">{escape(title)}</td></tr>']
    if code:
        # Copying it gives the bare number: the gap is only for reading.
        parts.append(f'{cell}20px 28px 4px;"><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr><td align="center" bgcolor="{_SCREEN}" '
                     f'style="font-family:Consolas,Menlo,monospace;font-size:34px;line-height:1;font-weight:700;letter-spacing:8px;color:{_MOOD};background-color:{_SCREEN};'
                     f'border:2px solid {_MOOD};border-radius:16px;padding:18px 16px 18px 24px;white-space:nowrap;">{escape(code)}</td></tr></table></td></tr>')
    parts += [f'{cell}14px 28px 0;font-size:16px;line-height:1.5;color:{_INK};">{escape(line)}</td></tr>' for line in lines]
    parts += [f'<tr><td style="padding:10px 28px 0;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr><td bgcolor="#22302b" '
              f'style="{_FONT}font-size:16px;line-height:1.4;color:{_INK};background-color:#22302b;border-radius:14px;padding:11px 16px;">{escape(row)}</td></tr></table></td></tr>' for row in rows]
    if small:
        parts.append(f'{cell}18px 28px 0;font-size:13px;line-height:1.5;color:{_DIM};">{escape(small)}</td></tr>')
    peek = escape(" ".join([*([spaced] if code else []), *lines])[:140])  # what an inbox shows beside the subject
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark"><meta name="supported-color-schemes" content="dark"><title>{escape(subject)}</title></head>
<body style="margin:0;padding:0;background-color:{_BACK};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{peek}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{_BACK}" style="background-color:{_BACK};"><tr><td align="center" style="padding:28px 14px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{_PANEL}" style="max-width:440px;background-color:{_PANEL};border:1px solid {_LINE};border-radius:24px;">
<tr><td align="center" style="padding:28px 28px 0;"><img src="cid:face" width="280" height="168" alt="{escape(name)}" style="display:block;width:280px;max-width:100%;height:auto;border:0;color:{_MOOD};font-size:22px;"></td></tr>
{"".join(parts)}
<tr><td style="height:28px;line-height:28px;font-size:1px;">&nbsp;</td></tr>
</table>
<p style="{_FONT}margin:16px 0 0;font-size:12px;line-height:1.5;color:{_DIM};">Sent by {escape(name)}, from the desk.</p>
</td></tr></table></body></html>
"""
    return Letter(subject, text, html)


def test(name: str) -> Letter:
    return letter(name, f"A test from {name}", "Hi! It's me.", [f"If you can read this, {name} can send email."])


def sign_in(name: str, person: str, code: str, minutes: int) -> Letter:
    return letter(name, f"Your {name} sign-in code", f"Hi {person}, is that you?", ["Type this code to finish signing in."], code=code,
                  small=f"It works for {minutes} minutes. If this wasn't you, someone knows your password: change it in Settings, and don't give this code to anyone.")


def sign_up(name: str, code: str, minutes: int) -> Letter:
    """No name in here: a stranger could have typed anything, with anyone's address."""
    return letter(name, f"Your {name} code", "Nice to meet you!", [f"Type this code on the sign-up page to make your {name} account."], code=code,
                  small=f"It works for {minutes} minutes. If you didn't ask for this, you can ignore it: no account is made without the code.")


def confirm(name: str, person: str, code: str, minutes: int) -> Letter:
    return letter(name, f"Confirm your email for {name}", f"Nice to meet you, {person}!", ["Type this code in Settings, so I know this address is yours."], code=code,
                  small=f"It works for {minutes} minutes. If you didn't ask for this, you can ignore it.")


def forgot(name: str, person: str, code: str, minutes: int) -> Letter:
    return letter(name, f"Your {name} password", f"Forgot your password, {person}?", ["It happens. Type this code on the page where you asked for it, and pick a new one."], code=code,
                  small=f"It works for {minutes} minutes. If you didn't ask for this, you can ignore it: your password stays the same. Don't give this code to anyone.")


def changed(name: str, person: str, what: str) -> Letter:
    return letter(name, f"Your {name} {what} was changed", f"Your {what} was changed", [f"Hi {person}, this is just so you know."],
                  small="If this wasn't you, tell whoever runs this server right away.")
