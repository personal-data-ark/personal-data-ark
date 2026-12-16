"""Draws docs/images/ark-visit.svg: one question's visit to the Ark, as a looping picture a README can show.

No script runs in it: every movement is a CSS animation on one shared clock, so the scene, the card and its
pictures stay in step. With reduced motion it rests on the last step. Made-up data only.

    python scripts/ark_visit_svg.py docs/images/ark-visit.svg
"""
import sys
import textwrap
from xml.sax.saxutils import escape as esc

N, SD = 13, 5.0                                 # steps, and seconds a step is on
T = N * SD
W, H = 830, 684                                 # a README column on GitHub is about 830 wide, so one unit is one pixel there
KF = {}                                         # keyframes, by name
out = []


def pct(t):
    return ('%.2f' % (max(0.0, min(T, t)) / T * 100)).rstrip('0').rstrip('.') + '%'


def at(kind, t):
    """A one-way change at second t: n appears, o goes, c fades back, g grows from the left."""
    name = '%s%d' % (kind, round(t * 100))
    a, b = pct(t), pct(t + .45)
    KF[name] = {'n': '0%%,%s{opacity:0}%s,100%%{opacity:1}', 'o': '0%%,%s{opacity:1}%s,100%%{opacity:0}',
                'c': '0%%,%s{opacity:1}%s,100%%{opacity:.25}', 'g': '0%%,%s{transform:scaleX(0)}%s,100%%{transform:scaleX(1)}'}[kind] % (a, b)
    return name


def win(name, wins, fade=.4):
    """Shown only inside the given (from, to) windows, in seconds."""
    k = []
    if wins[0][0] > 0:
        k.append('0%{opacity:0}')
    for a, b in wins:
        k.append('%s{opacity:1}' % pct(0)) if a <= 0 else k.append('%s{opacity:0}%s{opacity:1}' % (pct(a), pct(a + fade)))
        k.append('100%{opacity:1}') if b >= T else k.append('%s{opacity:1}%s{opacity:0}' % (pct(b - fade), pct(b)))
    if wins[-1][1] < T:
        k.append('100%{opacity:0}')
    KF[name] = ''.join(k)
    return name


def track(name, pts):
    """A walk: (second, x, y) points, with an optional opacity as a fourth."""
    KF[name] = ''.join('%s{transform:translate(%spx,%spx)%s}' % (pct(p[0]), p[1], p[2], ';opacity:%s' % p[3] if len(p) > 3 else '') for p in pts)
    return name


def k(cls, kind=None, t=None):
    if kind is None:
        return ' class="%s"' % cls if cls else ''
    return ' class="%s k k%s" style="animation-name:%s"' % (cls, kind, at(kind, t))


# ------------------------------------------------------------------ the card's pictures, drawn in a 456-wide box
B = 0.0                                         # the second the step being drawn starts at


def chip(x, y, w, t, cls='', d=None, kind='n'):
    return '<g%s><rect x="%s" y="%s" width="%s" height="16" rx="4"/><text x="%s" y="%s">%s</text></g>' % (
        k('vc ' + cls, kind if d is not None else None, B + (d or 0)), x, y, w, x + 6, y + 11.3, esc(t))


def tx(x, y, t, cls='m', d=None):
    return '<text%s x="%s" y="%s">%s</text>' % (k(cls, 'n' if d is not None else None, B + (d or 0)), x, y, esc(t))


def ln(x1, x2, y, d, cls='', dash=''):
    return '<line%s x1="%s" y1="%s" x2="%s" y2="%s"%s/>' % (k('vln ' + cls, 'g', B + d), x1, y, x2, y, ' stroke-dasharray="%s"' % dash if dash else '')


def an(d, body, kind='n'):
    return '<g%s>%s</g>' % (k('', kind, B + d), body)


def box(x, y, w, h, cls='', rx=6):
    return '<rect class="vbox %s" x="%s" y="%s" width="%s" height="%s" rx="%s"/>' % (cls, x, y, w, h, rx)


def bar(x, y, w, h=8, cls='', d=None):
    return '<rect%s x="%s" y="%s" width="%s" height="%s" rx="%s"/>' % (k('vbar ' + cls, 'g' if d is not None else None, B + (d or 0)), x, y, w, h, h / 2)


REC = [dict(who='Briony Larkin', ph='Person A', ad='briony@…', when='Tue 09:12', sub='"Draft plan…"', st='no reply'),
       dict(who='Caspian Moorcroft', ph='Person B', ad='caspian@…', when='Mon 17:40', sub='"…call 555-0142"', sub2='"…call [a phone]"', st='replied'),
       dict(who='Northgate Library', ad='holds@…', when='Mon 08:00', sub='"Your hold…"', st='no reply')]
RY = [28, 48, 68]


def terms(on):
    return tx(0, 11.5, 'contract claude@1') + ''.join(
        chip(x, 0, w, t, 'on' if i == on else 'off', .2 if i == on else None)
        for i, (t, x, w) in enumerate([('mail: basics', 118, 78), ('below full: placeholders', 200, 138), ('beyond: ask me', 342, 90)]))


def strike(x, y, w, d):
    return ln(x + 3, x + w - 3, y + 8, d)


