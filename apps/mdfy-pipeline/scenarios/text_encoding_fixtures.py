"""Invented texts in older encodings, each beside its UTF-8 twin (SPEC-023).

    uv run --locked python -B scenarios/text_encoding_fixtures.py NEW_DIRECTORY

writes every fixture into the new directory (`NAME` for the old encoding, `NAME.utf8` for its twin) and prints
`name sha256 expected` for each. Every text is invented; no file of anyone's is read.
"""

import sys
from pathlib import Path
from typing import NamedTuple

RU = [
    "Утро в порту началось с тумана. Лодочник Артём вышел к причалу № 4 и долго смотрел на воду.",
    "«Сегодня выходить не стоит», — сказал он ёлочнику, который чинил сети рядом.",
    "Рыбаки собрались в пристройке, где пахло смолой и тёплым хлебом, и обсуждали погоду.",
    "На стене висел список дежурств: Нина, Игорь, Тимур, Ольга. Против каждого имени стояла отметка.",
    "К полудню туман поднялся, и стало видно, как далеко ушла вчерашняя волна.",
    "Старый маяк отзывался на ветер тихим гулом, будто в нём жила большая виолончель.",
    "Бригадир принёс чай, раздал кружки и напомнил, что сети нужно высушить до вечера.",
    "Дети из соседнего посёлка прибежали посмотреть на улов, но улов в этот день был скромным.",
    "Вечером в пристройке зажгли лампу, и разговор о погоде сменился разговором о будущем лете.",
    "Лодка Артёма вернулась на рассвете, а пустая бочка так и осталась стоять у причала.",
]
FR = [
    "Le café du port ouvre à l'aube, avant même que les pêcheurs ne rentrent de la mer.",
    "« Voilà une belle journée », dit la patronne en essuyant le comptoir près de la fenêtre.",
    "Élodie prépare des œufs, du pain grillé et une soupe de poisson très épicée.",
    "À midi, les clients arrivent : un menuisier, deux élèves et un vieux capitaine à la retraite.",
    "Ils parlent de la météo, du marché de Noël et d'une fête organisée à l'église.",
    "Le soir, la salle est fermée, mais la lumière reste allumée jusqu'à l'arrivée du dernier bateau.",
    "Ça sent le café, le beurre et les crêpes dorées ; c'est déjà l'été dans la rue étroite.",
]
DE = [
    "Die Straße zum Hafen ist schmal, und im Winter wird sie früh dunkel.",
    "Müller und Schäfer reparieren gemeinsam das große Netz für die Frühjahrsfahrt.",
    "„Ohne Übung geht nichts“, sagt Frau Böhm, die Älteste der Gruppe.",
    "Über dem Tor hängt ein Schild: ÖFFNUNGSZEITEN, ÄNDERUNGEN VORBEHALTEN.",
    "Jeden Freitag gibt es Käse, Brötchen und einen kräftigen Kaffee für alle Gäste.",
    "Später erzählt der Kapitän von einer Überfahrt, bei der das Wetter plötzlich umschlug.",
]
EN = [
    "The harbour office opens at seven, and the first ferry leaves a little after eight.",
    "A short list of rules hangs by the door: tie the boat twice, leave the lamp on, sign the book.",
    "Visitors are asked to keep to the marked path, because the planks near the old dock are loose.",
    "Every spring the volunteers repaint the railings, and every autumn the salt takes the colour back.",
    "The kettle in the shed has never been replaced, and nobody remembers who first brought it.",
]
EN_SYMBOLS = [
    "The ticket costs €12 on weekdays and £9 for students, and a half share (½) is free for children.",
    "A parcel of 3 × 4 units weighs about 20 kg; the shelf is 2 m² wide and holds six such parcels.",
    "Receipts are issued in euros (€) or pounds (£), and prices are rounded to the nearest ½ unit.",
]
KK = [
    "Қазақстан Республикасының астанасы — Астана қаласы. Біз мұнда тұрамыз және жұмыс істейміз.",
    "Ұлы дала жерінде ғасырлар бойы көшпелі халықтар өмір сүрген, олар мал баққан.",
    "Бүгін қалада жаңбыр жауды, ал кешке қарай ауа райы өзгеріп, жел тоқтады.",
    "Әкем ертең Қызылордаға барады, мен болсам үйде қалып, кітап оқимын.",
]
PL = [
    "Zażółć gęślą jaźń, być może, ale najpierw przeczytaj uważnie całą instrukcję obsługi.",
    "Łódź stoi przy nabrzeżu, a żeglarze czekają na lepszą pogodę i cieplejszy wiatr.",
    "W piątek odbędzie się spotkanie, na którym omówimy plan remontu starej świetlicy.",
]
MD_RU = (
    "# Заметки смены\n\n## Порт\n\n- Утро началось с тумана.\n- Лодочник Артём вышел к причалу № 4.\n"
    "- «Сегодня выходить не стоит», — сказал ёлочник.\n\n## Список дел\n\n1. Просушить сети.\n2. Починить ящик.\n\n"
    "```text\nпричал 4: проверено\nлодка: на месте\n```\n\nИтог дня: улов скромный, погода тихая, настроение ровное.\n"
)
UTF16_SAMPLE = "Привет, мир. Заметки о порте на русском и English notes about the harbour.\n"


