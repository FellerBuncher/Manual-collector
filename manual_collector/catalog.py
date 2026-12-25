"""Known DCS aircraft and tech modules, and matching of folder names / web titles to them.

Module folders, Chuck's Guides slugs, kneeboard folders and User File titles all
spell aircraft differently ("FA-18C", "fa-18c", "FA-18C_hornet", "F/A-18C").
Every spelling is compared with separators ignored, so one alias covers them all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property

_SEP = r"[\s\-_/.]*"


def _pattern(alias: str) -> str:
    chars = re.sub(r"[\s\-_/.]", "", alias)
    return _SEP.join(re.escape(c) for c in chars)


@dataclass(frozen=True)
class Aircraft:
    name: str
    aliases: tuple[str, ...]  # designations and nicknames that are safe in free text
    folders: tuple[str, ...] = ()  # extra spellings only used for exact folder names
    units: tuple[str, ...] = ()  # DCS User Files "unit-is-..." filters; default: first alias
    released: bool = True
    tech: bool = False  # not an aircraft, but a module with a manual of its own

    @cached_property
    def _text_re(self) -> re.Pattern:
        body = "|".join(_pattern(a) for a in sorted(self.aliases, key=len, reverse=True))
        return re.compile(rf"(?<![a-z0-9])(?:{body})(?![a-z0-9])", re.I)

    @cached_property
    def _folder_re(self) -> re.Pattern:
        return re.compile("|".join(_pattern(a) for a in self.aliases + self.folders), re.I)

    @property
    def unit_slugs(self) -> tuple[str, ...]:
        return self.units or (self.aliases[0].lower().replace("/", ""),)

    def in_text(self, text: str) -> bool:
        return bool(self._text_re.search(text))

    def is_folder(self, name: str) -> bool:
        return bool(self._folder_re.fullmatch(name.strip()))


A = Aircraft
CATALOG: tuple[Aircraft, ...] = (
    A("A-10A Thunderbolt II", ("A-10A",)),
    A("A-10C Warthog", ("A-10C", "A-10C II", "A-10C 2", "Tank Killer", "Warthog"),
      units=("a-10c_ii", "a-10c")),
    A("AH-64D Apache", ("AH-64D", "AH-64", "Apache"), ("AH-64D_BLK_II",)),
    A("AJS-37 Viggen", ("AJS-37", "AJS37", "Viggen")),
    A("AV-8B Night Attack Harrier", ("AV-8B", "AV-8B N/A", "AV8BNA", "Harrier")),
    A("Bf 109 K-4 Kurfürst", ("Bf-109K-4", "Bf-109", "Bf 109K", "Kurfürst"),
      units=("bf_109_k-4",)),
    A("C-101 Aviojet", ("C-101", "C-101EB", "C-101CC", "Aviojet")),
    A("C-130J Hercules", ("C-130J", "C-130", "Hercules"), ("C-130J-30",)),
    A("CH-47F Chinook", ("CH-47F", "CH-47", "Chinook"), ("CH-47Fbl1",)),
    A("Christen Eagle II", ("Christen Eagle", "Christen Eagle II", "CEII"),
      units=("christen_eagle_ii",)),
    A("F-4E Phantom II", ("F-4E", "F-4", "Phantom"), ("F-4E-45MC",)),
    A("F-5E Tiger II", ("F-5E", "F-5E-3", "F-5", "Tiger II"),
      units=("f-5e", "f-5e_remastered")),
    A("F-14 Tomcat", ("F-14", "F-14A", "F-14B", "F-14A/B", "Tomcat"),
      ("F-14A-135-GR", "F-14A-135-GR-Early", "F-14BU")),
    A("F-15C Eagle", ("F-15C",)),
    A("F-15E Strike Eagle", ("F-15E", "Strike Eagle", "Mudhen"), ("F-15ESE",)),
    A("F-16C Viper", ("F-16C", "F-16", "F-16CM", "Viper"), ("F-16C_50",)),
    A("F-86F Sabre", ("F-86F", "F-86"), ("F-86F Sabre",)),
    A("F-100D Super Sabre", ("F-100D", "F-100", "Super Sabre")),
    A("F-104 Starfighter", ("F-104", "F-104G", "Starfighter")),
    A("F/A-18C Hornet", ("F/A-18C", "F/A-18", "F-18", "F-18C", "Hornet"), ("FA-18C_hornet",)),
    A("F4U-1D Corsair", ("F4U-1D", "F4U", "Corsair")),
    A("F6F Hellcat", ("F6F", "F6F-5", "Hellcat"), released=False),
    A("Fw 190 A-8 Anton", ("Fw-190A8", "Fw-190A", "Anton"),
      units=("fw_190_a-8",)),
    A("Fw 190 D-9 Dora", ("Fw-190D9", "Fw-190D", "Dora"),
      units=("fw_190_d-9",)),
    A("Hawk T.1A", ("Hawk T.1A", "Hawk T1"), ("Hawk",),
      units=("hawk_t.1a",)),
    A("I-16 Ishak", ("I-16", "Ishak")),
    A("JF-17 Thunder", ("JF-17",)),
    A("Ka-50 Black Shark", ("Ka-50", "Ka-50 3", "Ka-50 III", "Black Shark", "Blackshark")),
    A("L-39 Albatros", ("L-39", "L-39C", "L-39ZA", "Albatros")),
    A("La-7", ("La-7",)),
    A("M-2000C Mirage", ("M-2000C", "Mirage 2000C", "Mirage 2000", "M2000")),
    A("MB-339", ("MB-339", "MB-339A", "MB-339PAN"), ("MB-339APAN",)),
    A("Mi-8MTV2 Hip", ("Mi-8MTV2", "Mi-8", "Mi-8MT", "Mi-8MTV")),
    A("Mi-24P Hind", ("Mi-24P", "Mi-24", "Hind")),
    A("MiG-15bis", ("MiG-15bis", "MiG-15")),
    A("MiG-19P Farmer", ("MiG-19P", "MiG-19")),
    A("MiG-21bis Fishbed", ("MiG-21bis", "MiG-21", "Fishbed")),
    A("MiG-29 Fulcrum", ("MiG-29", "MiG-29A", "MiG-29S", "MiG-29G", "Fulcrum"),
      units=("mig-29a_fulcrum", "mig-29a", "mig-29c")),
    A("Mirage F1", ("Mirage F1", "Mirage F1CE", "Mirage F1EE", "Mirage F1BE"),
      units=("mirage",)),
    A("Mosquito FB VI", ("Mosquito", "Mosquito FB VI", "MosquitoFBMkVI", "DH-98")),
    A("OH-58D Kiowa Warrior", ("OH-58D", "OH-58", "Kiowa"),
      units=("kiowa",)),
    A("P-47D Thunderbolt", ("P-47D", "P-47"), ("P-47D-30", "P-47D-40", "P-47D-30bl1")),
    A("P-51D Mustang", ("P-51D", "P-51", "Mustang"), ("P-51D-30-NA",)),
    A("SA-342 Gazelle", ("SA-342", "SA-342M", "SA-342L", "Gazelle"),
      ("SA342Minigun", "SA342Mistral"),
      units=("sa342",)),
    A("Spitfire LF Mk IX", ("Spitfire", "Spitfire LF Mk IX"), ("SpitfireLFMkIXCW",),
      units=("spitfire_lf_mk.ix",)),
    A("Su-25 Frogfoot", ("Su-25", "Su-25A")),
    A("Su-25T Frogfoot", ("Su-25T",)),
    A("Su-27 Flanker", ("Su-27",)),
    A("Su-33 Flanker-D", ("Su-33",)),
    A("TF-51D Mustang", ("TF-51D", "TF-51"),
      units=("tf-51",)),
    A("UH-1H Huey", ("UH-1H", "UH-1", "Huey")),
    A("Yak-52", ("Yak-52",)),
    A("Combined Arms", ("Combined Arms",), tech=True),
    A("NS 430 Navigation System", ("NS 430",), tech=True),
    A("Supercarrier", ("Supercarrier", "Super Carrier"), tech=True),
)
BY_NAME = {a.name: a for a in CATALOG}


def match_folder(name: str) -> Aircraft | None:
    """The aircraft whose module/kneeboard folder or URL slug is `name`."""
    return next((a for a in CATALOG if a.is_folder(name)), None)


def mentioned(text: str) -> set[str]:
    """Names of all catalog aircraft mentioned in free text."""
    return {a.name for a in CATALOG if a.in_text(text)}


_LANGS = {
    "EN": ("en", "eng", "english"),
    "DE": ("de", "ger", "german", "deutsch", "handbuch", "flughandbuch", "kurzeinweisung", "anleitung"),
    "FR": ("fr", "french", "francais"),
    "ES": ("es", "spanish", "espanol"),
    "IT": ("it", "italian"),
    "RU": ("ru", "rus", "russian"),
    "CN": ("cn", "zh", "chn", "chinese"),
    "CZ": ("cz", "cs", "czech"),
    "KO": ("ko", "kr", "korean"),
    "JP": ("jp", "ja", "japanese"),
}
_LANG_OF = {word: code for code, words in _LANGS.items() for word in words}
LANGUAGES = tuple(_LANGS)


def language_of(filename: str) -> str:
    """Language code from a file name such as 'DCS F-16C Guide EN.pdf', or ''."""
    stem = filename.rsplit(".", 1)[0]
    for token in reversed(re.split(r"[^A-Za-z]+", stem)):
        # Two-letter codes must be capitalised: "it"/"es"/"de" are also words.
        if len(token) == 2 and not token.isupper():
            continue
        if token.lower() in _LANG_OF:
            return _LANG_OF[token.lower()]
    if re.search(r"[а-яА-Я]", stem):
        return "RU"
    return ""