def swap(x, y, w, a, b, d):
    return ('<g class="vc ph"><rect x="%s" y="%s" width="%s" height="16" rx="4"/><text%s x="%s" y="%s">%s</text><text%s x="%s" y="%s">%s</text></g>'
            % (x, y, w, k('', 'o', B + d), x + 6, y + 11.3, esc(a), k('', 'n', B + d + .3), x + 6, y + 11.3, esc(b)))


def v_mcp():
    return (an(.3, chip(0, 30, 108, 'outside AI: claude', 'ph')) + ln(112, 142, 38, .8) + an(1.1, box(146, 12, 150, 50) + tx(156, 31, 'MCP connector', 'b') + tx(156, 46, 'the one public door'))
            + chip(146, 68, 150, 'who is calling? claude ✓', 'on', 1.7) + ln(300, 330, 38, 2.1) + an(2.4, chip(334, 30, 122, 'on to the gateway') + tx(334, 62, 'from here on, all code')))


def v_s1():
    return (tx(0, 9, 'the first time only:') + an(.3, box(0, 16, 132, 50) + tx(8, 31, 'your own window') + chip(8, 40, 116, 'a pairing code')) + ln(136, 158, 41, .9)
            + an(1.2, box(162, 16, 132, 50) + tx(170, 31, 'your phone') + chip(170, 40, 116, 'Allow this AI?  ✓', 'on')) + ln(298, 320, 41, 1.8)
            + an(2.1, box(324, 16, 132, 50) + tx(332, 31, 'signed in as') + chip(332, 40, 116, 'claude', 'ph')) + tx(324, 80, 'and with it, a contract →', 'm', 2.5))


def v_s2():
    rows = ''.join(an(1.3 + i * .4, tx(160, 31.5 + i * 20, n, '') + ''.join(chip(222 + [0, 44, 106, 162][j], 20 + i * 20, [40, 58, 52, 40][j], lv, 'on' if j == on else 'off')
                                                                             for j, lv in enumerate(['none', 'summary', 'basics', 'full'])))
                   for i, (n, on) in enumerate([('mail', 2), ('calendar', 1)]))
    return (an(.2, chip(0, 34, 122, 'signed in as claude', 'ph')) + ln(126, 148, 42, .6) + an(.9, box(152, 0, 304, 88) + tx(160, 13, 'contract claude@1', 'b') + tx(372, 13, 'yours to set'))
            + rows + chip(160, 64, 138, 'below full: placeholders', 'ph', 2.1) + chip(302, 64, 90, 'beyond: ask me', 'ph', 2.4))


def v_s3():
    return (chip(0, 2, 214, 'purpose: "catching up on replies"', '', .3) + chip(220, 2, 60, 'given ✓', 'ph', .8) + bar(0, 34, 300, 10) + bar(0, 34, 90, 10, 'acc', 1.1)
            + an(1.8, '<rect class="vbar held" x="91" y="34" width="7" height="10" rx="3"/>' + tx(104, 30, 'this one')) + tx(310, 43, '13 of 40 this week', '')
            + chip(0, 60, 124, 'within the limit ✓', 'ph', 2.2) + tx(134, 71.5, 'without both, the visit ends here'))


def v_agent():
    return (an(.3, chip(0, 26, 158, '"Who is waiting on a reply?"')) + tx(0, 60, 'the visitor stays at the counter') + ln(162, 186, 34, .8)
            + an(1.1, box(190, 10, 104, 48) + tx(200, 29, 'the Ark’s own', '') + tx(200, 43, 'assistant', 'b')) + ln(298, 322, 34, 1.5)
            + chip(326, 4, 130, 'reads as: claude', 'ph', 1.8) + chip(326, 26, 130, 'at claude’s levels', 'ph', 2.1) + chip(326, 48, 130, 'never more', '', 2.4))


def v_store():
    return (tx(54, 11.5, 'read by code from your data store: real names, real addresses')
            + '<path class="db" d="M4,34 V72 a18,6 0 0 0 36,0 V34"/><ellipse class="db dbt" cx="22" cy="34" rx="18" ry="6"/>'
            '<path class="ic" d="M4,47 a18,6 0 0 0 36,0 M4,60 a18,6 0 0 0 36,0"/>'
            + ''.join(an(.4 + i * .45, chip(54, RY[i], 104, r['who']) + chip(162, RY[i], 66, r['ad']) + chip(232, RY[i], 61, r['when']) + chip(297, RY[i], 98, r['sub']) + chip(399, RY[i], 56, r['st']))
                      for i, r in enumerate(REC)))


def v_level():
    return terms(0) + ''.join(chip(27, RY[i], 104, r['who']) + an(.7 + i * .35, chip(135, RY[i], 66, r['ad']), 'c') + strike(135, RY[i], 66, .9 + i * .35)
                              + chip(205, RY[i], 61, r['when']) + chip(270, RY[i], 98, r['sub']) + chip(372, RY[i], 56, r['st']) for i, r in enumerate(REC))


