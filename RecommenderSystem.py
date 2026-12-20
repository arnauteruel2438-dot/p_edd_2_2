# -*- coding: utf-8 -*-
"""
RecommenderSystem.py : recomanacio d'imatges (Fase 2) i camins de transicio (Fase 3)
"""

import json
import os
import time
import random
import heapq
from operator import mul, add, lt
from itertools import compress
from datetime import datetime

# parametres del k-means
NUM_GRUPS = 100
GRUPS_A_MIRAR = 3

# parametres del graf de la fase 3
UMBRAL = 0.7            # aresta si la similitud es mes gran que aixo
TEMPS_MAXIM = 420       # segons maxims per construir el graf
TEMPS_CACHE = 500       # segons maxims per precalcular la fase 2


class Gallery:
    # contenidor minim, el que importa es l'atribut images

    def __init__(self):
        self.gallery_name = ""
        self.description = ""
        self.created_date = datetime.now().strftime("%Y-%m-%d")
        self.images = []


class RecommenderSystem:

    def __init__(self, vectors_path: str, image_data=None, image_id=None):
        self.inici = time.time()
        self.image_data = image_data
        self.image_id = image_id

        with open(vectors_path, "r", encoding="utf-8") as f:
            dades = json.load(f)["vectors"]

        # nomes guardo l'image_embedding, el text no el faig servir
        self.vectors = {}
        for uuid, v in dades.items():
            if v.get("image_embedding"):
                self.vectors[uuid] = v["image_embedding"]
        dades = None

        # prompt de cada imatge (clau = nom del fitxer sense .png)
        self.prompts = {}
        if image_data is not None:
            for u in image_data.get_uuids():
                fitxer = image_data.get_filename(u)
                text = image_data.get_prompt(u)
                if fitxer and text and text != "None":
                    nom = os.path.splitext(os.path.basename(str(fitxer)))[0]
                    self.prompts[nom] = text

        self.grups = []       # llista de llistes d'uuids
        self.centres = []     # vector central de cada grup
        self.noms = []        # id -> uuid (nodes del graf)
        self.ids = {}         # uuid -> id
        self.veins = []       # id -> [ids dels veins]
        self.pesos = []       # id -> [pes de cada aresta]
        self.cache = {}       # uuid -> 10 imatges mes semblants (precalculat)
        self.graf_complet = False

    def preprocess(self):
        # 1:normalitzo els vectors, aixi el cosinus es nomes el producte escalar
        for uuid in self.vectors:
            self.vectors[uuid] = self._normalitzar(self.vectors[uuid])

        # 2:agrupo les imatges amb k-means
        self._kmeans(num_grups=NUM_GRUPS, iteracions=4)

        # 3:graf per a la fase 3
        self._crear_graf()

        # 4:si queda temps, precalculo les 10 mes semblants de cada imatge
        for u in self.vectors:
            if time.time() - self.inici > TEMPS_CACHE:
                break
            self.cache[u] = [v for s, v in self._veins(u, 10)]

    def _crear_graf(self):
        # nodes = imatges amb prompt
        # aresta entre dues imatges si la similitud > UMBRAL, pes = 1 - similitud
        # Per anar mes rapid, cada node es un enter (posicio en l'ordre alfabetic
        # dels uuids, aixi el heap desempata igual que amb els strings) i el graf
        # son dues llistes per node: veins i pesos.
        nodes = [u for u in self.prompts if u in self.vectors]
        self.noms = sorted(nodes)
        self.ids = {u: i for i, u in enumerate(self.noms)}
        n = len(nodes)
        self.veins = [[] for _ in range(n)]
        self.pesos = [[] for _ in range(n)]
        vecs = [self.vectors[u] for u in nodes]
        ids = [self.ids[u] for u in nodes]
        for i in range(n):
            # si tardo massa paro i la fase 3 fara servir el punt mig
            if time.time() - self.inici > TEMPS_MAXIM:
                return
            vu = vecs[i]
            iu = ids[i]
            vu_veins = self.veins[iu]
            vu_pesos = self.pesos[iu]
            sims = [sum(map(mul, vu, w)) for w in vecs[i + 1:]]
            for j, s in enumerate(sims, i + 1):
                if s > UMBRAL:
                    # max per si s surt 1.0000001 (imatges repetides)
                    pes = max(0.0, 1 - s)
                    iv = ids[j]
                    vu_veins.append(iv)
                    vu_pesos.append(pes)
                    self.veins[iv].append(iu)
                    self.pesos[iv].append(pes)
        self.graf_complet = True

    @staticmethod
    def cosine_similarity(vec_a, vec_b):
        dot = sum(a * b for a, b in zip(vec_a, vec_b))
        norm_a = sum(a * a for a in vec_a) ** 0.5
        norm_b = sum(b * b for b in vec_b) ** 0.5
        return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0

    @staticmethod
    def _dot(a, b):
        return sum(map(mul, a, b))

    def _normalitzar(self, v):
        norma = self._dot(v, v) ** 0.5
        if norma == 0:
            return list(v)
        return [x / norma for x in v]

    def _kmeans(self, num_grups, iteracions):
        uuids = list(self.vectors.keys())
        if not uuids:
            return
        num_grups = min(num_grups, len(uuids))
        random.seed(0)
        self.centres = [self.vectors[u] for u in random.sample(uuids, num_grups)]

        for it in range(iteracions):
            # assigno cada imatge al centre mes proper
            self.grups = [[] for _ in range(num_grups)]
            for u in uuids:
                v = self.vectors[u]
                millor = 0
                millor_sim = -2.0
                for g in range(num_grups):
                    s = self._dot(v, self.centres[g])
                    if s > millor_sim:
                        millor_sim = s
                        millor = g
                self.grups[millor].append(u)

            # recalculo els centres com la mitjana del grup
            if it == iteracions - 1:
                break
            for g in range(num_grups):
                if not self.grups[g]:
                    continue
                suma = [0.0] * len(self.centres[g])
                for u in self.grups[g]:
                    suma = list(map(add, suma, self.vectors[u]))
                self.centres[g] = self._normalitzar(suma)

    def _veins(self, uuid, k, grups_a_mirar=None):
        # retorna [(similitud, uuid)] de les k imatges mes semblants
        if grups_a_mirar is None:
            grups_a_mirar = GRUPS_A_MIRAR
        v = self.vectors[uuid]
        sims_centres = [(self._dot(v, c), g) for g, c in enumerate(self.centres)]
        millors_grups = heapq.nlargest(grups_a_mirar, sims_centres)

        candidats = []
        for s, g in millors_grups:
            for u in self.grups[g]:
                if u != uuid:
                    candidats.append((self._dot(v, self.vectors[u]), u))
        return heapq.nlargest(k, candidats)

    def find_similar_images(self, query_uuid: str, k: int = 10) -> Gallery:
        gallery = Gallery()
        if query_uuid not in self.vectors:
            return gallery
        # si ja la tinc precalculada nomes la llegeixo
        if query_uuid in self.cache and k <= 10:
            gallery.images = self.cache[query_uuid][:k]
        else:
            gallery.images = [u for s, u in self._veins(query_uuid, k)]
        return gallery

    def find_transition_prompts(self, uuid_1: str, uuid_2: str) -> list:
        if uuid_1 not in self.vectors or uuid_2 not in self.vectors:
            return []

        cami = None
        if self.graf_complet and uuid_1 in self.ids and uuid_2 in self.ids:
            cami = self._dijkstra_doble(uuid_1, uuid_2)

        # si no hi ha cami pel graf, faig servir el punt mig
        if cami is None:
            cami = self._cami_punt_mig(uuid_1, uuid_2)

        return [self.prompts.get(u, "") for u in cami]

    def _dijkstra_doble(self, uuid_1, uuid_2):
        # dijkstra des dels dos extrems a la vegada (el graf no te direccio)
        # para quan les dues cerques ja no poden millorar el millor cami trobat
        if uuid_1 == uuid_2:
            return [uuid_1]
        inici = self.ids[uuid_1]
        final = self.ids[uuid_2]
        n = len(self.noms)
        INF = float("inf")
        dist = [[INF] * n, [INF] * n]
        dist[0][inici] = 0.0
        dist[1][final] = 0.0
        anterior = [[-1] * n, [-1] * n]
        cues = [[(0.0, inici)], [(0.0, final)]]
        fets = [bytearray(n), bytearray(n)]
        veins = self.veins
        pesos = self.pesos
        heappop = heapq.heappop
        heappush = heapq.heappush
        millor = INF
        trobada = -1

        while cues[0] and cues[1]:
            if cues[0][0][0] + cues[1][0][0] >= millor:
                break
            # avanço per la cua que te la distancia mes petita
            c = 0 if cues[0][0][0] <= cues[1][0][0] else 1
            cua = cues[c]
            d, u = heappop(cua)
            fet = fets[c]
            if fet[u]:
                continue
            fet[u] = 1
            dc = dist[c]
            ant = anterior[c]
            dalt = dist[1 - c]
            vu = veins[u]
            novas = [d + p for p in pesos[u]]
            # relaxo de cop tots els veins que milloren (cada vei surt un sol cop)
            for i in compress(range(len(vu)), map(lt, novas, map(dc.__getitem__, vu))):
                v = vu[i]
                nova = novas[i]
                dc[v] = nova
                ant[v] = u
                heappush(cua, (nova, v))
            # si l'altra cerca ja ha arribat a algun vei, tinc un cami
            # (min + index = el primer vei amb el valor minim, com el bucle original)
            if vu:
                totals = list(map(add, novas, map(dalt.__getitem__, vu)))
                m = min(totals)
                if m < millor:
                    millor = m
                    trobada = vu[totals.index(m)]

        if trobada < 0:
            return None

        # tros des de l'inici fins al punt de trobada
        cami = [trobada]
        while cami[-1] != inici:
            cami.append(anterior[0][cami[-1]])
        cami.reverse()
        # tros des del punt de trobada fins al final
        x = trobada
        while x != final:
            x = anterior[1][x]
            cami.append(x)
        noms = self.noms
        return [noms[i] for i in cami]

    def _cami_punt_mig(self, uuid_1, uuid_2):
        inici = self.vectors[uuid_1]
        final = self.vectors[uuid_2]
        mig = self._normalitzar(list(map(add, inici, final)))

        # imatge amb prompt mes propera al punt mig
        millor = None
        millor_sim = -2.0
        for u in self.prompts:
            if u == uuid_1 or u == uuid_2 or u not in self.vectors:
                continue
            s = self._dot(mig, self.vectors[u])
            if s > millor_sim:
                millor_sim = s
                millor = u

        cami = [uuid_1]
        if millor is not None:
            cami.append(millor)
        cami.append(uuid_2)
        return cami
