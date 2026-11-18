"""The scrubber by itself (no store): the forms a name, a contact detail, a place, a number or a
credential can take in a record's words, and what each becomes below full (PDA-14, PDA-16, PDA-23,
PDA-24). Every name, address and number here is made up; phone numbers are in the fictional
555-01xx range."""

from __future__ import annotations

import pytest

from gateway.placeholders import Session
from gateway.scrub import Directory, Scrubber, fold, full_text, normalise, without_credentials


def _directory(named=frozenset()):
    def mail(address, name, direction="in", to=("me@home.example",)):
        return {"direction": direction, "from_address": address, "from_name": name,
                "to_addresses": list(to), "cc_addresses": []}
    senders = [
        mail("corisande.wrexham@example.org", "Corisande Wrexham"),
        mail("tobiah.fellgate@example.net", "Tobiah Fellgate"),
        mail("me@home.example", "Ysolde Penrice", "out", ("corisande.wrexham@example.org",)),
        mail("support@helpdesk.example", "Marla Quint at Helpdesk"),
        mail("info@wrexhamhomes.example", "Wrexham Homes"),
        mail("orders@harbourlamps.example", "Harbour Lamps"),
        mail("hello@quietkettle.example", None),
        mail("cw1985@example.net", "aoife o'brennagh"),                 # written in lower case
        mail("renee.dulac@example.org", "Renée Dulac"),
        mail("zbig@example.org", "Zbigniew Łukaszewski"),
        mail("hello@odalysbrannock.example", "Odalys Brannock"),         # a role address at a personal domain
    ]
    # the user wrote to each of them: their names are the store's own (DR-75)
    wrote = mail("me@home.example", "Ysolde Penrice", "out", [m["from_address"] for m in senders])
    return Directory.from_rows(mail=senders + [wrote], headers=[], events=[],
                               texts=["Dinner at 4 Mill Lane, Fernhollow", "Party at 9 Saltmarsh Row"],
                               named_organisations=named)


@pytest.fixture
def scrub():
    return Scrubber(_directory(), Session())


def _seen(text: str) -> str:
    return fold(normalise(text)).casefold()


# --- names -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("lunch with corisande", "lunch with Person A"),
    ("cOrIsAnDe called", "Person A called"),
    ("CORISANDE WREXHAM called", "Person A called"),
    ("Corisande wrexham called", "Person A called"),
    ("Corisande\nWrexham", "Person A"),
    ("Cori\u200bsande here", "Person A here"),                   # a zero-width space inside
    ("Cori\u00adsande here", "Person A here"),                   # a soft hyphen
    ("Corіsande here", "Person A here"),                    # a Cyrillic i
    ("Сorisande here", "Person A here"),                    # a Cyrillic C
    ("Ｃorisande here", "Person A here"),                    # a fullwidth C (NFKC)
    ("Corísande here", "Person A here"),                    # an accent the data does not have
    ("Corisande̶ here", "Person A here"),                    # a combining stroke
    ("Cor isande here", "Person A here"),                   # split in two
    ("Cori\nsande here", "Person A here"),
    ("C o r i s a n d e here", "Person A here"),            # spaced out
    ("Cor1sande here", "Person A here"),                    # a digit for a letter
    ("corisande2 here", "Person A here"),
    ("Corisande-Wrexham", "Person A"),
    ("Corisande_Wrexham", "Person A"),
    ("CorisandeWrexham", "Person A"),
    ("corisande.wrexham", "Person A"),
    ("the Wrexhams", "the Person A"),
    ("Tobiah-Corisande", "[a name]"),                      # two people joined: one name of no one
    ("Ysolde's turn", "the user's turn"),
])
def test_a_known_name_in_any_case_join_or_spelling_is_its_placeholder(scrub, text, expected):
    if text == "Tobiah-Corisande":
        scrub.session.placeholder("person", "corisande.wrexham@example.org")   # A taken first
    assert scrub.text(text) == expected