def v_scrub():
    s = terms(1)
    for i, r in enumerate(REC):
        d = .7 + i * .45
        s += (swap(62, RY[i], 104, r['who'], r['ph'], d) if 'ph' in r else chip(62, RY[i], 104, r['who'])) + chip(170, RY[i], 61, r['when'])
        s += (swap(235, RY[i], 98, r['sub'], r['sub2'], d) if 'sub2' in r else chip(235, RY[i], 98, r['sub'])) + chip(337, RY[i], 56, r['st'])
    return s


def v_approval():
    return (terms(2) + chip(62, 26, 104, 'Person B', 'ph') + chip(170, 26, 61, 'Mon 17:40') + chip(235, 26, 98, '"…call [a phone]"', 'hold') + chip(337, 26, 56, 'replied')
            + an(.5, box(62, 52, 170, 38, 'hold') + tx(70, 64, 'ticket t-EXAMPLE-0001')) + chip(70, 69, 62, '555-0142', 'hold', .9)
            + ln(236, 286, 71, 1.9, 'hold', '2 4') + an(2.3, box(290, 46, 166, 44, '', 8) + tx(298, 59, 'your phone asks you') + chip(298, 66, 68, 'Send once') + chip(370, 66, 80, 'Not this time')))


def v_ans():
    return (''.join(bar(0, 14 + i * 14, 34, 8, 'acc') + bar(38, 14 + i * 14, [70, 54, 62][i]) for i in range(3)) + tx(0, 64, 'what the scanners let through')
            + ln(118, 150, 32, .4) + an(.7, box(154, 10, 92, 44) + tx(165, 29, 'the agent’s', '') + tx(165, 42, 'model writes', ''))
            + ln(250, 282, 32, 1.2) + bar(286, 20, 170, 8, 'acc', 1.5) + bar(286, 34, 120, 8, 'acc', 1.8)
            + ''.join(chip(x, 72, w, t, 'ph', 2.3 + i * .4) for i, (t, x, w) in enumerate([('✓ placeholders only from reads', 0, 172), ('✓ no other names', 176, 104), ('✓ numbers against code’s counts', 284, 172)])))


def v_log():
    return (box(0, 28, 306, 62) + ''.join(chip(i * 62, 2, 58, t, '', .3 + i * .3) + bar(10, 36 + i * 10, [250, 150, 120, 270, 90][i], 5, 'acc', .5 + i * .3)
                                          for i, t in enumerate(['question', 'purpose', 'reads', 'answer', 'status']))
            + tx(258, 84, 'your log') + ln(312, 344, 58, 2.1) + chip(348, 50, 92, 'then it leaves', 'on', 2.4) + tx(348, 82, 'no log, no answer', 'm', 2.4))


def v_out():
    return ('<rect class="vbox seal" x="0" y="0" width="250" height="94" rx="6"/>' + bar(8, 10, 220, 7, 'acc') + bar(8, 22, 150, 7, 'acc')
            + chip(8, 38, 100, 'status: partial', '', .4) + chip(112, 38, 88, 'level: basics', '', .7) + chip(8, 60, 150, 'ticket: t-EXAMPLE-0001', 'hold', 1) + tx(164, 71.5, 'the footer')
            + ln(254, 290, 46, 1.4) + chip(294, 38, 108, 'outside AI: claude', 'on', 1.7) + tx(294, 72, 'stayed home:', 'm', 2.1)
            + an(2.4, chip(294, 78, 86, 'Briony Larkin'), 'c') + strike(294, 78, 86, 2.6))


def v_declined():
    return (box(0, 0, 170, 92, '', 8) + tx(8, 14, 'your phone') + tx(8, 30, 'Release a phone number', 'b') + tx(8, 43, 'to claude?', 'b') + chip(8, 54, 68, 'Send once') + chip(80, 54, 82, 'Not this time')
            + chip(80, 54, 82, 'Not this time', 'on', .9) + tx(8, 84, 'you tap: Not this time', 'm', .9) + ln(174, 204, 45, 1.4)
            + an(1.7, box(208, 12, 112, 66, 'hold') + tx(216, 27, 'ticket') + tx(216, 40, 't-EXAMPLE-0001', 'b') + chip(216, 50, 96, 'status: declined', 'hold')) + ln(324, 350, 45, 2.2)
            + chip(354, 12, 102, 'outside AI: claude', 'on', 2.5) + chip(354, 34, 102, 'keeps: [a phone]', 'ph', 2.8) + tx(354, 68, 'never sent:', 'm', 3.1)
            + an(3.3, chip(354, 74, 70, '555-0142'), 'c') + strike(354, 74, 70, 3.5))


