#!/usr/bin/env python3
"""Desfaz capas trocadas: a imagem de um titulo gravada em outro.

O fornecedor as vezes manda a capa de um filme em outro, e o sync copia.
data/capas_conferidas.json guarda o que ja foi conferido fora daqui, comparando
a imagem com a do codigo IMDb e lendo o nome escrito no cartaz:

- "trocadas": titulo -> imagem errada e a certa ("" = nenhuma confiavel; o app
  mostra o nome no lugar). So vale enquanto a ficha ainda tiver a imagem errada.
- "donos": titulo -> imagem que e mesmo dele.

Titulo novo que aparece com a imagem de um dono conhecido, tendo outro codigo e
outro nome, recebe a capa do proprio codigo e entra em "trocadas".
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import common
from empacotar import gravar_se_mudou

CODIGO = re.compile(r"tt\d{6,10}")


def imagem_de(url: str) -> str:
    """A mesma imagem do TMDB em outro tamanho continua sendo a mesma imagem."""
    return url.rsplit("/", 1)[-1] if "image.tmdb.org" in url else url


def do_codigo(imdb: str) -> str:
    return f"https://images.metahub.space/poster/medium/{imdb}/img"


def existe(url: str) -> bool:
    try:
        pedido = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(pedido, timeout=10) as r:
            return r.status == 200 and str(r.headers.get("Content-Type", "")).startswith("image/")
    except Exception:
        return False


def poster(ficha: dict[str, Any]) -> str:
    imagem = ficha.get("image")
    return str(imagem.get("poster") or "") if isinstance(imagem, dict) else ""


def nome(ficha: dict[str, Any]) -> str:
    return f"{'s' if ficha.get('contentType') == 'series' else 'f'}:{ficha.get('key')}"


def parecidos(a: str, b: str) -> bool:
    a, b = common.title_key(a), common.title_key(b)
    return bool(a and b) and (a in b or b in a)


def novas(fichas: list[dict[str, Any]], donos: dict[str, str], ja: dict[str, Any]) -> list[dict[str, Any]]:
    """Fichas ainda nao conferidas que usam a imagem de um dono conhecido."""
    dono_da: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in fichas:
        if donos.get(nome(f)) and donos[nome(f)] == imagem_de(poster(f)):
            dono_da[imagem_de(poster(f))].append(f)
    saida = []
    for f in fichas:
        certos = dono_da.get(imagem_de(poster(f)))
        codigo = str(f.get("imdbId") or "")
        if not certos or nome(f) in donos or nome(f) in ja or not CODIGO.fullmatch(codigo):
            continue
        if all(d.get("imdbId") and d["imdbId"] != codigo and not parecidos(str(f.get("title")), str(d.get("title"))) for d in certos):
            saida.append(f)
    return saida


def corrigir(data: Path, tem_capa: Callable[[str], bool] = existe) -> tuple[int, int]:
    arquivo = data / "capas_conferidas.json"
    guardado = common.load_json_file(arquivo, {})
    ja, donos = guardado.get("trocadas") or {}, guardado.get("donos") or {}
    if not ja and not donos:
        raise RuntimeError("capas_conferidas.json faltando ou quebrado")
    shards: list[tuple[Path, dict[str, Any]]] = []
    for pasta in ("filmes", "series"):
        for arq in sorted((data / pasta).glob("*.json")):
            d = common.load_json_file(arq, {})
            if not isinstance(d.get("items"), list):
                raise RuntimeError(f"shard quebrado: {arq.name}")
            shards.append((arq, d))
    fichas = [f for _, d in shards for f in d["items"] if isinstance(f, dict) and f.get("key") and poster(f)]
    achadas = novas(fichas, donos, ja)
    with ThreadPoolExecutor(12) as ex:
        servem = list(ex.map(lambda f: tem_capa(do_codigo(str(f["imdbId"]))), achadas))
    novas_certas = [f for f, ok in zip(achadas, servem) if ok]
    for f in novas_certas:
        ja[nome(f)] = {"errada": imagem_de(poster(f)), "certa": do_codigo(str(f["imdbId"]))}
    mexidas = set()
    for f in fichas:
        t = ja.get(nome(f))
        if t and t["errada"] == imagem_de(poster(f)):
            f["image"]["poster"] = t["certa"]
            mexidas.add(id(f))
    for arq, d in shards:
        if any(id(f) in mexidas for f in d["items"]):
            gravar_se_mudou(arq, json.dumps(d, ensure_ascii=False, separators=(",", ":")))
    if novas_certas:
        guardado["trocadas"] = dict(sorted(ja.items()))
        gravar_se_mudou(arquivo, json.dumps(guardado, ensure_ascii=False, indent=1))
    return len(mexidas), len(novas_certas)


def main() -> int:
    try:
        certas, achadas = corrigir(common.get_project_root() / "data")
    except RuntimeError as e:
        print(f"[ERRO] {e}")
        return 1
    print(f"[OK] Capas trocadas: {certas} corrigidas, {achadas} novas.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