@pytest.mark.parametrize("text", [
    "lunch with aoife o'brennagh", "Aoife O'Brennagh called", "O'Brennagh", "OBrennagh", "O Brennagh",
    "O’Brennagh", "Obrennagh family", "BRENNAGH", "Renée Dulac", "Renee Dulac", "RENÉE", "Rene\u0301e Dulac",
    "Łukaszewski", "Lukaszewski", "zbigniew",
])
def test_names_the_data_writes_in_lower_case_with_apostrophes_or_accents_are_found_whole(scrub, text):
    out = _seen(scrub.text(text))
    for value in ("aoife", "brennagh", "o'", "o’", "renee", "dulac", "lukaszewski", "zbigniew"):
        assert value not in out, (text, out)
    assert "person a" in out


def test_a_role_address_display_name_counts_as_a_name(scrub):
    assert scrub.who("hello@odalysbrannock.example", "Odalys Brannock") == "Organisation A"
    assert scrub.text("Odalys's invoice, from Odalys Brannock") == "[a name]'s invoice, from [a name]"
    # one name written in two parts reads as one (stage J, step 0)
    assert scrub.text("Ask Marla Quint at the desk") == "Ask [a name] at the desk"


def test_words_that_merely_hold_a_name_stay(scrub):
    assert scrub.text("Wrexhampton fair; Tobiahsmith") == "Wrexhampton fair; Tobiahsmith"


def test_the_directory_reads_names_folded(scrub):
    directory = scrub.directory
    assert directory.names_a_person("lukaszewski-builders.example")
    assert directory.names_a_person("obrennagh.example")
    assert not directory.names_a_person("quietkettle.example")


# --- organisations ---------------------------------------------------------------------------------------

def test_an_organisation_is_a_placeholder_unless_named_and_then_by_the_users_label(scrub):
    assert scrub.who("support@helpdesk.example", "Marla Quint at Helpdesk") == "Organisation A"
    assert scrub.who("info@wrexhamhomes.example", "Wrexham Homes") == "Organisation B"
    assert scrub.who("support@helpdesk.example", "Marla Quint at Helpdesk") == "Organisation A", "stable"
    named = Scrubber(_directory({"harbourlamps.example": "Harbour Lamps", "wrexhamhomes.example": "Homes",
                                 "quietkettle.example": None, "helpdesk.example": "Helpdesk"}), Session())
    assert named.who("orders@harbourlamps.example", "Harbour Lamps") == "Harbour Lamps"
    # Never the display name the message gives, whoever it names.
    assert named.who("orders@harbourlamps.example", "Jonah Pellow (Harbour Lamps)") == "Harbour Lamps"
    assert named.who("support@helpdesk.example", "Marla Quint at Helpdesk") == "Helpdesk"
    assert named.who("hello@quietkettle.example") == "quietkettle.example", "no label: its domain"
    # Named, but its domain holds a known person's name part: never shown, by label or domain.
    assert named.who("info@wrexhamhomes.example", "Wrexham Homes") == "Organisation A"
    # The sender's name still counts as a name in the words.
    assert named.text("Marla said hello") == "[a name] said hello"
    # A label that names a person is no label.
    tobiah = Scrubber(_directory({"harbourlamps.example": "Tobiah's Lamps"}), Session())
    assert tobiah.who("orders@harbourlamps.example", "Harbour Lamps") == "Organisation A"


# --- contact details, places and numbers -----------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("call tel:5550142", "call tel:[a phone]"),
    ("call 5550142 tonight", "call [a phone] tonight"),
    ("call 555-0142 tonight", "call [a phone] tonight"),
    ("call (555) 0142", "call [a phone]"),
    ("call 555 – 0142", "call [a phone]"),
    ("call ５５５０１４２", "call [a phone]"),
    ("write corisande(at)example.org", "write [an email]"),
    ("write corisande.wrexham [at] example [dot] org", "write [email of Person A]"),
    ("write corisande.wrexham at example dot org", "write [email of Person A]"),
    ("write corisande.wrexham at example.org", "write [email of Person A]"),
    ("write corisande.wrexham @ example.org", "write [email of Person A]"),
    ("mailto:corisande.wrexham%40example.org", "[email of Person A]"),
    ("see https://example.org/u/corisande.wrexham?x=1", "see [email of Person A]"),
    ("see https://example.org/?u=corisande.wrexham%40example.org", "see [email of Person A]"),
    ("see https://example.org/opening-hours", "see [link]"),
    ("see drive.example/u/wrexham.pdf", "see [link]"),
    ("come to Mill Lane, Fernhollow", "come to Place A"),
    ("come to mill lane", "come to Place A"),
    ("post it to AB1 2CD", "post it to Place A"),
    ("post it to ab1 2cd", "post it to Place A"),
    ("Flat 3, The Old Mill", "Place A"),
    ("Dentist at 3 Heron Way", "Dentist at Place A"),
    ("Dentist at 12 orchard lane", "Dentist at Place A"),
    ("Dentist at Orchard Lane 12", "Dentist at Place A"),
    ("Dentist at 12 Rue des Lilas", "Dentist at Place A"),
    ("Dentist at Hauptstraße 5", "Dentist at Place A"),
    ("Buy 3 green apples", "Buy 3 green apples"),
    ("Order 48213 shipped; room 2; 09:30-10:30 on 2026-10-05", "Order [number] shipped; room 2; 09:30-10:30 on 2026-10-05"),
    ("Invoice 4821-3390-7712-0045-1 for May 2026, due 12/11/2026", "Invoice [number] for May 2026, due 12/11/2026"),
    ("Ref AB482913", "Ref AB[number]"),
])
def test_contact_details_places_and_numbers_in_their_other_forms(scrub, text, expected):
    if "Person A" in expected:
        scrub.session.placeholder("person", "corisande.wrexham@example.org")
    assert scrub.text(text) == expected