R1, R3 = '   "Draft plan for the spring fair" - no reply yet', '   "Your hold is ready" - no reply yet'
ANSWER = ['Two people wait on a reply this week: Person A,', 'about the spring fair plan, and Northgate Library,', 'about a hold.']
STEPS = [
    ('gate', 'The gate · MCP connector', 'A visitor arrives with a question',
     'The visitor is an outside AI: Claude, working for you somewhere else, wants to know who is waiting on a reply. The Ark has one gate, the MCP connector, and it checks who is calling.',
     v_mcp, ['ask("Who is waiting on a reply this week?",', '    purpose="catching up on replies")', '', '~ caller: claude']),
    ('s1', 'Station 1 · Sign-in', 'First, the visitor signs in',
     'Inside the gate, every station belongs to the gateway, and every one of them is code. The first checks that you let this AI in: it paired with a code from your own window, and you approved it on your phone.',
     v_s1, ['paired     a code from your own window', 'approved   by you, on your phone', '', '~ signed in as claude']),
    ('s2', 'Station 2 · Contract', 'Then the contract is read',
     'The contract is yours to set: for each kind of record, how much this AI may see. Here mail is at basics, people below full come as placeholders, and anything beyond is asked of you.',
     v_s2, ['~ signed in as claude · contract claude@1', 'mail: basics     one line a message, no addresses', 'below full       people become placeholders', 'beyond: ask me   held on a ticket until you say']),
    ('s3', 'Station 3 · Budget', 'Then the budget is checked',
     'Every question needs a purpose, and each AI has a budget of questions. Without both, the visit ends here.',
     v_s3, ['purpose   "catching up on replies"   given', 'budget    13 of 40 this week         within the limit']),
    ('counter', 'The counter · Agent', 'The visitor waits at the counter',
     'This is as far as the visitor goes. The Ark’s own assistant, on a model that runs on your computer, takes the question from here and calls on the data store at the far end. The visitor never sees it.',
     v_agent, ['"Who is waiting on a reply this week?"', '', '~ the assistant reads as claude, at claude’s levels', '~ its model runs on your computer']),
    ('store', 'The far end · Data store', 'The goods are put on the belt',
     'Code reads the records from gold, the clean top layer of the data store. This is your real data, real names and all. It is on the belt, inside your computer: nothing has left yet.',
     v_store, ['1. Briony Larkin - Tue 09:12 -', R1, '2. Caspian Moorcroft - Mon 17:40 -', '   "Saturday pickup: call 555-0142" - replied', '3. Northgate Library - Mon 08:00 -', R3]),
    ('level', 'Scanner 1 · Level', 'Cut down to the right level',
     'The first scanner lays each record out at the level the contract gives. At basics that is one line a message: who, when, about what, and whether you replied. The addresses stay behind.',
     v_level, ['~ contract claude@1 · mail: basics', '1. Briony Larkin - Tue 09:12 -', R1, '2. Caspian Moorcroft - Mon 17:40 -', '   "Saturday pickup: call 555-0142" - replied', '3. Northgate Library - Mon 08:00 -', R3]),
    ('scrub', 'Scanner 2 · Scrub', 'Scrubbed: names never leave',
     'Below full, people become placeholders, Person A and Person B, and a contact detail becomes [a phone]. The placeholders stay the same for the visit. Only your own screen turns them back into names.',
     v_scrub, ['~ contract claude@1 · below full: placeholders', '1. Person A - Tue 09:12 -', R1, '2. Person B - Mon 17:40 -', '   "Saturday pickup: call [a phone]" - replied', '3. Northgate Library - Mon 08:00 -', R3]),
    ('approval', 'Scanner 3 · Approval', 'One item needs a call to you',
     'A phone number is more than this visitor’s contract gives. It is set aside with a ticket, and a card goes to your phone: send it once, or not this time. The rest carries on without it.',
     v_approval, ['~ contract claude@1 · beyond: ask me', '2. Person B - Mon 17:40 -', '   "Saturday pickup: call [a phone]" - replied', '', '! ticket: t-EXAMPLE-0001', '! a card on your phone: Send once / Not this time']),
    ('ans', 'The agent · Answer', 'Worded by the agent, checked by code',
     'The assistant’s model words an answer from what the scanners let through. Then code checks it: only placeholders that came from these reads, no other names, and numbers held against code’s own counts.',
     v_ans, ANSWER),
    ('counter', 'The counter · Log', 'Written down before it is handed over',
     'The question, its purpose, what was read and the answer as sent are written to your log, and saved, before anything is handed over. No log, no answer.',
     v_log, ['question   "Who is waiting on a reply this week?"', 'purpose    catching up on replies', 'reads      mail · 3 records · basics', 'answer     as sent, placeholders marked', 'status     partial · 1 ticket waiting']),
    ('gate', 'Back out the gate', 'Handed over, and out the way they came',
     'The visitor leaves by the same gate, carrying an answer with a footer that says exactly what it is: partial, at basics, one ticket waiting. It holds words about Person A. Your names stayed home.',
     v_out, ANSWER + ['', '~ -- ark --', '~ status: partial · level: basics', '! ticket: t-EXAMPLE-0001']),
    ('approval', 'Later · Your phone', 'You say no, and the number stays home',
     'The question was about replies, so there is no reason to give out a phone number. You tap Not this time. When the AI asks with its ticket it gets declined, in fixed words, and the number never leaves your computer.',
     v_declined, ['get_answer(ticket="t-EXAMPLE-0001")', '', 'The user declined this ticket; its detail is not given.', '', '~ -- ark --', '! status: declined']),
]

