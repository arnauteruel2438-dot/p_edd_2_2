# -*- coding: utf-8 -*-
"""
RecommenderSystem.py : recomanacio d'imatges (Fase 2) i camins de transicio (Fase 3)
"""

import json
import os
import time
import random
import heapq
import sys
from array import array
from itertools import compress
from operator import mul, add
from datetime import datetime

# parametres del k-means
NUM_GRUPS = 100
GRUPS_A_MIRAR = 3

# parametres de la fase 3 (index exacte del punt mig)
BITS_V = 11             # bits de precisio dels vectors quantitzats
BITS_M = 19             # sum(|punt mig quantitzat|) <= 2^19 (no es desborda 32 bits)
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
        self.cache = {}       # uuid -> 10 imatges mes semblants (precalculat)

        # index de la fase 3
        self.candidats = []   # imatges amb prompt i vector (en l'ordre de self.prompts)
        self.posicio = {}     # uuid -> posicio dins de self.candidats
        self.columnes = []    # una "columna empaquetada" (enter gran) per dimensio

    def preprocess(self):
        # 1:normalitzo els vectors, aixi el cosinus es nomes el producte escalar
        for uuid in self.vectors:
            self.vectors[uuid] = self._normalitzar(self.vectors[uuid])

        # 2:agrupo les imatges amb k-means
        self._kmeans(num_grups=NUM_GRUPS, iteracions=4)

        # 3:index per a la fase 3
        self._crear_index_fase3()

        # 4:si queda temps, precalculo les 10 mes semblants de cada imatge
        for u in self.vectors:
            if time.time() - self.inici > TEMPS_CACHE:
                break
            self.cache[u] = [v for s, v in self._veins(u, 10)]

    def _crear_index_fase3(self):
        # La fase 3 busca la imatge (amb prompt) mes semblant al punt mig
        # entre les dues imatges. Fer-ho a pel son 10.000 productes escalars
        # per consulta (~0.1-0.2 s). Per anar molt mes rapid:
        #   - quantitzo els vectors a enters petits (cada dimensio amb la seva escala)
        #   - per cada dimensio d, empaqueto el valor d de TOTES les imatges en
        #     un sol enter gran de Python (32 bits per imatge)
        #   - aixi, multiplicar el punt mig per tots els vectors son nomes
        #     512 operacions amb enters grans (que Python fa en C)
        # El resultat es aproximat, pero amb una cota d'error exacta; despres
        # recalculo exactament els pocs candidats que poden ser el maxim,
        # de manera que el resultat es IDENTIC al de _cami_punt_mig.
        self.candidats = [u for u in self.prompts if u in self.vectors]
        self.posicio = {u: i for i, u in enumerate(self.candidats)}
        n = len(self.candidats)
        if n == 0:
            return
        dim = len(self.vectors[self.candidats[0]])
        lim = 1 << BITS_V

        # escala de cada dimensio: el valor mes gran (en absolut) va a 2^BITS_V
        maxims = [0.0] * dim
        for u in self.candidats:
            maxims = list(map(max, maxims, map(abs, self.vectors[u])))
        self.escales = [lim / m if m > 0 else 0.0 for m in maxims]
        self.inv_escales = [1.0 / e if e > 0 else 0.0 for e in self.escales]

        desp = lim * 2                 # perque tots els valors siguin positius
        quant = []
        self.max_l1 = 0                # el maxim de sum(|qv|) entre totes les imatges
        for u in self.candidats:
            q = [round(x * e) for x, e in zip(self.vectors[u], self.escales)]
            self.max_l1 = max(self.max_l1, sum(map(abs, q)))
            quant.append([x + desp for x in q])

        gran = sys.byteorder == "big"
        self.columnes = []
        for d in range(dim):
            col = array("I", [q[d] for q in quant])
            if gran:
                col.byteswap()
            self.columnes.append(int.from_bytes(col.tobytes(), "little"))
        quant = None

        # un 1 a cada casella de 32 bits (per sumar constants a totes les caselles)
        uns = array("I", [1]) * n
        if gran:
            uns.byteswap()
        self.uns = int.from_bytes(uns.tobytes(), "little")
        self.desp_v = desp
        self.n_cand = n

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

        if self.columnes:
            cami = self._cami_punt_mig_rapid(uuid_1, uuid_2)
        else:
            cami = self._cami_punt_mig(uuid_1, uuid_2)
        return [self.prompts.get(u, "") for u in cami]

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

    def _cami_punt_mig_rapid(self, uuid_1, uuid_2):
        # mateix resultat que _cami_punt_mig, pero sense 10.000 productes escalars
        inici = self.vectors[uuid_1]
        final = self.vectors[uuid_2]
        mig = self._normalitzar(list(map(add, inici, final)))

        # 1: punt mig, dividit per l'escala de cada dimensio i quantitzat
        #    de manera que sum(|qm|) <= 2^BITS_M (aixi cap casella es desborda)
        mp = list(map(mul, mig, self.inv_escales))
        l1 = sum(map(abs, mp))
        if l1 == 0:
            return self._cami_punt_mig(uuid_1, uuid_2)
        escala_m = (1 << BITS_M) / l1
        qm = [round(x * escala_m) for x in mp]

        # 2: producte (aproximat) del punt mig amb totes les imatges de cop
        #    casella = sum(qm * (qv + desp)) - desp * sum(qm) + 2^31 = sum(qm * qv) + 2^31
        base = ((1 << 31) - self.desp_v * sum(qm)) * self.uns
        total = sum(map(mul, qm, self.columnes), base)
        caselles = array("I")
        caselles.frombytes(total.to_bytes(4 * self.n_cand, "little"))
        if sys.byteorder == "big":
            caselles.byteswap()

        # les dues imatges de la consulta no poden ser el resultat
        for u in (uuid_1, uuid_2):
            i = self.posicio.get(u)
            if i is not None:
                caselles[i] = 0
        if len(caselles) == 0:
            return [uuid_1, uuid_2]
        millor_aprox = max(caselles)
        if millor_aprox == 0:
            return [uuid_1, uuid_2]

        # 3: cota de l'error (en les unitats de les caselles):
        #    |real * escala_m - aprox| <= 0.5 * escala_m * sum(|mp|) + 0.5 * sum(|qv|)
        err = 0.5 * escala_m * l1 + 0.5 * self.max_l1
        marge = int(2 * err + 1e-6 * escala_m) + 2
        llindar = millor_aprox - marge

        # 4: nomes aquests poden ser el maxim real; els recalculo exactament
        #    en el mateix ordre que l'original (aixi els empats es resolen igual)
        posicions = compress(range(self.n_cand), map(llindar.__le__, caselles))
        millor = None
        millor_sim = -2.0
        for i in posicions:
            u = self.candidats[i]
            s = self._dot(mig, self.vectors[u])
            if s > millor_sim:
                millor_sim = s
                millor = u

        cami = [uuid_1]
        if millor is not None:
            cami.append(millor)
        cami.append(uuid_2)
        return cami
