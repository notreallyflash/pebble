"""Builds the case-study SVGs. Standard library only. Usage: assets.py <output dir>"""
import sys
from html import escape
from pathlib import Path

OUT = Path(sys.argv[1])
INK, SEC, BRAND, LINE, SUBTLE = "#1e1e1e", "#5c6070", "#37347a", "#c9caeb", "#eef0ff"
WARN, WARN_BG, GRID, MUTED = "#8a4b08", "#fff4e5", "#e5e7eb", "#858a97"
FONT = "font-family=\"'Segoe UI', Roboto, Helvetica, Arial, sans-serif\""


def text(x, y, s, size=13, fill=INK, weight=400, anchor="start", halo=False):
    h = ' stroke="#ffffff" stroke-width="5" stroke-linejoin="round" paint-order="stroke"' if halo else ""
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}" '
            f'text-anchor="{anchor}"{h}>{escape(s)}</text>')


def lines(x, y, rows, size=12, fill=SEC, weight=400, anchor="start", gap=16):
    return "".join(text(x, y + i * gap, r, size, fill, weight, anchor) for i, r in enumerate(rows))


def box(x, y, w, h, fill="#ffffff", stroke=LINE, dash=False, r=10):
    d = ' stroke-dasharray="5 4"' if dash else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"{d}/>'


def arrow(x1, y1, x2, y2, color=BRAND, dash=False):
    d = ' stroke-dasharray="5 4"' if dash else ""
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1.5"{d} '
            f'marker-end="url(#a{"w" if color == WARN else "m" if color == MUTED else "b"})"/>')


def svg(name, w, h, title, desc, body):
    defs = "".join(
        f'<marker id="a{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        f'orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{c}"/></marker>'
        for k, c in (("b", BRAND), ("w", WARN), ("m", MUTED)))
    doc = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
           f'role="img" aria-labelledby="t d" {FONT}><title id="t">{escape(title)}</title>'
           f'<desc id="d">{escape(desc)}</desc><defs>{defs}</defs>'
           f'<rect width="{w}" height="{h}" fill="#ffffff"/>{body}</svg>\n')
    (OUT / name).write_text(doc, encoding="utf-8", newline="\n")
    print(name, len(doc))


def bars(name, title, question, basis, rows, maximum):
    w, left, right, top, step = 760, 24, 60, 96, 40
    plot = w - left - right
    h = top + step * len(rows) + 44
    b = [text(left, 30, title, 17, INK, 600), text(left, 52, question, 12.5, SEC),
         text(left, 71, basis, 12.5, SEC)]
    for i, (label, n) in enumerate(rows):
        y = top + i * step
        b.append(text(left, y + 4, label, 13, INK))
        b.append(f'<rect x="{left}" y="{y + 12}" width="{plot}" height="10" rx="4" fill="{GRID}" opacity="0.55"/>')
        if n:
            b.append(f'<rect x="{left}" y="{y + 12}" width="{plot * n / maximum:.1f}" height="10" rx="4" fill="{BRAND}"/>')
        b.append(text(w - right + 12, y + 22, str(n), 14, INK, 600))
    b.append(text(left, h - 16, "Source: Pebble research findings, Round 1 (questionnaire, 2026-11-30). "
                  "Exploratory; not statistically representative.", 11, MUTED))
    desc = f"{question} {basis} " + "; ".join(f"{l}: {n}" for l, n in rows) + "."
    svg(name, w, h, title, desc, "".join(b))


bars("research-barriers.svg", "Time and forgetting are the main barriers",
     "Barriers to continuing with a tracking method or app.",
     "Count of 10 respondents. Multi-select, so counts add up to more than 10. Full bar = all 10.",
     [("Recording transactions takes too much time", 5), ("I forget to enter transactions", 5),
      ("I haven't tried tracking my finances yet", 4), ("I do not get enough useful information from it", 1),
      ("Concerns about privacy or security", 1), ("I prefer not to use a finance-tracking tool", 1),
      ("The app or method feels complicated", 0), ("It does not support the features I need", 0),
      ("It costs too much", 0), ("I do not trust the accuracy of the information", 0)], 10)
bars("research-tracking-methods.svg", "Tracking is informal: memory and bank history lead",
     "Methods used to track income or spending in the past 30 days.",
     "Count of 10 respondents. Multi-select, so counts add up to more than 10. Full bar = all 10.",
     [("Mostly from memory", 5), ("Banking apps or account statements", 4),
      ("Payment or digital wallet transaction history", 4), ("Spreadsheet", 3),
      ("Notes app, diary or written notes", 3), ("Budgeting or expense-tracking app", 2),
      ("Messages or shared notes with others", 0), ("Did not track", 0)], 10)