# ------------------------------------------------------------------ the scene: a gate, three desks, a counter, and a belt from the store
PY, FL = 114, 180                               # the icons' middle line, and the floor
ST = [('gate', 46, 'Gate', 'MCP connector'), ('s1', 128, 'Sign-in', 'your consent'), ('s2', 210, 'Contract', 'what it may see'), ('s3', 292, 'Budget', 'reason and limit'),
      ('counter', 374, 'Counter', 'agent · log'), ('ans', 456, 'Answer', 'worded, checked'), ('approval', 538, 'Approval', 'asks you'), ('scrub', 620, 'Scrub', 'placeholders'),
      ('level', 702, 'Level', 'how much'), ('store', 784, 'Data store', 'on your disk')]
X = {s[0]: s[1] for s in ST}
CX = X['counter']
AG, BT, VS, SX = CX + 24, CX + 42, CX - 24, X['store']   # where the agent stands, its button, where the visitor waits, the store
ICON = {
    'gate': '<path class="ic" d="M-12,16 V-5 a12,12 0 0 1 24,0 V16"/><path class="ic" d="M-17,16 H17"/>',
    's1': '<rect class="ic" x="-9" y="-12" width="18" height="24" rx="2"/><path class="ic" d="M-4,1 l3,4 l6,-8"/>',
    's2': '<rect class="ic" x="-10" y="-13" width="20" height="26" rx="2"/><path class="ic" d="M-5,-6 H5 M-5,0 H5 M-5,6 H1"/>',
    's3': '<rect class="ic" x="-15" y="-5" width="30" height="10" rx="5"/><rect class="icf" x="-13" y="-3" width="10" height="6" rx="3"/>',
    'counter': '<path class="ic" d="M-11,7 a11,11 0 0 1 22,0 z"/><path class="ic" d="M-15,11 H15 M0,-4 V-8"/>',
    'ans': '<path class="ic" d="M-13,-11 h26 v17 h-14 l-6,6 v-6 h-6 z"/><path class="ic" d="M-7,-5 H7 M-7,0 H3"/>',
    'approval': '<rect class="ic" x="-8" y="-14" width="16" height="28" rx="3"/><path class="ic" d="M-3,0 l2,3 l4,-6"/>',
    'scrub': '<circle class="ic" cx="0" cy="-5" r="5"/><path class="ic" d="M-10,13 a10,9 0 0 1 20,0"/><rect class="icf" x="-12" y="-8" width="24" height="6" rx="2"/>',
    'level': '<rect class="icf" x="-13" y="6" width="26" height="6" rx="2"/><rect class="ic" x="-9" y="-3" width="18" height="6" rx="2"/><rect class="ic" x="-5" y="-12" width="10" height="6" rx="2"/>',
    'store': '<path class="db" d="M-12,-9 V9 a12,4.500 0 0 0 24,0 V-9"/><ellipse class="db dbt" cx="0" cy="-9" rx="12" ry="4.500"/>'
             '<path class="ic" d="M-12,-3 a12,4.500 0 0 0 24,0 M-12,3 a12,4.500 0 0 0 24,0"/>',
}

out.append('<rect class="bg" x="0.5" y="0.5" width="%d" height="%d" rx="10"/>' % (W - 1, H - 1))
out.append('<text x="20" y="31" class="title">One question, through the Ark</text><text x="%d" y="31" class="muted sm" text-anchor="end">a made-up question, made-up people</text>' % (W - 20))
out.append('<rect class="frame" x="87" y="48" width="%d" height="188" rx="12"/><text x="100" y="68" class="cap">THE GATEWAY · EVERY STATION IS CODE</text>'
           '<text x="%d" y="68" class="muted sm" text-anchor="end">← the goods ride the belt back to the agent</text>' % (W - 95, W - 20))
out.append('<path class="deck" d="M24,%d H%d"/><rect class="beltbed" x="%d" y="%d" width="%d" height="8" rx="4"/><path class="belt" d="M%d,%d H%d"/>'
           % (FL + 4, AG - 2, AG - 2, FL, SX + 18 - AG, SX + 12, FL + 4, AG + 2))
for key in ('level', 'scrub', 'approval'):
    out.append('<path class="arch" d="M%d,%d V152 h36 V%d"/>' % (X[key] - 18, FL, FL))

lit = {}
for i, s in enumerate(STEPS):
    lit.setdefault(s[0], []).append((i * SD, (i + 1) * SD))
for key, x, name, sub in ST:
    first_done = lit[key][0][1]
    out.append('<g transform="translate(%d,0)"><rect class="plate" x="-24" y="92" width="48" height="44" rx="9"/><rect class="plate lit k" style="animation-name:%s" x="-24" y="92" width="48" height="44" rx="9"/>'
               '<g transform="translate(0,%d)">%s</g><g%s><circle class="dot" cx="21" cy="95" r="6.5"/><path class="chk" d="M18,95 l2.2,2.6 l4,-5"/></g>'
               '<text class="name" y="208" text-anchor="middle">%s</text><text class="muted xs" y="222" text-anchor="middle">%s</text></g>'
               % (x, win('lit_' + key, lit[key]), PY, ICON[key], k('', 'n', first_done - .6), esc(name), esc(sub)))

