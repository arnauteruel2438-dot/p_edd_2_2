# -*- coding: utf-8 -*-
"""
SearchMetadata.py : cerques per metadades (Func6)
"""


class SearchMetadata:

    def __init__(self, image_data):
        self.data = image_data
        # llista (uuid, prompt), nomes es fa si cal
        self.prompts = None
        self.mida = -1

    def _crear_index(self):
        self.prompts = []
        for uuid in self.data.get_uuids():
            text = self.data.get_prompt(uuid)
            if text is not None:
                self.prompts.append((uuid, str(text)))
        self.mida = len(self.data)

    def _cerca(self, getter, sub: str) -> list:
        resultat = []
        if sub is None:
            return resultat
        sub = str(sub)
        for uuid in self.data.get_uuids():
            valor = getter(uuid)
            if valor is not None and str(valor).find(sub) != -1:
                resultat.append(uuid)
        return resultat

    def prompt(self, sub: str) -> list:
        if sub is None:
            return []
        sub = str(sub)

        # si no te espais ni es massa curta faig servir l'index de trigrames
        if len(sub) >= 3 and " " not in sub and hasattr(self.data, "trigrames"):
            return self._prompt_index(sub)

        # si no, recorro tots els prompts
        if self.prompts is None or self.mida != len(self.data):
            self._crear_index()
        return [uuid for uuid, text in self.prompts if sub in text]

    def _prompt_index(self, sub):
        # paraules que tenen tots els trigrames de sub
        candidates = None
        for i in range(len(sub) - 2):
            tri = sub[i:i + 3]
            if tri not in self.data.trigrames:
                return []
            if candidates is None:
                candidates = self.data.trigrames[tri]
            else:
                candidates = candidates & self.data.trigrames[tri]
            if not candidates:
                return []

        # comprovo que sub hi es de veritat i ajunto les imatges
        resultat = set()
        for paraula in candidates:
            if sub in paraula:
                resultat |= self.data.paraules[paraula]
        return list(resultat)

    def model(self, sub: str) -> list:
        return self._cerca(self.data.get_model, sub)

    def seed(self, sub: str) -> list:
        return self._cerca(self.data.get_seed, sub)

    def cfg_scale(self, sub: str) -> list:
        return self._cerca(self.data.get_cfg_scale, sub)

    def steps(self, sub: str) -> list:
        return self._cerca(self.data.get_steps, sub)

    def sampler(self, sub: str) -> list:
        return self._cerca(self.data.get_sampler, sub)

    def date(self, sub: str) -> list:
        return self._cerca(self.data.get_created_date, sub)

    def generated(self, sub: str) -> list:
        return self._cerca(self.data.get_generated, sub)

    def dimensions(self, width: int, height: int) -> list:
        resultat = []
        try:
            buscat = (int(width), int(height))
        except (TypeError, ValueError):
            return resultat
        for uuid in self.data.get_uuids():
            if self.data.get_dimensions(uuid) == buscat:
                resultat.append(uuid)
        return resultat

    def and_operator(self, list1: list, list2: list) -> list:
        # els que son a les dues llistes
        list1 = list1 or []
        segona = set(list2 or [])
        resultat = []
        for uuid in list1:
            if uuid in segona and uuid not in resultat:
                resultat.append(uuid)
        return resultat

    def or_operator(self, list1: list, list2: list) -> list:
        # els d'alguna de les dues, sense repetir
        resultat = []
        for uuid in (list1 or []) + (list2 or []):
            if uuid not in resultat:
                resultat.append(uuid)
        return resultat

    def __str__(self):
        return f"SearchMetadata ({len(self.data)} imatges)"