def test_in_a_persons_record_an_address_is_theirs_and_each_held_detail_is_kept_for_the_ticket(scrub):
    scrub.record = 3
    out = scrub.text("Moved to Mill Lane, Fernhollow; call 555-0142 or 555-0143", owner="tobiah.fellgate@example.net")
    assert out == "Moved to [address of Person A]; call [phone of Person A] or [phone 2 of Person A]"
    of = ["person", "tobiah.fellgate@example.net"]
    assert scrub.held == [
        {"record": 3, "placeholder": "[address of Person A]", "value": "Mill Lane, Fernhollow", "label": "address",
         "of": of},
        {"record": 3, "placeholder": "[phone of Person A]", "value": "555-0142", "label": "phone", "of": of},
        {"record": 3, "placeholder": "[phone 2 of Person A]", "value": "555-0143", "label": "phone 2", "of": of}]


def test_an_email_is_labelled_by_its_own_owner_not_the_records(scrub):
    out = scrub.text("cc corisande.wrexham@example.org and stranger@elsewhere.example",
                     owner="tobiah.fellgate@example.net")
    assert out == "cc [email of Person A] and [an email]"


# --- credentials -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("482913 is your verification code", "[removed] is your verification code"),
    ("G-482913 is your Google code", "[removed] is your Google code"),
    ("Your code: 48 29 13", "Your code: [removed]"),
    ("Your code is 482-913.", "Your code is [removed]."),
    ("password: hunter", "password: [removed]"),
    ("password is lantern quay", "password is [removed]"),
    ("Wi-Fi password is lantern quay, ask at the desk", "Wi-Fi password is [removed]"),
    ("the password for the shed is moss and ivy.", "the password [removed]."),
    ("PIN 4821", "PIN [removed]"),
    ("OTP: 771204", "OTP: [removed]"),
    ("one-time passcode 771204", "one-time passcode [removed]"),
    ("Your login code is 6612 09", "Your login code is [removed]"),
    ("security code 7731", "security code [removed]"),
    ("Ihr Bestätigungscode: 448120", "Ihr Bestätigungscode: [removed]"),
    ("Votre code de vérification est 448120", "Votre code [removed]"),
    ("Tu código es 448120", "Tu código es [removed]"),
    ("Passwort: Moos", "Passwort: [removed]"),
    ("pass: hunter2", "pass: [removed]"),
    ("pw: lantern", "pw: [removed]"),
    ("pwd lantern", "pwd [removed]"),
    ("password hunter", "password [removed]"),
    ("password - lantern", "password - [removed]"),
    ("passcode: lantern", "passcode: [removed]"),
    ("secret: lantern", "secret: [removed]"),
    ("token: abc", "token: [removed]"),
    ("Use 482913 to sign in", "Use [removed] to sign in"),
    ("482913 – your code", "[removed] – your code"),
    ("482913 ist dein Code", "[removed] ist dein Code"),
    ("482913 est votre code", "[removed] est votre code"),
    ("2FA: 482913", "2FA: [removed]"),
    ("PIN number 4821", "PIN [removed]"),
    ("PIN no. 4821", "PIN [removed]"),
    ("Your verification code\n482913", "Your verification code\n[removed]"),
    ("the safe combination is 12-34-56", "the safe combination is [removed]"),
])
def test_codes_and_passwords_in_their_common_forms_are_removed(text, expected):
    out, n = without_credentials(text)
    assert (out, n) == (expected, 1)