class Fixture(NamedTuple):
    name: str  # the file name
    data: bytes  # the bytes of the old-encoding file
    twin: bytes  # the same text in UTF-8, as the note's body should read (line ends as in the source)
    encoding: str  # the expected `source_encoding`, or "" when the file is refused
    basis: str  # the expected `source_encoding_basis`
    reason: str = ""  # the expected refusal, or ""
    check: str = ""  # the expected `check`


def _prose(lines: list[str], repeats: int, crlf: bool = False) -> str:
    out = []
    for round_ in range(repeats):
        out.extend(f"{line}" if round_ == 0 else f"{line} ({round_})" for line in lines)
        out.append("")
    text = "\n".join(out)
    return text.replace("\n", "\r\n") if crlf else text


def exact_english(size: int, tail: str, codec: str = "cp1252") -> tuple[bytes, str]:
    """English prose of exactly `size` bytes whose only non-ASCII character is the one in `tail`."""
    block = "\n".join(EN * 40) + "\n"
    tail_bytes = len(tail.encode(codec))
    head = (block * (size // len(block) + 1))[: size - tail_bytes]
    text = head + tail
    return text.encode(codec), text


def sized(lines: list[str], codec: str, size: int) -> tuple[bytes, str]:
    """Prose of exactly `size` bytes in `codec` (one byte a character), cut at the last whole line."""
    block = "\n".join(lines) + "\n"
    text = (block * (size // len(block) + 1))[:size]
    return text.encode(codec), text


def small() -> list[Fixture]:
    """The fixtures of AC-1 to AC-9 and AC-13 (every one small)."""
    out: list[Fixture] = []
    ru = _prose(RU, 4, crlf=True)
    out.append(Fixture("ru-1251.txt", ru.encode("cp1251"), ru.replace("\r\n", "\n").encode(), "windows-1251", "letters"))
    out.append(Fixture("ru-1251.md", MD_RU.encode("cp1251"), MD_RU.encode(), "windows-1251", "letters"))
    fr = _prose(FR, 3)
    out.append(Fixture("fr-1252.txt", fr.encode("cp1252"), fr.encode(), "windows-1252", "letters"))
    de = _prose(DE, 3)
    out.append(Fixture("de-1252.md", de.encode("cp1252"), de.encode(), "windows-1252", "letters"))
    sym = _prose(EN_SYMBOLS, 3)
    out.append(Fixture("en-1252-symbols.txt", sym.encode("cp1252"), sym.encode(), "windows-1252", "letters"))
    data, text = exact_english(47_535, "\nCopyright \xa9 2026 Fictional Press.")
    assert len(data) == 47_535
    out.append(Fixture("en-a9.txt", data, text.encode(), "windows-1251", "identical"))
    shared = "He said “hello” – and left… the © line, 5° and « quotes » remain.\n" * 6
    out.append(Fixture("en-shared.txt", shared.encode("cp1252"), shared.encode(), "windows-1251", "identical"))

    mixed = (ru.replace("\r\n", "\n") + UTF16_SAMPLE)
    out.append(Fixture("utf16le.txt", b"\xff\xfe" + mixed.encode("utf-16-le"), mixed.encode(), "utf-16-le", "byte_order_mark"))
    out.append(Fixture("utf16be.txt", b"\xfe\xff" + mixed.encode("utf-16-be"), mixed.encode(), "utf-16-be", "byte_order_mark"))
    out.append(Fixture("utf32le.txt", b"\xff\xfe\x00\x00" + mixed.encode("utf-32-le"), b"", "", "", "invalid_text_encoding", "utf32"))
    out.append(Fixture("utf32be.txt", b"\x00\x00\xfe\xff" + mixed.encode("utf-32-be"), b"", "", "", "invalid_text_encoding", "utf32"))
    odd = b"\xff\xfe" + mixed.encode("utf-16-le") + b"\x41"
    out.append(Fixture("utf16-odd.txt", odd, b"", "", "", "invalid_text_encoding", "bom_invalid"))
    lone = b"\xff\xfe" + "Fiction ".encode("utf-16-le") + b"\x00\xd8" + "end".encode("utf-16-le")
    out.append(Fixture("utf16-lone.txt", lone, b"", "", "", "invalid_text_encoding", "bom_invalid"))
    out.append(Fixture("utf16-nomark.txt", mixed.encode("utf-16-le"), b"", "", "", "unsupported_format", "nul"))

    ru_plain = ru.replace("\r\n", "\n")
    ru_other = ru_plain.replace("№ ", "").replace("«", "").replace("»", "").replace("—", "-")  # KOI8-R lacks the sign, guillemets and dash
    refused = {
        "ru-98.txt": ru.encode("cp1251") + b"\x98",
        "ru-koi8r.txt": ru_other.encode("koi8_r"),
        "ru-cp866.txt": ru_other.encode("cp866"),
        "ru-mac.txt": ru_other.encode("mac_cyrillic"),
        "kk-kz1048.txt": _prose(KK, 3).encode("kz1048"),
        "ru-with-kk.txt": (ru_other + "Командировка в Қызылорда начнётся в понедельник.\n").encode("kz1048"),
        "pl-1250.txt": _prose(PL, 3).encode("cp1250"),
        "only-98.txt": b"a b \x98",
    }
    for name, data in refused.items():
        out.append(Fixture(name, data, b"", "", "", "invalid_text_encoding", "encoding_unknown"))

    guessed = {
        "rendezvous.txt": ("Rendez-vous à 5h", "cp1252", "Rendez-vous а 5h"),
        "questo.txt": ("Questo è vero", "cp1252", "Questo и vero"),
        "bad.txt": ("Bad \xff", "cp1252", "Bad я"),
        "ya.txt": ("я", "cp1251", "я"),
        "i-v-s.txt": ("и в с", "cp1251", "и в с"),
    }
    for name, (text, codec, twin) in guessed.items():
        out.append(Fixture(name, text.encode(codec), twin.encode(), "windows-1251", "guessed"))
    return out


def csv_pairs() -> dict[str, tuple[bytes, bytes]]:
    """CSV fixtures: name -> (bytes in the old encoding, the UTF-8 twin)."""
    fr = ("ville;pays;note\nParis;France;très bien\nLyon;France;à revoir\nGenève;Suisse;élevé\n"
          "Zürich;Suisse;déjà vu\nMâcon;France;été chaud\n")
    ru = "город;страна;оценка\nМосква;Россия;хорошо\nКазань;Россия;отлично\nСамара;Россия;ёмко\n"
    return {"fr-1252.csv": (fr.encode("cp1252"), fr.encode()),
            "ru-1251.csv": (ru.encode("cp1251"), ru.encode())}


def write_all(directory: Path) -> list[Fixture]:
    directory.mkdir(parents=True)
    fixtures = small()
    for item in fixtures:
        (directory / item.name).write_bytes(item.data)
        if item.twin:
            (directory / (item.name + ".utf8")).write_bytes(item.twin)
    for name, (data, twin) in csv_pairs().items():
        (directory / name).write_bytes(data)
        (directory / (name + ".utf8")).write_bytes(twin)
    return fixtures


def large(kind: str, size: int) -> bytes:
    """A large Windows-1251 Russian (`ru`) or Windows-1252 French (`fr`) fixture of exactly `size` bytes."""
    lines, codec = (RU, "cp1251") if kind == "ru" else (FR, "cp1252")
    return sized(lines, codec, size)[0]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    from hashlib import sha256

    for item in write_all(Path(argv[1])):
        print(item.name, sha256(item.data).hexdigest(), item.encoding or item.reason, item.basis or item.check)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