bars("research-concept-fit.svg", "Reaction to separate personal and shared spaces was mixed",
     "Concept fit: personal finances kept private, with selected expenses in a separate shared space.",
     "Count of 10 respondents. Single choice; counts add up to 10. No couples or households in the sample.",
     [("It fits very well", 3), ("It could be useful, but only in some situations", 3),
      ("I would be concerned about privacy or who can see shared information", 2),
      ("I am not sure", 1), ("I would prefer one combined space for all finances", 1)], 10)
bars("research-shared-settling.svg", "Shared costs are settled without keeping a record",
     "How shared expenses were tracked or settled.",
     "Count of the 7 respondents who shared expenses. Multi-select. Full bar = all 7.",
     [("Transferred money or settled up when needed, without keeping a record", 6),
      ("Messaging apps or chat conversations", 2), ("Spreadsheet, notes or written list", 1),
      ("One person kept track for everyone", 1), ("Expense-splitting app", 0)], 7)


def legend(x, y):
    return (box(x, y, 16, 12, "#ffffff", BRAND, r=3) + text(x + 24, y + 11, "Implemented and merged", 11.5, SEC)
            + box(x + 190, y, 16, 12, SUBTLE, BRAND, r=3) + text(x + 214, y + 11, "Implemented on the branch (PR #13, not merged)", 11.5, SEC)
            + box(x + 520, y, 16, 12, "#ffffff", MUTED, True, 3) + text(x + 544, y + 11, "Planned, not built", 11.5, SEC))


# --- Space and membership model -------------------------------------------------------------
b = [text(24, 32, "Spaces and membership: private by default, shared deliberately", 17, INK, 600),
     text(24, 54, "What the database holds today, and the boundary nothing crosses.", 12.5, SEC)]
b += [box(330, 78, 200, 58, "#ffffff", BRAND), text(430, 102, "Person", 14, INK, 600, "middle"),
      text(430, 122, "one profile, one sign-in", 12, SEC, 400, "middle")]
b += [arrow(380, 136, 220, 186), arrow(480, 136, 640, 186)]
b += [text(286, 158, "owns exactly one", 11.5, SEC, 400, "end"),
      text(578, 158, "owns or joins any number", 11.5, SEC, 400, "start")]
for x, name, rows in (
    (40, "Personal space", ["Created with the account", "One member: its owner", "Never shared, never invited into"]),
    (450, "Family space", ["Exactly one active Owner", "Members join by invitation,", "with a verified email address"])):
    b += [box(x, 188, 370, 300, "#ffffff", BRAND), text(x + 20, 216, name, 15, INK, 600),
          lines(x + 20, 238, rows)]
    b += [box(x + 20, 296, 330, 40, "#ffffff", BRAND, r=8),
          text(x + 34, 321, "One currency, fixed by its first financial record", 11.5, INK)]
    b += [box(x + 20, 346, 330, 56, SUBTLE, BRAND, r=8), text(x + 34, 368, "Wallets", 13, INK, 600),
          text(x + 34, 388, "opening balance and date; balance derived", 11.5, SEC)]
    b += [box(x + 20, 412, 330, 56, "#ffffff", MUTED, True, 8), text(x + 34, 434, "Categories and transactions", 13, SEC, 600),
          text(x + 34, 454, "next slice", 11.5, MUTED)]
b += [f'<line x1="430" y1="200" x2="430" y2="476" stroke="{WARN}" stroke-width="2" stroke-dasharray="2 5"/>']
b += [box(40, 504, 780, 86, WARN_BG, WARN), text(60, 530, "The boundary", 13, WARN, 600),
      lines(60, 550, ["No wallet, record, balance or category crosses between spaces. Row-level security shows a row only to",
                      "active members of its space; a member who has left or been removed sees nothing from that moment."], 12, INK)]
b += [legend(40, 612)]
svg("space-membership-model.svg", 860, 644, "Spaces and membership model",
    "A person owns exactly one personal space and may own or join family spaces. Each space has one primary "
    "currency and its own wallets. Nothing crosses between spaces. Spaces and membership are merged; wallets "
    "are implemented on the branch; categories and transactions are planned.", "".join(b))

# --- Derived balance flow -------------------------------------------------------------------
b = [text(24, 32, "A balance is computed, never stored", 17, INK, 600),
     text(24, 54, "Every balance comes from one database function, so two screens can never disagree.", 12.5, SEC)]
b += [box(24, 86, 250, 104, SUBTLE, BRAND), text(42, 112, "app.wallets", 14, INK, 600),
      lines(42, 134, ["opening_balance, opening_date", "No balance column exists"])]
b += [box(24, 214, 250, 104, "#ffffff", MUTED, True), text(42, 240, "Transactions", 14, SEC, 600),
      lines(42, 262, ["income adds, expense subtracts", "next slice"], fill=MUTED)]
b += [box(340, 126, 240, 152, SUBTLE, BRAND), text(360, 154, "app.wallet_balances(space)", 14, INK, 600),
      lines(360, 178, ["Today: balance = opening balance", "Next: + income - expenses", "",
                       "Runs with the caller's rights, so", "row-level security still applies"])]