@pytest.mark.parametrize("text", [
    "Your password was changed", "Forgot your password?", "Password is required", "Dress code applies",
    "The code expires in 10 minutes", "Pin the photos on the board", "Postcode lookup", "Room 2 at 09:30",
    "Please reset your password", "Your code of conduct",
])
def test_words_about_a_credential_without_one_stay(text):
    assert without_credentials(text) == (text, 0)


def test_after_a_word_about_a_credential_the_clause_is_still_read():
    assert without_credentials("The code expires soon, PIN 4821") == ("The code expires soon, PIN [removed]", 1)


def test_the_rest_of_the_clause_goes_a_deliberate_over_removal():
    assert without_credentials("Order code 48213398 shipped") == ("Order code [removed]", 1)
    assert without_credentials("Dress code - smart casual") == ("Dress code - [removed]", 1)


def test_credentials_go_at_full_and_in_hidden_spellings_too(scrub):
    assert full_text("Your c\u200bode: 48 29 13")[0] == "Your code: [removed]"
    assert scrub.text("pass\u200bword: hunter") == "password: [removed]"


def test_normalising_drops_format_characters_and_folds_compatibility_forms():
    assert normalise("A\u200bB\u200eC\u2066D\ufeffE\u00adF\u3164G") == "ABCDEFG"
    assert normalise("Ａ①") == "A1"
    assert fold("Łukaszewski Corísande ٤٨٢١") == "Lukaszewski Corisande 4821"


@pytest.mark.parametrize("text, expected", [
    ("Call him (+1 415 555 0134) today.", "Call him ([a phone]) today."),
    ("(a note, +44 20 7946 0958) waits", "(a note, [a phone]) waits"),
    ("(+1 (415) 555-0134)", "([a phone])"),
    ("ref (x 1234 5678 9012 3456) kept apart", "ref (x [number]) kept apart"),
])
def test_a_bracket_a_number_closes_stays_after_its_placeholder(scrub, text, expected):
    assert scrub.text(text) == expected


def test_every_line_break_is_one():
    from gateway.scrub import plain_lines

    breaks = [chr(13) + chr(10), chr(13), chr(11), chr(12), chr(0x1C), chr(0x1D), chr(0x1E), chr(0x85),
              chr(0x2028), chr(0x2029)]
    text = "a" + "b".join(breaks) + "c"
    assert plain_lines(text).split(chr(10)) == text.splitlines() == ["a", *["b"] * (len(breaks) - 1), "c"]


# --- a street named without a house number (R1, DR-62) -------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Walk on Saltmarsh Lane", "Walk on Place A"),
    ("Élise's house, Saltmarsh Lane", "Élise's house, Place A"),           # not a known name here
    ("meet at saltmarsh lane", "meet at Place A"),                           # lowercase, a type word seldom
    ("meet at brackenwood row", "meet at brackenwood row"),                  # everyday ("row"): not caught
    ("the main road and a country lane", "the main road and a country lane"),
    ("meet at Saltmarsh lane", "meet at Place A"),                           # the type word in any case
    ("meet at SALTMARSH LANE", "meet at Place A"),
    ("Old Quarry Rd at noon", "Place A at noon"),
    ("by Upper Kestrel Wood Close", "by Place A"),                           # three words before it
    ("The Close is shut", "The Close is shut"),                              # a joining word alone
    ("Lunch at Person A Place", "Lunch at Person A Place"),                  # one-letter words never
    ("down the lane", "down the lane"),
])
def test_a_street_named_without_a_number_is_a_place(scrub, text, expected):
    assert scrub.text(text) == expected


def test_percent_bytes_that_are_no_utf8_neither_split_a_name_nor_leave_a_mark(scrub):
    """(second review) An invalid percent sequence decodes to U+FFFD: it is taken out like a private
    mark, so the name joins and is caught."""
    scrub.session.placeholder("person", "corisande.wrexham@example.org")
    assert scrub.text("Cori%ED%A0%80sande wrote") == "Person A wrote"
    assert scrub.text("Cori%FF%FEsande wrote") == "Person A wrote"