# what is set aside at the approval scanner, waiting on you
AX = X['approval']
out.append('<g class="k ko" style="animation-name:%s"><rect class="heldchip" x="%d" y="73" width="88" height="15" rx="7.500"/><text class="heldtx" x="%d" y="84" text-anchor="middle">1 held · asks you</text></g>'
           % (win('held', [(8 * SD + 1, 12 * SD + 1.1)]), AX - 44, AX))
out.append('<g%s><rect class="heldchip" x="%d" y="73" width="108" height="15" rx="7.500"/><text class="heldtx" x="%d" y="84" text-anchor="middle">declined · stays home</text></g>' % (k('', 'n', 12 * SD + 1.2), AX - 54, AX))

s = lambda i: i * SD                            # noqa: E731
vis = track('vis', [(0, 12, 0, 0), (.9, X['gate'], 0, 1), (s(1), X['gate'], 0), (s(1) + 1.2, X['s1'], 0), (s(2), X['s1'], 0), (s(2) + 1.2, X['s2'], 0), (s(3), X['s2'], 0), (s(3) + 1.2, X['s3'], 0),
                    (s(4), X['s3'], 0), (s(4) + 1.2, VS, 0), (s(11) + .9, VS, 0), (s(11) + 3.4, X['gate'], 0), (T - .7, X['gate'], 0, 1), (T, 12, 0, 0)])
# the agent stays at the counter: it presses a button there, a signal runs to the store, and the records come out by themselves
agt = track('agt', [(0, AG, 0), (s(5) + .15, AG, 0), (s(5) + .4, AG + 6, 2), (s(5) + .9, AG + 6, 2), (s(5) + 1.2, AG, 0), (T, AG, 0)])
sig = track('sig', [(0, BT, 0, 0), (s(5) + .45, BT, 0, 0), (s(5) + .6, BT, 0, 1), (s(5) + 1.5, SX - 14, 0, 1), (s(5) + 1.75, SX - 14, 0, 0), (T, SX - 14, 0, 0)])
out.append('<path class="wire" d="M%d,166 V143 H%d"/><path class="ic" d="M%d,180 V170"/><circle class="btn" cx="%d" cy="167" r="4"/>'
           '<circle class="btnon k" style="animation-name:%s" cx="%d" cy="167" r="4"/><circle class="act sig" style="animation-name:%s" cx="0" cy="143" r="3.500"/>'
           % (BT, SX - 14, BT, BT, win('btn', [(s(5) + .4, s(5) + 2.2)], .15), BT, sig))
par = track('par', [(0, SX, 0), (s(5) + 1.5, SX, 0), (s(5) + 2.4, SX - 40, 0), (s(6), SX - 40, 0), (s(6) + 1.2, X['level'], 0), (s(7), X['level'], 0), (s(7) + 1.2, X['scrub'], 0), (s(8), X['scrub'], 0),
                    (s(8) + 1.2, X['approval'], 0), (s(9), X['approval'], 0), (s(9) + 1.2, X['ans'], 0), (s(10), X['ans'], 0), (s(10) + 1.2, CX, -16), (s(11), CX, -16),
                    (s(11) + .6, VS + 14, -8), (T, VS + 14, -8)])   # handed to the visitor, who carries its own copy from there
# the question, handed over the counter: the visitor's own copy goes, this one crosses to the agent
qh = track('qh', [(0, VS + 14, 0, 0), (s(4) + 1.2, VS + 14, 0, 0), (s(4) + 1.4, VS + 14, 0, 1), (s(4) + 2.1, AG - 16, 0, 1), (s(4) + 2.7, AG - 16, 0, 0), (T, AG - 16, 0, 0)])
QCARD = '<rect class="qcard" x="-7" y="158" width="14" height="13" rx="3"/><text class="qtx" x="0" y="168.500" text-anchor="middle">?</text>'
out.append('<g class="act qh" style="animation-name:%s">%s</g>' % (qh, QCARD))
out.append('<g class="act par" style="animation-name:%s">'
           '<rect class="gold st k" style="animation-name:%s" x="-8" y="164" width="16" height="15" rx="2"/>'
           '<rect class="clean k" style="animation-name:%s" x="-8" y="164" width="16" height="15" rx="2"/>'
           '<g class="k" style="animation-name:%s"><rect class="envbox" x="-10" y="165" width="20" height="14" rx="2"/><path class="envflap" d="M-10,165 l10,7 l10,-7"/></g></g>'
           % (par, win('p_raw', [(s(5) + 1.5, s(7) + .8)]), win('p_clean', [(s(7) + .4, s(9) + 1.4)]), win('p_env', [(s(9) + 1, s(11) + .9)], .3)))
out.append('<g class="act agt" style="animation-name:%s"><path class="agl" d="M0,150 v-5"/><circle class="agf" cx="0" cy="144" r="1.800"/><rect class="agf" x="-6" y="150" width="12" height="10" rx="2.500"/>'
           '<rect class="agf" x="-7" y="162" width="14" height="18" rx="3.500"/><circle class="eye" cx="-2.500" cy="155" r="1.200"/><circle class="eye" cx="2.500" cy="155" r="1.200"/></g>' % agt)