b += [arrow(274, 138, 338, 176), arrow(274, 266, 338, 228, MUTED, True)]
b += [box(646, 86, 300, 232, "#ffffff", BRAND), text(666, 112, "Wallet API response", 14, INK, 600),
      lines(666, 138, ["balance per wallet", "total_balance for the space", "currency of the space",
                       "currency_locked", "", "warnings: negative_balance", "when a wallet is below zero.",
                       "Shown, never blocked."], gap=18)]
b += [arrow(580, 202, 644, 202)]
b += [box(24, 340, 922, 58, WARN_BG, WARN),
      lines(44, 364, ["Amounts are fixed-precision decimals end to end: NUMERIC(19,4) in the database, decimal strings in the API,",
                      "and no more decimal places than the space's currency allows (JPY 0, EUR 2, KWD 3). Nothing is rounded."], 12, INK)]
b += [legend(24, 420)]
svg("derived-balance-flow.svg", 970, 452, "Derived wallet balance flow",
    "The wallets table holds an opening balance and no balance column. One database function computes every "
    "balance and the API returns it with totals, currency and a negative balance warning. Transactions are planned.",
    "".join(b))

# --- Currency lock sequence -----------------------------------------------------------------
lanes = [("Owner's device", 110), ("Member's device", 320), ("Pebble API", 560), ("PostgreSQL", 800)]
H = 880
b = [text(24, 32, "The currency lock: a race that creates nothing", 17, INK, 600),
     text(24, 54, "An Owner changes the currency while a Member is saving the space's first wallet.", 12.5, SEC)]
for name, x in lanes:
    b += [box(x - 80, 76, 160, 34, SUBTLE, BRAND, r=8), text(x, 98, name, 13, INK, 600, "middle"),
          f'<line x1="{x}" y1="110" x2="{x}" y2="{H - 92}" stroke="{LINE}" stroke-width="1.5"/>']


def msg(y, a, c, label, color=BRAND, dash=False):
    x1, x2 = lanes[a][1], lanes[c][1]
    mid = (x1 + x2) / 2
    return arrow(x1, y, x2 + (-4 if x2 > x1 else 4), y, color, dash) + text(mid, y - 8, label, 12, INK, 400, "middle", True)


def note(y, x, w, rows, warn=False, h=None):
    h = h or 14 + 16 * len(rows)
    return box(x, y, w, h, WARN_BG if warn else "#ffffff", WARN if warn else LINE, r=8) + lines(x + 12, y + 20, rows, 12, INK)


def step(y, n):
    return (f'<circle cx="24" cy="{y - 4}" r="10" fill="{BRAND}"/>' + text(24, y, str(n), 11.5, "#ffffff", 600, "middle"))


b += [step(146, 1), msg(146, 1, 2, "read the space"), msg(172, 2, 1, "KWD, currency_locked: false", BRAND, True)]
b += [step(222, 2), msg(222, 0, 2, "change currency to EUR"),
      note(236, 610, 250, ["Allowed: nothing recorded yet"]), msg(292, 2, 0, "200, space is now EUR", BRAND, True)]
b += [step(346, 3), msg(346, 1, 2, "create wallet, expecting KWD")]
b += [step(396, 4), msg(396, 2, 3, "currency gate (same transaction)"),
      note(410, 610, 250, ["Take a row lock on the space", "Stored EUR is not expected KWD", "Currency stays unlocked; no write"], True)]
b += [msg(500, 3, 2, "returns EUR", WARN, True)]
b += [step(546, 5), msg(546, 2, 1, "409 currency-changed, now EUR", WARN, True),
      note(560, 150, 300, ["The form is kept. The Member sees the", "new currency and confirms again."])]
b += [step(646, 6), msg(646, 1, 2, "create wallet, expecting EUR"),
      msg(680, 2, 3, "gate matches: lock currency, insert"),
      msg(714, 2, 1, "201, wallet created", BRAND, True)]
b += [step(760, 7), msg(760, 0, 2, "change currency again"), msg(786, 2, 0, "409 currency-locked", WARN, True)]
b += [text(24, H - 70, "Each creating request carries expected_primary_currency, the currency the device last displayed.", 11.5, SEC),
      text(24, H - 52, "Implemented on the branch (PR #13, not merged) and covered by concurrent database tests.", 11.5, SEC),
      text(24, H - 34, "A trigger also refuses any wallet in a space whose currency is not locked.", 11.5, SEC),
      text(24, H - 16, "KWD and EUR are example currencies. Solid arrows are requests; dashed arrows are responses.", 11.5, MUTED)]
svg("currency-lock-sequence.svg", 900, H, "Currency lock sequence",
    "A Member reads a space in KWD. The Owner changes it to EUR. The Member's wallet request, expecting KWD, "
    "is refused with 409 currency-changed and nothing is written. Retrying with EUR creates the wallet and locks "
    "the currency. A later currency change is refused with 409 currency-locked.", "".join(b))