# (M1) The ordinary forms of a street: possessive, hyphened, broken by a line break, spaces or a tab.
@pytest.mark.parametrize("text, expected", [
    ("Bins out at Saltmarsh Lane's end", "Bins out at Place A's end"),
    ("Bins out at Saltmarsh Lane’s end", "Bins out at Place A’s end"),
    ("Dinner at Saltmarsh-Lane", "Dinner at Place A"),
    ("Dinner at Upper-Fennick-Street", "Dinner at Place A"),
    ("a Saltmarsh Lane-side walk", "a Place A-side walk"),
    ("Dinner at Saltmarsh\nLane tonight", "Dinner at Place A tonight"),
    ("Dinner at Upper Fennick\r\n  Street tonight", "Dinner at Place A tonight"),
    ("Dinner at Saltmarsh    Lane", "Dinner at Place A"),
    ("Dinner at Saltmarsh\tLane", "Dinner at Place A"),
    ("dinner at saltmarsh\nroad", "dinner at Place A"),
    ("dinner at old quarry gardens", "dinner at old Place A"),             # "old": an everyday adjective
    ("on de Vere Gardens", "on Place A"),
    ("on o'Hara Close", "on Place A"),
    ("Back up to Google Drive", "Back up to Place A"),                     # no phrase kept out (DR-62)
    ("Meet at Saltmarsh Close of business", "Meet at Place A of business"),
    ("the Wall Street Journal", "the Place A Journal"),
    ("SALTMARSH CLOSE of business", "Place A of business"),
    ("a flat on Wall Street", "a flat on Place A"),
    ("Tennis Court at 10:00", "Place A at 10:00"),                         # over-masked, as recorded
])
def test_the_ordinary_forms_of_a_bare_street(scrub, text, expected):
    assert scrub.text(text) == expected


def test_the_letters_stay_put_whether_the_store_names_the_street_or_not():
    """DR-39 across a session: a form the bare rule did not take before (a possessive) shifted the
    letters of every place after it when the store named the street."""
    texts = ["Bins out on Saltmarsh Lane's corner", "Walk on Kestrel Lane", "dinner at saltmarsh\nlane"]
    none = Scrubber(Directory({}), Session())
    known = Scrubber(Directory({}, streets={"Saltmarsh Lane"}), Session())
    assert [none.text(t) for t in texts] == [known.text(t) for t in texts] == \
        ["Bins out on Place A's corner", "Walk on Place B", "dinner at Place A"]


def test_in_a_persons_record_a_bare_street_is_their_address(scrub):
    scrub.session.placeholder("person", "corisande.wrexham@example.org")
    assert scrub.text("Saltmarsh Lane", owner="corisande.wrexham@example.org") == "[address of Person A]"


def test_a_bare_street_reads_the_same_whether_the_store_names_it_or_not():
    """DR-39's invariant: the rule needs no store (the known-streets rule only adds to it)."""
    none = Scrubber(Directory({}), Session()).text("A walk on Kestrel Lane and Saltmarsh Row")
    held = Scrubber(_directory(), Session()).text("A walk on Kestrel Lane and Saltmarsh Row")
    assert none == held == "A walk on Place A and Place B"


# --- characters that show nothing (R1, M1) -------------------------------------------------------------

@pytest.mark.parametrize("inside", ["\ue000", "\uf8ff", "\U000f0000", "\U00100000", "\U0010fffd", "\ufdd0", "\uffff",
                                    "\U000ffffe", "\u0378", "\ufe00", "\U000e0100", "%F3%B0%80%80", "%F4%80%80%80",
                                    "%EE%80%80"])
def test_a_private_character_or_a_form_that_decodes_to_one_neither_splits_nor_stands_for_a_mark(scrub, inside):
    scrub.session.placeholder("person", "corisande.wrexham@example.org")
    assert scrub.text(f"Cori{inside}sande at 12 Lark{inside}field Close, call 555{inside}0142") == \
        "Person A at Place A, call [a phone]"
    assert scrub.text(f"see {inside} tomorrow, {inside} 2026-11-20") == "see  tomorrow,  2026-11-20"