out.append('<g class="act vis" style="animation-name:%s"><circle class="vf" cx="0" cy="156" r="5.500"/><path class="vf" d="M-7,180 v-9 a7,7 0 0 1 14,0 v9 z"/><text class="vtag" y="146" text-anchor="middle">AI</text>'
           # what the visitor carries is drawn inside the visitor, so it can never drift from it: the question on the way in, the answer on the way out
           '<g class="k ko" style="animation-name:%s" transform="translate(14,-8)">%s</g>'
           '<g class="k" style="animation-name:%s" transform="translate(14,-8)"><rect class="envbox" x="-10" y="165" width="20" height="14" rx="2"/><path class="envflap" d="M-10,165 l10,7 l10,-7"/></g></g>'
           % (vis, win('v_q', [(0, s(4) + 1.4)], .2), QCARD, win('v_env', [(s(11) + .6, T)], .3)))

# ------------------------------------------------------------------ the card, stacked for a README's column: the words, the picture, the example
out.append('<rect class="card" x="12" y="250" width="%d" height="%d" rx="10"/><rect class="exbox" x="28" y="494" width="%d" height="142" rx="8"/><text class="capm" x="44" y="512">EXAMPLE</text>' % (W - 24, H - 262, W - 56))
for i in range(N):
    out.append('<circle class="pdot" cx="%d" cy="654" r="4"/><circle%s cx="%d" cy="654" r="4"/>' % (36 + i * 15, k('pdot onp', 'n', s(i)), 36 + i * 15))
for i, (key, where, h, p, viz, ex) in enumerate(STEPS):
    B = s(i)
    g = ['<g class="w w%d k" style="animation-name:%s">' % (i, win('w%d' % i, [(s(i), s(i + 1))]))]
    g.append('<text class="cap" x="30" y="278">%s</text><text class="h" x="30" y="303">%s</text>' % (esc(where.upper()), esc(h)))
    g += ['<text class="p" x="30" y="%d">%s</text>' % (326 + j * 18, esc(t)) for j, t in enumerate(textwrap.wrap(p, 116))]
    g.append('<text class="muted xs" x="%d" y="657.500">%d of %d</text>' % (36 + N * 15, i + 1, N))
    g.append('<g class="viz" transform="translate(130,364) scale(1.25)">%s</g>' % viz())
    for j, t in enumerate(ex):
        cls = {'!': 'ex exh', '~': 'ex exm'}.get(t[:1], 'ex')
        if t:
            g.append('<text class="%s" x="44" y="%s" xml:space="preserve">%s</text>' % (cls, 531 + j * 16, esc(t[2:] if cls != 'ex' else t)))
    g.append('</g>')
    out.append(''.join(g))

LIGHT = '--card:#ffffff;--edge:#e2e1db;--ink:#1b1b1a;--muted:#55554f;--box:#fbfbf9;--box-line:#c9c8c1;--hull:#f3f2ec;--accent:#0f5e57;--soft:#e6f2f0;--on:#ffffff;--hold:#9a5b00;--hold-soft:#fbefd6;--visitor:#b4472e;--gold:#d9a521;--silver:#aab3bd;--bronze:#b9743a'
DARK = '--card:#1d2526;--edge:#3a4644;--ink:#e8ece9;--muted:#a9b4b2;--box:#263031;--box-line:#55625f;--hull:#222b2c;--accent:#5fb3ad;--soft:#24403d;--on:#10201f;--hold:#e3a94a;--hold-soft:#3d3220;--visitor:#ee9076;--gold:#d6a531;--silver:#8e99a4;--bronze:#c98549'
THEME = sys.argv[2] if len(sys.argv) > 2 else ''   # light or dark forces one look, for a preview; a README follows the reader's device
ROOT = {'light': ':root{%s}' % LIGHT, 'dark': ':root{%s}' % DARK}.get(THEME, ':root{%s}\n@media (prefers-color-scheme:dark){:root{%s}}' % (LIGHT, DARK))

STYLE = '''
%(root)s
text{font-family:system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;fill:var(--ink);font-size:10px}
.title{font-size:17px;font-weight:700}.sm{font-size:11px}.xs{font-size:10px}.muted{fill:var(--muted)}
.cap{font-size:10.5px;font-weight:700;letter-spacing:.08em;fill:var(--accent)}
.h{font-size:18px;font-weight:700}.p{font-size:13px;fill:var(--muted)}.name{font-size:11.5px;font-weight:600}
.ex{font-family:ui-monospace,"Cascadia Mono",Consolas,monospace;font-size:12px}.exm{fill:var(--muted)}.exh{fill:var(--hold);font-weight:700}
.bg{fill:var(--card);stroke:var(--edge)}.card{fill:var(--hull);stroke:var(--edge)}.exbox{fill:var(--card);stroke:var(--edge)}
.frame{fill:none;stroke:var(--accent);stroke-width:1.4;stroke-dasharray:7 5;opacity:.7}
.deck{fill:none;stroke:var(--muted);stroke-width:2.4;stroke-linecap:round}
.beltbed{fill:var(--hull);stroke:var(--box-line)}
.belt{fill:none;stroke:var(--muted);stroke-width:2;stroke-dasharray:3 9;stroke-linecap:round;animation:belt 1.2s linear infinite}
@keyframes belt{to{stroke-dashoffset:-12}}
.arch{fill:none;stroke:var(--box-line);stroke-width:3.5;stroke-linejoin:round}
.plate{fill:var(--box);stroke:var(--box-line)}.plate.lit{fill:var(--soft);stroke:var(--accent);stroke-width:2;opacity:0}
.ic{fill:none;stroke:var(--ink);stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}.icf{fill:var(--accent)}
.db{fill:var(--box);stroke:var(--ink);stroke-width:1.5}.dbt{fill:var(--soft)}.capm{font-size:10px;font-weight:700;letter-spacing:.08em;fill:var(--muted)}
.gold{fill:var(--gold)}.silver{fill:var(--silver)}.bronze{fill:var(--bronze)}.st{stroke:var(--ink);stroke-width:1}
.dot{fill:var(--accent)}.chk{fill:none;stroke:var(--on);stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}
.heldchip{fill:var(--hold-soft);stroke:var(--hold)}.heldtx{fill:var(--hold);font-size:10px;font-weight:700}
.vf{fill:var(--visitor)}.vtag{fill:var(--visitor);font-size:8.5px;font-weight:700}
.agf{fill:var(--accent)}.agl{stroke:var(--accent);stroke-width:1.5}.eye{fill:var(--on)}
.wire{fill:none;stroke:var(--box-line);stroke-width:1.2;stroke-dasharray:2 4}.btn{fill:var(--box);stroke:var(--ink);stroke-width:1.4}.btnon{fill:var(--hold);stroke:var(--ink);stroke-width:1.4;opacity:0}.sig{fill:var(--hold);opacity:0}
.clean{fill:var(--soft);stroke:var(--accent);stroke-width:1.4}.envbox{fill:var(--card);stroke:var(--accent);stroke-width:1.6}.envflap{fill:none;stroke:var(--accent);stroke-width:1.4}
.pdot{fill:var(--box-line)}.pdot.onp{fill:var(--accent)}
.vc rect{fill:var(--box);stroke:var(--box-line)}.vc.on rect{fill:var(--accent);stroke:var(--accent)}.vc.on text{fill:var(--on);font-weight:700}
.vc.off{opacity:.45}.vc.ph rect{fill:var(--soft);stroke:var(--accent)}.vc.hold rect{fill:var(--hold-soft);stroke:var(--hold)}.vc.hold text{fill:var(--hold);font-weight:700}
.viz .m{fill:var(--muted);font-size:9.5px}.viz .b{font-weight:700;font-size:10.5px}
.vbox{fill:var(--card);stroke:var(--box-line)}.vbox.hold{fill:var(--hold-soft);stroke:var(--hold)}.vbox.seal{stroke:var(--accent);stroke-dasharray:4 3}
.vbar{fill:var(--box-line)}.vbar.acc{fill:var(--accent)}.vbar.held{fill:var(--hold)}
.vln{stroke:var(--accent);stroke-width:1.6;stroke-linecap:round}.vln.hold{stroke:var(--hold)}
.k,.act{animation-duration:%(T)ss;animation-iteration-count:infinite;animation-timing-function:linear}
.act{animation-timing-function:ease-in-out}
.kg{transform-box:fill-box;transform-origin:left center}.kc{opacity:.25}.ko{opacity:0}
.w{opacity:0}.w%(last)d{opacity:1}
.vis{transform:translate(%(vx)dpx,0)}.agt{transform:translate(%(ax)dpx,0)}.par{transform:translate(%(px)dpx,-8px)}
.par>.k,.qh{opacity:0}.qcard{fill:var(--card);stroke:var(--visitor);stroke-width:1.4}.qtx{fill:var(--visitor);font-size:10px;font-weight:700}
@media (prefers-reduced-motion:reduce){.k,.act,.belt{animation:none}}
''' % {'T': '%g' % T, 'last': N - 1, 'root': ROOT, 'vx': X['gate'], 'ax': AG, 'px': X['gate'] + 14}

DESC = ('A looping picture of one question’s visit to the Ark. A visitor, an outside AI, comes in at the gate, the MCP connector, and passes three desks: sign-in, contract and budget. '
        'It waits at the counter while the Ark’s own assistant, staying at the counter, presses a button that calls on the data store at the far end. The records come out and ride a belt back through three scanners, level, scrub and approval, '
        'where real names become Person A and Person B and a phone number is held with a ticket. The assistant words the answer, code checks it, it is logged at the counter, '
        'and the visitor leaves by the same gate with a sealed answer and a ticket for the phone number. Later, on your phone, you tap Not this time: the AI’s ticket comes back declined, and the number is never sent. A card below shows, step by step, what happens to the data and an example of it.')
svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-labelledby="t d">\n<title id="t">One question, through the Ark</title>\n<desc id="d">%s</desc>\n<style>%s%s\n</style>\n%s\n</svg>\n'
       % (W, H, W, H, DESC, STYLE, '\n'.join('@keyframes %s{%s}' % kv for kv in sorted(KF.items())), '\n'.join(out)))
open(sys.argv[1], 'w', encoding='utf-8', newline='\n').write(svg)
print(len(svg))
